#!/usr/bin/env python3
"""產生「風格室.html」— 使用者在自己的影片畫面上挑字幕樣式、字型、重點色、大小、位置、色調。

用法:
    剪片前(平常用這個):python3 make_style_page.py <審片區資料夾> <原始影片> --raw [--at 秒] [--no-open]
    剪好後想換風格:    python3 make_style_page.py <審片區資料夾> <影片檔名或相對路徑> [字幕.json] [--edl edl.json] [--no-open]

- --raw:影片還沒剪、還沒有字幕。從原始影片抽一個畫面,字幕放示範句。抽到閉眼或糊的,用 --at 換一秒。

- 畫面:從這支影片抽一個畫面,每個濾鏡都真的用 ffmpeg 套一次(跟 render.py 同一組濾鏡),
  所以使用者看到的顏色就是成品的顏色。有 edl 就從「還沒調色的原始影片」抽,不會調兩次。
- 濾鏡:工具包自己的 6 種,都能調強度。
- 字幕:只選一般字幕的長相(字型、顏色、大小、位置、陰影/底框/描邊擇一)。重點字怎麼動是特效層的事,不在這裡選。
- 字幕的 CSS 照 gen_captions 的規則,字級、位置、長句自動縮小、重點字什麼時候動都照同一套算。
- 開頭停在 KIT/風格檔.json 的設定(上一支用的);沒有就停在第一組。
- 使用者按「複製這組風格」,把文字貼回對話。收到後怎麼做見 SKILL.md「風格室」。
"""
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_captions import FONTS, MIX_DEFAULT, box_rgba, copy_fonts, font_face_css  # noqa: E402
from grade import auto_grade_for_clip, get_preset  # noqa: E402
from render import TONEMAP_CHAIN, is_hdr_source  # noqa: E402

KIT = Path(__file__).resolve().parents[3]
GRADES = [("auto", "自然"), ("clean", "明亮"), ("warm", "暖色"), ("cool", "冷色"), ("muted", "低飽和"), ("film", "電影感")]
NOTES = {"自然": "只修亮度", "明亮": "亮、有精神", "暖色": "膚色偏金", "冷色": "偏藍、俐落", "低飽和": "顏色淡", "電影感": "暗、偏青"}
# 沒選過風格的人,一開始看到的樣子
START = {**MIX_DEFAULT, "font": "黑體", "font_size": 68, "hl_color": "#FFD400", "shadow": 80}
# 風格檔裡是舊款式的,換算成同樣長相的設定,打開才會停在他上次那個樣子
OLD = {"classic": {"box": "#000000@72"}, "clean": {"shadow": 100}, "outline": {"stroke": "#000000"}, "emphasis": {"shadow": 90}}
MARK = "<!-- __風格室DATA__ -->"


def probe(video: Path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    w, h = st["width"], st["height"]
    if any(abs(int(float(x.get("rotation", 0)))) % 180 == 90 for x in st.get("side_data_list", [])):
        w, h = h, w
    return w, h, float(d["format"]["duration"])


def to_source(t: float, edl_path: Path, dur: float):
    """成品秒數 → (原始影片, 秒數, 那一段的頭尾)。對不上就回傳 None,改從成品抽。"""
    try:
        edl = json.loads(edl_path.read_text(encoding="utf-8-sig"))
        rs = [(r["source"], float(r["start"]), float(r["end"])) for r in edl["ranges"]]
        if abs(sum(b - a for _, a, b in rs) - dur) > 0.6:
            return None
        for s, a, b in rs:
            if t < b - a:
                src = Path(edl["sources"][s])
                src = src if src.is_absolute() else (edl_path.parent / src).resolve()
                return (src, a + t, a, b) if src.exists() else None
            t -= b - a
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def still(video: Path, t: float, w: int, h: int, grade: str) -> str:
    vf = ([TONEMAP_CHAIN] if is_hdr_source(video) else [])
    # 先縮再調色,跟 render.py 同順序;蓋滿畫面(跟成品的 object-fit:cover 一樣)
    vf.append(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}")
    if grade:
        vf.append(grade)
    jpg = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", ",".join(vf),
         "-q:v", "4", "-f", "image2pipe", "-c:v", "mjpeg", "-"], capture_output=True, check=True).stdout
    if not jpg:
        raise ValueError(f"{video.name} 在 {t:.1f} 秒抽不到畫面")
    return "data:image/jpeg;base64," + base64.b64encode(jpg).decode()


def pick_caption(subs: list, dur: float) -> dict:
    """挑一句當示範:有重點字、靠近前段的。一個畫面就夠,多了使用者不知道在選什麼。"""
    return min(subs, key=lambda c: abs(float(c["start"]) / dur - 0.2)
               + (0 if c.get("hl") and str(c["hl"]) in c["text"] else 0.5))


def read_style(g: dict) -> dict:
    """風格檔.json / 樣式.json 裡的 gen_captions 參數 → 風格室的欄位。格式不對的丟掉,用預設的。"""
    g = {k.replace("-", "_"): v for k, v in g.items()}
    g.setdefault("sub_bottom", g.get("sub_bottom_px"))
    if not (g.get("font") or g.get("style")):
        return {}
    style = g.get("style") or "classic"
    if style not in OLD and style != "mix":
        print(f"[提醒] 上次的字幕是「{style}」,風格室調不出這款,先放基本的。他要留原本的就不用在這裡重挑")
    out = {**MIX_DEFAULT, "font": "宋體", "font_size": 56, "hl_color": "#FFD400", **OLD.get(style, {} if style == "mix" else {"shadow": 90})}

    def number(v):
        return round(float(str(v).replace("px", "")))

    def color(v):
        return re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)).group().upper()

    def one_of(names):
        return lambda v: v if v in names else 1 / 0
    checks = {"font": one_of(FONTS), "font_size": number, "sub_bottom": number, "hl_color": color}
    if style == "mix":
        checks |= {"text_color": color, "stroke": color, "box": lambda v: box_rgba(v) and v.upper(),
                   "box_pad": number, "box_radius": number, "stroke_width": number, "shadow": number}
    for k, check in checks.items():
        if g.get(k) is not None:
            try:
                out[k] = check(g[k])
            except (ValueError, TypeError, AttributeError, ZeroDivisionError):
                print(f"[提醒] 上次存的 {k}「{g[k]}」看不懂,用預設的")
    for k in [k for k in ("box", "stroke", "shadow") if out[k]][1:]:   # 風格室是擇一
        out[k] = MIX_DEFAULT[k]
    return out


def current_style(review: Path) -> dict:
    """風格檔.json(跨影片)優先,其次這支片的 樣式.json。一份檔就是一整組,不要兩份混著拿。"""
    cur, grade = {}, None
    for p in (review / "樣式.json", KIT / "風格檔.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        cur = read_style(d.get("gen_captions", d)) or cur
        grade = d.get("grade") or grade
    return {**cur, **({"grade": grade} if grade else {})}


def main() -> int:
    argv = sys.argv[1:]
    edl = None
    if "--edl" in argv:
        k = argv.index("--edl")
        edl = Path(argv[k + 1])
        del argv[k:k + 2]
    at_sec = None
    if "--at" in argv:
        k = argv.index("--at")
        at_sec = float(argv[k + 1])
        del argv[k:k + 2]
    raw = "--raw" in argv
    args = [a for a in argv if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        return 1
    review = Path(args[0])
    video = (review / args[1]).resolve()
    if raw:   # 剪片前:審片區可能還沒建;路徑也收「從現在的資料夾算」的寫法
        review.mkdir(parents=True, exist_ok=True)
        video = video if video.exists() else Path(args[1]).resolve()
    if not video.exists():
        print(f"[X] 找不到影片 {video}")
        return 1
    subs_path = Path(args[2]) if len(args) > 2 else review / "字幕.json"
    edl = edl or review.resolve().parent / "工作檔" / "edl.json"
    w, h, dur = probe(video)
    vw, vh = (1080, round(1080 * h / w / 2) * 2) if h >= w else (1920, round(1920 * h / w / 2) * 2)
    subs = [] if raw else [c for c in json.loads(subs_path.read_text(encoding="utf-8-sig")) if c.get("text")] if subs_path.exists() else []
    if raw:
        t = min(dur * .3 if at_sec is None else at_sec, max(0, dur - 1))
        subs = [{"start": max(0, t - 1), "end": t + 1, "text": "這裡會放你的字幕", "hl": "你的字幕"}]
    elif not subs:
        print("[提醒] 沒有字幕檔,先用範例句")
        subs = [{"start": dur * p, "end": dur * p + 1, "text": t, "hl": hl} for p, t, hl in
                ((.12, "這裡會放你的字幕", "你的字幕"), (.5, "重點的字會變色", "重點"), (.85, "長一點的句子會自動縮小放得下", "自動縮小"))]

    grades = list(GRADES)
    cur = current_style(review)
    # lut 把濃淡算在檔名後面(lut:清透@80),這裡統一拆開,畫面用全套的圖再調淡
    saved = str(cur.get("grade", "auto")).partition("@")[0]
    if saved not in {n for n, _ in grades}:   # 以前存的色調(例 cinematic)還認得就列出來,認不得才退回自然
        try:
            get_preset(saved)
            grades.append((saved, "上次用的"))
        except (KeyError, ValueError):
            cur.pop("grade", None)

    sw, sh = round(vw / 2), round(vh / 2 / 2) * 2
    shots = []
    from_source = True
    for c in [pick_caption(subs, dur)]:
        t = min((float(c["start"]) + float(c["end"])) / 2, dur - 0.1)
        hit = (video, t, max(0, t - 2), min(dur, t + 2)) if raw else to_source(t, edl, dur)
        src, st, a, b = hit or (video, t, max(0, t - 2), min(dur, t + 2))
        from_source = from_source and bool(hit)
        auto, _ = auto_grade_for_clip(src, start=a, duration=b - a)
        hl = str(c.get("hl") or "")
        hl = hl if hl in c["text"] else ""
        img = {g: still(src, st, sw, sh, auto if g == "auto" else get_preset(g)) for g, _ in grades}
        img["raw"] = still(src, st, sw, sh, "")   # 濾鏡調淡 = 跟原色混
        shots.append({"t": round(t, 1), "text": c["text"], "hl": hl, "img": img})
    if not from_source:
        print("[提醒] 對不到原始影片,畫面改從這支預覽抽;如果它已經調過色,看到的色調會比成品重一點")

    # 工具包附的字型要跟網頁放一起(瀏覽器不讓本機網頁往上層讀檔)
    fonts = {}
    for name, f in FONTS.items():
        try:
            copy_fonts(name, review)
        except FileNotFoundError:
            print(f"[提醒] 少了「{name}」的字型檔,這次不列(更新工具包就會有)")
            continue
        fonts[name] = {"families": f["families"], "weight": f["weight"], "face": font_face_css(name)}

    data = {"w": vw, "h": vh, "shots": shots, "fonts": fonts, "grades": [(g, n, NOTES.get(n, "")) for g, n in grades],
            "start": START,
            "safeBottom": round(vh * 0.235),
            "igCover": round(vh * 0.11),   # iPhone 實際畫面量到:帳號那一行從底部往上約 10.7% 開始
            "safeRight": round(vw * 0.11), "current": cur, "raw": raw}
    tpl = (KIT / "風格室.html").read_text(encoding="utf-8")
    if MARK not in tpl:
        print("[X] 風格室.html 裡找不到資料標記(舊版?先更新工具包)")
        return 1
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = review / "風格室.html"
    out.write_text(tpl.replace(MARK, f"<script>window.__風格室 = {blob};</script>"), encoding="utf-8")
    print(f"[OK] 產生 {out}({len(grades)} 種濾鏡,{len(fonts)} 種字型)")
    if "--no-open" not in argv:
        try:
            from open_file import open_for_user
            open_for_user(out)
        except Exception as e:
            print(f"[提醒] 已產生,但沒自動打開({e})。請打開:{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
