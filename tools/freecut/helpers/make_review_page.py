#!/usr/bin/env python3
"""產生「開始審片.html」— 免拖檔的審片頁。

把 KIT/審片.html 複製一份到專案的 審片區/,並把影片檔名 + 字幕 JSON 內嵌進去。
使用者雙擊 審片區/開始審片.html 就直接開審,不用再拖兩個檔案。
每輪出新 preview 後重跑一次(直接覆蓋舊的)。

用法:
    python3 make_review_page.py <審片區資料夾> <影片檔名> [字幕.json路徑] [--burned-in|--no-burned-in] [--no-open]

    <影片檔名>   審片區裡那支影片的「檔名」(相對路徑,不是完整路徑)
    [字幕路徑]   預設用 <審片區>/字幕.json
    --burned-in  這支影片「已經把字幕燒進畫面」(成品 render 完的那種)。
                 帶這個旗標時,審片頁不會再疊一層預覽字幕 — 否則畫面上會出現
                 兩層字幕互相重疊。預設會自動判斷:檔名以「成品」開頭就當作已燒進去。
                 --no-burned-in 可強制關掉自動判斷。
    --edl <edl.json>  在時間軸上把 AI 剪過的每一刀斷開、編號,使用者點了可以說「剪太多／剪太少」。
                 不給就自動找 <審片區>/../工作檔/edl.json。影片長度跟 edl 對不起來
                 (例如成品前面多了片頭)就不標,避免標錯位置。
    --no-open    產生完不要幫使用者打開(預設會用瀏覽器直接打開這頁 —
                 學員回報 15 次找不到審片區/成品,AI 直接幫他開的那幾次全部一次解決)。

每輪產生時會寫入一個「輪次戳記」。審片頁看到新的戳記,就知道這是 AI 出的新一版,
會把上一輪殘留的註解清掉 — 使用者不用再一則一則點叉叉。
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MARKER_START = "<!-- __審片AUTO__"
MARKER_END = "-->"


def find_seams(edl_path, video: Path) -> list:
    """edl 的 ranges 依序接起來 = 這支影片。回傳每個接點在影片裡的秒數,和原始影片剪掉的那一段。"""
    auto = edl_path is None
    if auto:
        edl_path = video.parent.parent / "工作檔" / "edl.json"
        if not edl_path.exists():
            return []
    try:
        rs = [(r.get("source"), float(r["start"]), float(r["end"]))
              for r in json.loads(edl_path.read_text(encoding="utf-8-sig")).get("ranges", [])]
        dur = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, check=True).stdout.strip())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        print(f"[提醒] 沒辦法標出剪點({type(e).__name__}),審片頁其他功能照常")
        return []
    total = sum(b - a for _, a, b in rs)
    if abs(total - dur) > 0.6:
        print(f"[提醒] 影片 {dur:.1f} 秒,edl 加起來 {total:.1f} 秒,對不起來,這次不標剪點")
        return []
    out, t = [], 0.0
    for (s1, a1, b1), (s2, a2, _) in zip(rs, rs[1:]):
        t += b1 - a1
        if s1 == s2 and abs(a2 - b1) < 0.02:   # 沒有真的剪掉東西
            continue
        out.append({"t": round(t, 3), "a": round(b1, 3), "b": round(a2, 3)})
    return out


def film_strip(video: Path):
    """整支片平均抽 120 格小圖拼成一張,時間軸用它鋪出畫面(像剪輯軟體)。抽不出來就回傳 None,時間軸只畫色塊。"""
    n, cols, h = 120, 12, 112
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout
        dur = float(out.strip())
        # 橫式影片只取中間正方形,不然一格就吃掉半條時間軸
        vf = (f"fps={n}/{dur},scale=-2:{h},crop='min(iw,{h})':{h},tile={cols}x{n // cols}")
        jpg = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(video), "-an", "-vf", vf, "-frames:v", "1",
             "-q:v", "5", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
            capture_output=True, check=True).stdout
        size = subprocess.run(
            ["ffprobe", "-v", "error", "-f", "mjpeg", "-show_entries", "stream=width,height", "-of", "csv=p=0", "-"],
            input=jpg, capture_output=True, check=True).stdout.decode().strip().split(",")
        w = int(size[0]) // cols
    except (OSError, ValueError, IndexError, subprocess.CalledProcessError) as e:
        print(f"[提醒] 時間軸的畫面縮圖沒做出來({type(e).__name__}),其他功能照常")
        return None
    return {"src": "data:image/jpeg;base64," + base64.b64encode(jpg).decode(), "n": n, "cols": cols, "w": w, "h": h}


def main() -> int:
    argv = sys.argv[1:]
    edl_path = None
    if "--edl" in argv:
        k = argv.index("--edl")
        edl_path = Path(argv[k + 1]) if k + 1 < len(argv) else None
        del argv[k:k + 2]
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if len(args) < 2:
        print(__doc__)
        return 1
    review_dir = Path(args[0])
    video_name = args[1]
    subs_path = Path(args[2]) if len(args) > 2 else review_dir / "字幕.json"

    # 字幕已經燒進畫面的片子,審片頁不能再疊一層預覽字幕(會變兩層重疊)。
    if "--no-burned-in" in flags:
        burned_in = False
    elif "--burned-in" in flags:
        burned_in = True
    else:
        burned_in = Path(video_name).stem.startswith("成品")

    kit = Path(__file__).resolve().parents[3]   # helpers/ → freecut/ → tools/ → KIT
    template = kit / "審片.html"
    if not template.exists():
        print(f"[X] 找不到 {template}")
        return 1
    if not (review_dir / video_name).exists() and not Path(video_name).is_absolute():
        print(f"[X] 審片區裡沒有 {video_name} — 先把影片複製進去再產生這頁")
        return 1

    # 影片一律要跟這頁同一層。以前用 ../工作檔/xxx.mp4 相對路徑省一份複製,
    # 但 Safari 擋 file:// 往上層抓檔 → 只有 Safari 的 Mac(原廠狀態很常見)
    # 頁面一片空白,學員以為自己弄壞了(實測回報)。
    # macOS 用 APFS clone(秒複製、不佔額外空間),失敗退 hard link,再退真複製。
    if "/" in video_name or os.sep in video_name:
        src = (review_dir / video_name).resolve()
        dest = review_dir / src.name
        # 同名舊檔一定要換掉:以前只在「不存在」時才複製,重出新版後審片區永遠停在
        # 第一版,訊息卻照印「已放進」— 學員連續兩支片審到舊片(回報 2026-09-10 / 09-14)。
        # hard link 過來的(samefile)本來就會跟著來源變,不用動。
        if dest.exists() and not dest.samefile(src):
            dest.unlink()
        copied = not dest.exists()
        if copied:
            # Windows 沒有 cp,subprocess 會直接丟 FileNotFoundError —
            # 不接住的話底下的 hard link / 真複製 fallback 永遠輪不到(學員實測必炸)。
            try:
                cloned = subprocess.run(["cp", "-c", str(src), str(dest)],
                                        capture_output=True).returncode == 0
            except (FileNotFoundError, OSError):
                cloned = False
            if not cloned:
                try:
                    os.link(src, dest)
                except OSError:
                    shutil.copy2(src, dest)
        video_name = src.name
        if copied:
            print(f"(影片已放進審片區同層:{video_name} — Safari 不吃 ../ 相對路徑)")
        else:
            print(f"(審片區的 {video_name} 跟來源是同一個檔,不用重複製)")

    html = template.read_text(encoding="utf-8")
    start = html.find(MARKER_START)
    if start < 0:
        print("[X] 審片.html 裡找不到 __審片AUTO__ 標記(舊版?先更新工具包)")
        return 1
    end = html.index(MARKER_END, start) + len(MARKER_END)

    subs_txt = "null"
    if subs_path.exists():
        # 先 parse 再 dump:確認是合法 JSON,也把內容壓成一行安全內嵌
        subs_txt = json.dumps(json.loads(subs_path.read_text(encoding="utf-8-sig")),
                              ensure_ascii=False)
    # 樣式側檔(gen_captions 產的):有它,審片頁的預覽字幕就跟成品同字型/字級/位置。
    # 沒有就維持通用樣式,審片頁會提示「預覽樣式非成品」。
    cap_style = None
    for cand in (review_dir / "樣式.json", subs_path.with_name("樣式.json")):
        if cand.exists():
            try:
                cap_style = json.loads(cand.read_text(encoding="utf-8-sig"))
                break
            except (json.JSONDecodeError, OSError):
                pass

    # 工具包附的字型(圓體、什錦黑、楷體)要跟這頁放一起,預覽字幕才是同一款字
    font_css = ""
    if cap_style and not burned_in:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from gen_captions import FONTS, copy_fonts, font_face_css
        if FONTS.get(cap_style.get("font"), {}).get("file"):
            try:
                copy_fonts(cap_style["font"], review_dir)
                font_css = f"<style>{font_face_css(cap_style['font'])}</style>"
            except FileNotFoundError as e:
                print(f"[提醒] {e}")

    # round:這一版的戳記。審片頁比對到不一樣,就把上一輪的舊註解清掉。
    meta = {"video": video_name, "round": time.strftime("%Y%m%d-%H%M%S"),
            "project": review_dir.resolve().parent.name,
            "burnedIn": burned_in, "capStyle": cap_style}
    seams = find_seams(edl_path, review_dir / video_name)
    if seams:
        meta["seams"] = seams
    film = film_strip(review_dir / video_name)
    if film:
        meta["film"] = film
    inject = (font_css + "<script>window.__審片AUTO = "
              + json.dumps(meta, ensure_ascii=False)[:-1]
              + f', "subs": {subs_txt}}};</script>')

    out = review_dir / "開始審片.html"
    out.write_text(html[:start] + inject + html[end:], encoding="utf-8")
    n = "?" if subs_txt == "null" else len(json.loads(subs_txt))
    burned_note = ",字幕已燒進畫面(不疊預覽字幕)" if burned_in else ""
    if seams:
        burned_note += f",標出 AI 剪過的 {len(seams)} 刀"
    print(f"[OK] 產生 {out}(影片 {video_name},字幕 {n} 句{burned_note})— 雙擊即審,免拖檔")
    if "--no-open" not in flags:
        # Windows 內建 python 不會自動把本資料夾放進 import 路徑(學員回報 2026-12)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from open_file import open_for_user   # 同資料夾的 helper
            open_for_user(out)
        except Exception as e:   # 審片頁已經做好了,只是沒自動打開:別讓它看起來像整支失敗
            print(f"[提醒] 審片頁已產生,但沒自動打開({e})。請打開:{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
