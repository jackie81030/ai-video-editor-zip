"""ship_check.py — 輸出「成品」之前的總檢查:流程裡必做的步驟,少一樣就不給成品。

為什麼有這支:說明檔寫了「必做」還是會被跳過(2026-12-13:整個流程跑完,場景表、剪點檢查、自評、
審片頁都沒做,使用者看到成品才發現像簡易版)。文字擋不住,所以混音(sfx_cues.py mix / finalize.sh)
要輸出「成品*.mp4」之前會自動跑這支。

它只看「有沒有做」,看不出「做得好不好」。好不好看還是要自評,最後由使用者決定。

用法:
    python ship_check.py <專案資料夾>              # 印檢查表,少了就 exit 1
    python ship_check.py sheet <專案資料夾> [--vs 之前說好的成品.mp4]   # 拼自評總覽圖(上 = 這支,下 = 舊的)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

NOTES = "專案筆記.md"
SHEET = "檢查/自評總覽.jpg"
CUT = "檢查/剪點檢查.json"


def edl_key(edl_path: Path) -> str:
    """剪接的指紋:只看用了哪支素材的哪幾秒。改字幕、改調色不用重跑剪點檢查,改剪點就要。"""
    d = json.loads(Path(edl_path).read_text(encoding="utf-8-sig"))
    rs = [[r.get("source"), round(float(r["start"]), 3), round(float(r["end"]), 3)] for r in d.get("ranges", [])]
    return hashlib.sha1(json.dumps(rs).encode()).hexdigest()[:12]


def save_cut_result(edl_path: Path, preview: Path, flags: list[dict], ratio: float) -> None:
    """verify_cut.py 跑完呼叫,把結果留在 工作檔/檢查/。"""
    p = Path(edl_path).resolve().parent / CUT
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"edl": edl_key(edl_path), "preview": Path(preview).name, "similarity": round(ratio, 3),
                             "flags": flags}, ensure_ascii=False, indent=1), encoding="utf-8")


def project_of(path) -> Path | None:
    """從某個檔案往上找專案資料夾(裡面有 工作檔/ 的那一層)。"""
    d = Path(path).resolve().parent
    for p in (d, *list(d.parents)[:4]):
        if p.name == "工作檔":
            return p.parent
        if (p / "工作檔").is_dir():
            return p
    return None


def _section(notes: str, name: str) -> str:
    m = re.search(rf"^#+ [^\n]*{name}[^\n]*\n(.*?)(?=^#+ |\Z)", notes, re.S | re.M)
    return m.group(1).strip() if m else ""


def _items(text: str) -> list[str]:
    return [l for l in text.splitlines() if re.match(r"\s*([-*]|\d+[.、)])\s*\S", l)]


def _table_rows(notes: str) -> tuple[list[str], list[list[str]]] | None:
    lines = notes.splitlines()
    for i, l in enumerate(lines):
        if l.lstrip().startswith("|") and "看懂" in l and "滿版" in l:
            split = lambda s: [c.strip() for c in s.strip().strip("|").split("|")]
            rows = []
            for r in lines[i + 1:]:
                if not r.lstrip().startswith("|"):
                    break
                if not set(r) <= set("|-: "):
                    rows.append(split(r))
            return split(l), rows
    return None


def scene_table_gap(notes: str) -> str | None:
    t = _table_rows(notes)
    if not t:
        return "沒有場景表(表頭要有「觀眾在這裡要看懂什麼」和「滿版?」兩欄)"
    head, rows = t
    k = next(i for i, h in enumerate(head) if "看懂" in h)
    if any(len(r) <= k or len(r[k]) < 2 for r in rows) or len(rows) < 3:
        return "場景表沒填完(至少 3 列,每列都要寫觀眾要看懂什麼)"
    if not any("主角" in c for r in rows for c in r):
        return "場景表沒有標哪一格是「主角」(全支最大的那一下)"
    return None


def check(proj: Path) -> list[tuple[str, str | None]]:
    """回 [(項目, 少了什麼 或 None)]。"""
    w = proj / "工作檔"
    out: list[tuple[str, str | None]] = []
    n = w / NOTES
    notes = n.read_text(encoding="utf-8-sig") if n.is_file() else ""
    out.append(("專案筆記", None if notes else f"沒有 {n}"))

    edl = w / "edl.json"
    if edl.is_file():                                   # 沒有 edl = 沒剪(整支從動畫做的),剪接那幾項不適用
        gap, cut = None, w / CUT
        if not cut.is_file():
            gap = "沒跑 verify_cut.py(第 3 步)"
        else:
            d = json.loads(cut.read_text(encoding="utf-8"))
            if d["edl"] != edl_key(edl):
                gap = "剪點後來又改過,要重跑 verify_cut.py"
            elif d["flags"] and len(_items(_section(notes, "剪點檢查"))) < len(d["flags"]):
                gap = f"有 {len(d['flags'])} 個地方要確認,專案筆記的「## 剪點檢查」要一個寫一行結論"
        out.append(("剪點檢查", gap))
        out.append(("剪掉了什麼", None if _section(notes, "剪掉了什麼") else "專案筆記沒有「## 剪掉了什麼」"))

        page = proj / "審片區" / "開始審片.html"
        gap = None
        if not page.is_file():
            gap = "沒做審片頁(make_review_page.py),使用者沒辦法審"
        elif page.stat().st_mtime < edl.stat().st_mtime:
            gap = "審片頁比剪接舊,要重做一次"
        out.append(("審片頁", gap))
        ok = _section(notes, "使用者點頭")
        out.append(("使用者點頭", None if re.search(r"「[^」]+」", ok) else
                    "專案筆記的「## 使用者點頭」要抄他的原話(用「」框起來)。他還沒說好就去問,不要自己寫"))

    if re.search(r"^[-*\s]*特效\s*[::]\s*不做", notes, re.M):
        out.append(("場景表(這支不做特效)", None))
    else:
        out.append(("場景表", scene_table_gap(notes)))
        s = _section(notes, "自評")
        gap = None
        if not (w / SHEET).is_file():
            gap = "沒有自評總覽圖(ship_check.py sheet <專案>,有舊成品就加 --vs 並排看)"
        elif len(_items(s)) < 3:
            gap = "專案筆記的「## 自評」要寫最嚴重的 3 個地方(哪一句/看到什麼/怎麼改)"
        out.append(("自評", gap))
    return out


def started_before_gate(proj: Path) -> bool:
    """這支檢查裝上之前就剪好的專案(edl 比這個檔舊):只提醒,不擋,免得做到一半的人突然輸不出來。"""
    edl = proj / "工作檔" / "edl.json"
    return edl.is_file() and edl.stat().st_mtime < Path(__file__).stat().st_mtime


def user_skips(proj: Path) -> dict[str, str]:
    """使用者自己說不要做的項目。專案筆記「## 使用者說跳過」一行一項:`- 自評:「他的原話」`,沒有原話不算。"""
    n = proj / "工作檔" / NOTES
    s = _section(n.read_text(encoding="utf-8-sig"), "使用者說跳過") if n.is_file() else ""
    return {m[1].strip(): m[2] for m in re.finditer(r"^\s*[-*]\s*([^::\n]+)[::][^\n「]*(「[^」\n]+」)", s, re.M)}


def report(proj: Path) -> bool:
    skips, ok = user_skips(proj), True
    print(f"輸出前總檢查:{proj.name}")
    for name, gap in check(proj):
        if gap and name in skips:
            print(f"  – {name}(使用者說跳過:{skips[name]})")
            continue
        ok = ok and not gap
        print(f"  {'✗' if gap else '✓'} {name}" + (f" — {gap}" if gap else ""))
    return ok


def gate(out_mp4, render=None) -> None:
    """混音工具輸出前呼叫。輸出檔名是「成品」開頭才檢查;其他名字當試看檔,放行。"""
    if not Path(out_mp4).name.startswith("成品"):
        print("(檔名不是「成品」開頭:當試看檔,不跑總檢查。不能當成品交出去)")
        return
    proj = project_of(out_mp4) or (project_of(render) if render else None)
    if proj is None:
        print("⚠ 找不到專案資料夾(沒有 工作檔/),總檢查沒跑")
        return
    try:
        ok = report(proj)
    except Exception as e:  # noqa: BLE001  檢查程式自己壞掉,不能害使用者拿不到影片
        print(f"⚠ 總檢查自己出錯,這次沒擋({type(e).__name__}: {e})。自己照 SKILL 的七項對一次,並寫進錯誤回報")
        return
    if not ok and started_before_gate(proj):
        print("⚠ 這個專案在加總檢查之前就開始剪了,這次不擋。打 ✗ 的能補就補,並跟使用者說少了哪幾項")
        return
    if not ok:
        sys.exit("✗ 還不能輸出成品:把上面打 ✗ 的補完再跑一次。\n"
                 "  → 真的去做那一步,不要只補字讓它過,也不要改檔名繞過去。做不到的(例如電腦跑不動),跟使用者講少了哪一步、為什麼;\n"
                 "    他說跳過沒關係,就在專案筆記「## 使用者說跳過」寫 `- 項目:「他的原話」`")


def sheet(proj: Path, vs: str | None, video: str | None, n: int = 24) -> int:
    w = proj / "工作檔"
    src = Path(video) if video else max([*w.glob("render_*.mp4"), *w.glob("preview_v*.mp4")], key=lambda p: p.stat().st_mtime, default=None)
    if not src or not src.is_file():
        sys.exit("找不到可以拼圖的影片(render_*.mp4 / preview_v*.mp4),用 --video 指定")
    vids = [src] + ([Path(vs)] if vs else [])
    args, fl = ["ffmpeg", "-v", "error", "-y"], []
    for i, v in enumerate(vids):
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(v)],
                                   capture_output=True, text=True).stdout.strip())
        args += ["-i", str(v)]
        fl.append(f"[{i}:v]fps={n}/{dur},scale=160:284:force_original_aspect_ratio=decrease,pad=160:284:(ow-iw)/2:(oh-ih)/2,setsar=1,tile={n // 2}x2[v{i}]")
    fl.append("[v0][v1]vstack[o]" if vs else "[v0]null[o]")
    out = w / SHEET
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([*args, "-filter_complex", ";".join(fl), "-map", "[o]", "-frames:v", "1", "-update", "1", str(out)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-800:])
    print(f"wrote {out}" + ("(上面兩排 = 這支,下面兩排 = 舊成品)" if vs else ""))
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "sheet":
        ap = argparse.ArgumentParser()
        ap.add_argument("project", type=Path)
        ap.add_argument("--vs")
        ap.add_argument("--video")
        a = ap.parse_args(sys.argv[2:])
        return sheet(a.project, a.vs, a.video)
    if len(sys.argv) > 2 and sys.argv[1] == "gate":     # finalize.sh 用
        gate(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
        return 0
    ap = argparse.ArgumentParser(description="輸出成品前的總檢查")
    ap.add_argument("project", type=Path)
    a = ap.parse_args()
    if not (a.project / "工作檔").is_dir():
        sys.exit(f"這裡不是專案資料夾(沒有 工作檔/):{a.project}")
    return 0 if report(a.project) else 1


if __name__ == "__main__":
    sys.exit(main())
