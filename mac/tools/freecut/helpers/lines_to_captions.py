#!/usr/bin/env python3
"""lines_to_captions.py — 我自己決定怎麼斷行、改錯字,時間照逐字稿的每個字對。

什麼時候用:edl_to_captions 自動斷的行把兩句黏在一起(「錯誤了那」「我只會粗腿你」),
或聽打錯很多、要一句一句改的時候。一行一句寫成 lines.txt,不用手算秒數。

lines.txt 一行一句,格式(只有第一格必填,用 | 隔開):
    逐字稿的字=要顯示的字 | hl=重點詞 | kw_fx=punch | in=fade | peak=1 | line2=… | enter=… | en=English line
  - 逐字稿的字要照順序、一個都不能漏(漏了會停下來告訴你漏在哪);不要顯示的那段寫「原字=」,右邊留空。
  - 沒有 = 就是照原字顯示。顯示的字可以加空格。
  - en= 是給雙語字幕用的英文,只會原樣寫進 captions.json,gen_captions 不會畫,要在特效層自己放。

用法:python3 lines_to_captions.py <逐字稿.json> <lines.txt> -o captions.json [--shift 4.2:0.6] [--end 影片秒數] [--edl edl.json] [--audio 影片]
  --edl          字幕的頭離剪接點 0.3 秒內就對齊剪接點(聽打在接點附近常差 0.1–0.3 秒,字會比畫面早換)
  --audio        影片檔(已經 --shift 過的那支)。不在剪接點上的句子,字等到真的開口才出來:
                 Whisper 的字常比聲音早 0.1–0.3 秒,字先跑出來會像在搶話。最多往後移 0.35 秒
  --shift 秒:加幾秒   影片中間插了東西(例如彩條),從那一秒以後的字幕一起往後移。可以給很多次。
"""
import argparse
import json
import re
import sys

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("transcript"); ap.add_argument("lines"); ap.add_argument("-o", "--out", required=True)
ap.add_argument("--shift", action="append", default=[]); ap.add_argument("--end", type=float)
ap.add_argument("--edl"); ap.add_argument("--audio")
a = ap.parse_args()
d = json.load(open(a.transcript, encoding="utf-8"))
words = d.get("words") or [w for s in d["segments"] for w in s["words"]]
chars = []                                       # (字, 開始, 結束)
for w in words:
    if w.get("type", "word") != "word":
        continue
    t = re.sub(r"\s", "", w.get("text") or w.get("word") or "")
    n = len(t)
    for i, ch in enumerate(t):
        s, e = float(w["start"]), float(w["end"])
        chars.append((ch, s + (e - s) * i / n, s + (e - s) * (i + 1) / n))
stream = "".join(c[0] for c in chars)
shifts = [tuple(map(float, s.split(":"))) for s in a.shift]
sh = lambda t: round(t + sum(d for at, d in shifts if t >= at - 0.05), 2)
pos, out = 0, []
for no, ln in enumerate(open(a.lines, encoding="utf-8"), 1):
    ln = ln.strip()
    if not ln or ln.startswith("#"):
        continue
    first, *opts = [x.strip() for x in ln.split("|")]
    raw, eq, disp = first.partition("=")
    raw = re.sub(r"\s", "", raw); disp = disp.strip() if eq else first
    if stream[pos:pos + len(raw)] != raw:
        sys.exit(f"✗ 第 {no} 行「{raw}」對不上,逐字稿接下來是「{stream[pos:pos + len(raw) + 6]}」")
    seg = chars[pos:pos + len(raw)]; pos += len(raw)
    if not disp:
        continue
    nxt = chars[pos][1] if pos < len(chars) else (a.end or seg[-1][2] + 0.4)
    en = nxt if nxt - seg[-1][2] < 0.35 else seg[-1][2] + 0.2
    cap = {"start": sh(seg[0][1]), "end": sh(en - 0.06) + 0.06, "text": disp}
    if re.sub(r"\s", "", disp) == raw and disp == raw:
        cap["char_times"] = [sh(c[1]) for c in seg]
    for o in opts:
        k, _, v = o.partition("=")
        cap[k.strip()] = True if k.strip() == "peak" else v.strip()
    if cap.get("hl") and cap["hl"] not in disp:
        sys.exit(f"✗ 第 {no} 行的重點詞「{cap['hl']}」不在「{disp}」裡")
    out.append(cap)
if pos < len(stream):
    sys.exit(f"✗ 逐字稿後面還有沒寫到的字:「{stream[pos:pos + 20]}」")
if a.edl:
    t, cuts = 0.0, []
    for r in json.load(open(a.edl, encoding="utf-8-sig"))["ranges"][:-1]:
        t += float(r["end"]) - float(r["start"])
        cuts.append(sh(t))
    for i, c in enumerate(out[1:], 1):
        near = min(cuts, key=lambda k: abs(k - c["start"]), default=None)
        if near is not None and 0.02 < abs(near - c["start"]) <= 0.3:
            if abs(out[i - 1]["end"] - c["start"]) < 0.05:
                out[i - 1]["end"] = near
            c["start"] = near
            if "char_times" in c:
                c["char_times"] = [max(near, x) for x in c["char_times"]]
if a.audio:
    import subprocess
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", a.audio, "-ac", "1", "-ar", "16000", "-af", "highpass=f=120", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    au = np.frombuffer(pcm, np.float32); hop = 320; n = len(au) // hop
    db = 20 * np.log10(np.sqrt((au[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-6)
    moved = 0
    for i, c in enumerate(out):
        k = int(c["start"] * 50)
        win = db[k:k + 24]
        if not len(win):
            continue
        j = int(np.argmin(win[:18]))
        on = next((q for q in range(j, len(win)) if win[q] > win[j] + 9), None)
        if on is None:
            continue
        t = round((k + on) / 50 - 0.04, 2)
        if 0.05 < t - c["start"] <= 0.35 and c["end"] - t > 0.3:
            if i and abs(out[i - 1]["end"] - c["start"]) < 0.05:
                out[i - 1]["end"] = t
            c["start"] = t; moved += 1
            if "char_times" in c:
                c["char_times"] = [max(t, x) for x in c["char_times"]]
    print(f"{moved} 句往後對到真的開口")
for x, y in zip(out, out[1:]):
    x["end"] = min(x["end"], y["start"])
for c in out:
    c["end"] = round(c["end"], 2)
    n = len(re.sub(r"\s", "", c["text"])); dur = c["end"] - c["start"]
    if dur < 0.3 or n / max(dur, 0.01) > 12:
        print(f"⚠ {c['start']:.2f} 「{c['text']}」只有 {dur:.2f} 秒,看不完,跟前後併成一行")
json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for i, c in enumerate(out):
    print(i, f"{c['start']:.2f}-{c['end']:.2f}", c["text"], "←" + c["hl"] if c.get("hl") else "")
