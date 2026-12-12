"""gen_captions.py — turn a captions JSON into a lint-safe HyperFrames index.html.

Why this exists: writing the subtitle composition by hand re-discovers the same
traps every time (video needs data-start; subtitles need a high z-index or they
render BEHIND the video; each timed element needs class="clip" + data-* + a
unique id; the font needs an @font-face or it silently falls back to 黑體).
This generator bakes all of those in. The engineering that must not break is
fixed; the creative — phrasing, which words to highlight, and whatever effects /
sprites / b-roll you add — stays free.

Input: a captions JSON, a list of
    {"start": float, "end": float, "text": str, "hl": "substring"?}
`hl` is optional; that substring is painted yellow (colour only, same font).

字幕第二段特效(特效層 G 才加,都寫在 captions.json,重產字幕不會洗掉):
    "line2": "滋生細菌"   兩行字幕:text 的「結尾」那段變成第二行,講到才進場(第一行 = 前面那段)。
                          有 line2 的句子不再塗第一行的黃字。line2 不是 text 的結尾 → 印 ⚠、照一行出。
    "enter": rise|stamp|slide|drop|type|pop   第二行怎麼進場(可省略 = 自動輪替)
    "line2_at": 秒        手動指定第二行進場(可省略)
    "line2_sfx": false    這句不配音效
    "kw_fx": marker|punch|box|rise|write   講到 hl 那個詞才動。沒寫 = 照舊靜態塗黃
                          marker 螢光筆從左刷過去 / punch 變色彈一下 / box 後面跳出色塊 / rise 從下面跑上來 / write 換手寫字、像寫上去
    "kw_at": 秒           手動指定螢光筆時間(可省略)
    "kw_sfx": false       這句螢光筆不配提示音(預設配相機對焦「嗶」)
    "peak": true          情緒高點大字:這句的 hl(或第二行)改用手寫的辰宇落雁體、放大 1.6 倍。
                          只給少數情緒高點(例「貴婦的狀態」這種轉變後的結果),一支最多 2 句;
                          不用在資訊、數字、步驟上(教練 2026-12-08 字體規則)。字型檔自動複製到 index.html 旁的 fonts/。
    "in": cut|fade|glitch|rise|zoom|typing   整句怎麼進場(可省略:有 hl 用 fade,沒有用 cut)
                          中文也認:切換/淡入/條紋/升上來/放大/電腦輸入。用量上限見 ENTRY_* 註解
  重點字(hl)一律放大 1.2 倍、底部對齊(emphasis 款照舊 1.4 倍)。
  進場時間照「字的位置」算:edl_to_captions 寫的 char_times(每個字的秒數)→ 那個字的時間;
  沒有 char_times、或字改過長度對不上 → 退回比例估算(句首 + 句長 × 前面字數 / 總字數)。
  第二行的音效寫進 sfx_cues.json(跟 transitions.py 同一份),第 7 步 sfx_cues.py mix 一次混。
  --l2-style soft(預設,黃字黑框 84px)/ mid(96px 描邊)/ heavy(120px 粗描邊):使用者說「第二行大一點、強一點」就調這個。

The emitted index.html has clearly-marked CREATIVE LAYER / CREATIVE TIMELINE
slots. Add title cards, pixel sprites, b-roll cutaways, camera moves there, then
`npx hyperframes lint` (should pass clean) and render.

Usage:
    python helpers/gen_captions.py captions.json \
        --video preview_v7.mp4 --w 1080 --h 1920 --duration 84.63 \
        --font 宋體 -o index.html

Fonts (two presets — pick by 中文 name). Each lists BOTH platform families:
    宋體  → "Source Han Serif TC VF" (Mac 裝的 VF 變數字型) +
            "Source Han Serif TC"    (Windows 裝的靜態子集,family 沒 VF)
            兩個名字都列才能跨平台不出包;繁中一定要 TC。
    黑體  → "PingFang TC" (Mac) + "Microsoft JhengHei" (Windows 正黑體), weight 700
    圓體 / 什錦黑 / 楷體 → 工具包附的字型檔,自動複製到 index.html 旁的 fonts/
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sfx_cues  # noqa: E402

FONTS = {
    "宋體": {"families": ["Source Han Serif TC VF", "Source Han Serif TC"], "weight": 600},
    "黑體": {"families": ["PingFang TC", "Microsoft JhengHei"], "weight": 700},
    # 下面這幾款隨工具包附檔(freecut/templates/,都是 OFL 1.1 可商用),不用安裝:
    # 產字幕時把檔案複製到 index.html 旁的 fonts/。單一粗細,宣告成 100-900 才不會被瀏覽器再假加粗一次。
    "圓體": {"families": ["KitRounded"], "weight": 700, "file": "GenSenRounded2TW-B.otf"},       # 源泉圓體:圓潤、親切、好讀
    "什錦黑": {"families": ["KitMaoken"], "weight": 700, "file": "MaokenAssortedSans-TC.ttf",    # 貓啃什錦黑:活潑手繪
            "digits": "GenSenRounded2TW-B.otf"},   # 它的 0 帶斜線(像 Ø),數字改借源泉圓體
    "楷體": {"families": ["KitKai"], "weight": 700, "file": "LXGWWenKaiTC-Medium.ttf"},          # 霞鶩文楷:斯文、安靜
}
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def recolor(css: str, hl_color: str | None) -> str:
    """重點色:把樣式裡的黃換成指定顏色(沒指定就原樣)。第一行、第二行、螢光筆一起換,整支才同一色。
    INK = 疊在重點色上面的字:底色亮就用黑字,底色深就用白字。"""
    css = re.sub(r"#FFD400|#FFDD55", hl_color, css, flags=re.I) if hl_color else css
    return css.replace("INK", ink(hl_color or "#FFD400"))


def ink(color: str) -> str:
    r, g, b = (int(color[k:k + 2], 16) for k in (1, 3, 5))
    return "#111111" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#FFFFFF"


def font_files(name: str) -> list[str]:
    f = FONTS[name]
    return [f[k] for k in ("file", "digits") if f.get(k)]


def font_face_css(name: str) -> str:
    """這款字要的 @font-face。附檔的字從 fonts/ 讀;digits = 數字改借另一款字。"""
    f, out = FONTS[name], []
    for fam in f["families"]:
        if not f.get("file"):
            out.append(f'@font-face {{ font-family:"{fam}"; src: local("{fam}"); }}')
            continue
        for file, rng in ((f["file"], ""), (f.get("digits"), " unicode-range:U+30-39;")):
            if file:
                out.append(f'@font-face {{ font-family:"{fam}"; src: url("fonts/{file}"); font-weight:100 900; font-display:block;{rng} }}')
    return "\n".join("      " + x for x in out)


def copy_fonts(name: str, folder: Path, hand: bool = False) -> None:
    """附檔的字型複製到 folder/fonts/(瀏覽器不讓本機網頁往上層讀檔)。"""
    import shutil
    for file in font_files(name) + ([PEAK_FONT_FILE] if hand else []):
        src, dst = TEMPLATES / file, folder / "fonts" / file
        if not src.exists():
            raise FileNotFoundError(f"找不到字型 {src}。工具包可能太舊或更新沒下載完,先更新再跑一次。")
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

# 字幕樣式(可選)。classic = 現行預設,不加 --style 就跟以前一模一樣。
# 其餘是給學員挑的變化款,全部純 CSS、直式原生、不需下載任何 block。
# hl 關鍵字:多數款塗黃,emphasis 款則把關鍵字放大。
STYLES = {
    "classic":  {"label": "經典款(黑框)",
                 "inner": "display:inline-block; padding:10px 26px; border-radius:14px; background:rgba(0,0,0,0.72); box-shadow:0 4px 18px rgba(0,0,0,0.35); -webkit-box-decoration-break:clone; box-decoration-break:clone;",
                 "kw": "color:#FFD400;"},
    "clean":    {"label": "乾淨無框粗體",
                 "inner": "display:inline-block; font-weight:800; text-shadow:0 3px 14px rgba(0,0,0,0.85),0 1px 2px rgba(0,0,0,0.9);",
                 "kw": "color:#FFD400;"},
    "outline":  {"label": "描邊款(TikTok)",
                 "inner": "display:inline-block; font-weight:800; -webkit-text-stroke:7px #000; paint-order:stroke fill;",
                 "kw": "color:#FFD400;"},
    "neon":     {"label": "霓虹發光",
                 "inner": "display:inline-block; font-weight:800; color:#eafcff; text-shadow:0 0 8px #00e5ff,0 0 22px #00b4ff,0 0 40px #0077ff;",
                 "kw": "color:#fff;"},
    "gradient": {"label": "漸層填色",
                 "inner": "display:inline-block; font-weight:900; background:linear-gradient(92deg,#ffd36e,#ff5e9c 55%,#8a6bff); -webkit-background-clip:text; background-clip:text; color:transparent; filter:drop-shadow(0 3px 10px rgba(0,0,0,0.6));",
                 "kw": "-webkit-text-fill-color:#fff;"},
    "emphasis": {"label": "重點放大(關鍵字放大)",
                 "inner": "display:inline-block; font-weight:700; text-shadow:0 3px 12px rgba(0,0,0,0.8);",
                 "kw": "font-size:1.4em; font-weight:900; color:#ffd400; vertical-align:-0.06em;"},
    # 風格室用這款:字色、底框、描邊、陰影各自給參數(MIX_DEFAULT),CSS 由 mix_css() 排出來
    "mix":      {"label": "自己配(風格室)", "inner": "", "kw": ""},
}

# 重點字特效(captions.json 的 kw_fx,一句一句挑,哪一款字幕都能用)。2026-12-12 教練:不放風格室,
# 那裡只選一般字幕的長相;重點字怎麼動跟兩行字幕、整句進場一樣是特效層的事,才不會打架。
#   css 重點字的樣子(HL = 重點色,INK = 疊在重點色上的字;單句換色時用 --hl / --ink 蓋掉)  scale 放大幾倍  pad 左右多佔幾個字寬(長句縮小用)
KW_LOOKS = {
    "punch": {"css": "display:inline-block; color:var(--hl,HL); font-size:1.25em; line-height:1.2; margin:0 .04em;", "scale": 1.25, "pad": .12},
    "box":   {"css": "display:inline-block; font-size:1.06em; line-height:1.2; color:var(--ink,INK); background:linear-gradient(var(--hl,HL),var(--hl,HL)) 0 0/100% 100% no-repeat; "
                     "padding:.02em .16em .06em; margin:0 .06em; border-radius:.18em; text-shadow:none; -webkit-text-stroke:0;", "scale": 1.06, "pad": .44},
    "rise":  {"css": "display:inline-block; color:var(--hl,HL); font-size:1.2em; line-height:1.2;", "scale": 1.2, "pad": 0},
    "write": {"css": 'display:inline-block; color:var(--hl,HL); margin:0 .04em; font-family:"KitHand",{FAM}; font-size:1.5em; line-height:1; letter-spacing:.02em;', "scale": 1.5, "pad": .15},
}
HAND_BOLD = " -webkit-text-stroke:.035em currentColor;"   # 手寫字很細,補一點粗才看得清楚
# box "#RRGGBB@濃度" 或 None;box_pad 左右留多寬、box_radius 圓角、stroke_width 看得到的粗細(都是 px);shadow 0-100
MIX_DEFAULT = {"text_color": "#FFFFFF", "box": None, "box_pad": 26, "box_radius": 14,
               "stroke": None, "stroke_width": 4, "shadow": 0}


# 重點字用的手寫字(辰宇落雁體,跟情緒高點大字同一個檔)。只給中文和英文字母;數字、標點退回字幕本來的字型(手寫數字難讀、逗號會飄)
HAND_FACE = ('      @font-face { font-family:"KitHand"; src:url("fonts/ChenYuluoyan-2.0-Thin.ttf") format("truetype"); '
             'font-weight:100 900; font-display:block; unicode-range:U+41-5A,U+61-7A,U+2E80-2FDF,U+3005-3007,U+3400-9FFF,U+F900-FAFF; }')


def box_rgba(box: str) -> str:
    """底色 "#RRGGBB" 或 "#RRGGBB@60"(六成濃) → rgba()。"""
    m = re.fullmatch(r"(#[0-9a-fA-F]{6})(?:@(\d{1,3}))?", box)
    if not m:
        raise ValueError(f"要寫成 #RRGGBB 或 #RRGGBB@濃度(0-100),收到的是 {box}")
    r, g, b = (int(m.group(1)[k:k + 2], 16) for k in (1, 3, 5))
    return f"rgba({r},{g},{b},{min(int(m.group(2) or 100), 100) / 100:g})"


def mix_css(look: dict) -> tuple[str, int]:
    """底框、描邊、陰影 → (CSS, 左右各多佔幾 px)。
    ★ 風格室.html 的 mixCss() 是同一套規則(拉桿要即時),改這裡要一起改。"""
    css, side = "font-weight:700;", 0
    if look["box"]:
        pad = look["box_pad"]
        css += f" background:{box_rgba(look['box'])}; padding:{round(pad * .4)}px {pad}px; border-radius:{look['box_radius']}px;"
        side += pad
    if look["stroke"]:
        css += f" -webkit-text-stroke:{look['stroke_width'] * 2}px {look['stroke']}; paint-order:stroke fill;"   # 一半被字蓋住,所以乘 2
        side += look["stroke_width"]
    if look["shadow"]:
        a = look["shadow"] / 100
        css += f" text-shadow:0 3px 14px rgba(0,0,0,{.85 * a:.2f}),0 1px 3px rgba(0,0,0,{.9 * a:.2f});"
    return css, side


def hand_css(look: dict) -> str:
    """手寫字的加粗。有描邊的話筆畫已經被加粗用掉了,邊改用往八個方向的陰影疊出來。"""
    if not look["stroke"]:
        return HAND_BOLD
    w, c = look["stroke_width"], look["stroke"]
    d = round(w * .7, 1)
    return HAND_BOLD + " text-shadow:" + ",".join(
        f"{x}px {y}px 0 {c}" for x, y in ((w, 0), (-w, 0), (0, w), (0, -w), (d, d), (-d, d), (d, -d), (-d, -d))) + ";"


def style_css(style_key: str, hl_color: str | None = None, look: dict | None = None) -> dict:
    """一款樣式真正要用的 CSS 跟數字。成品(build)、審片頁都從這裡拿,兩邊才會一樣。look 只有 mix 用。"""
    if style_key == "mix":
        look = {**MIX_DEFAULT, **(look or {})}
        css, side = mix_css(look)
        return {"inner": f"display:inline-block; color:{look['text_color']}; " + css, "kw": f"color:{hl_color or '#FFD400'}; font-size:1.2em;",
                "base": look["text_color"], "kw_scale": 1.2, "pad": side}
    st = STYLES[style_key]
    inner, kw = st["inner"], recolor(st["kw"], hl_color)
    # 重點字放大 1.2 倍、底部對齊(2026-10-26,參考 IG 講座剪輯量到金色字比白字高 1.2 倍、底線對齊)。
    # inline 字放大本來就是底部對齊;emphasis 款自己有更大的 1.4 倍,不疊。
    if "font-size" not in kw:
        kw += " font-size:1.2em;"
    pad = re.findall(r"padding:\s*\d+px\s+(\d+)px", inner)
    return {"inner": inner, "kw": kw, "base": "#FFFFFF",
            "kw_scale": float(re.findall(r"font-size:\s*([\d.]+)em", kw)[-1]), "pad": int(pad[-1]) if pad else 0}


def hl_html(text: str, hl: str | None, hl_color: str | None = None, peak: bool = False, fx: str | None = None) -> str:
    t = html.escape(text)
    cls = "kw" + (" peak" if peak else "") + (f" kw-{fx}" if fx else "")
    if hl:
        h = html.escape(hl)
        if h in t:
            # hl_color 覆蓋樣式預設的塗黃色(例:講「藍色」就把那兩個字染藍)。
            style = f' style="color:{html.escape(hl_color)}"' if hl_color else ""
            if fx and hl_color:
                style = f' style="--hl:{html.escape(hl_color)}; --ink:{ink(hl_color)}"'
            t = t.replace(h, f'<span class="{cls}"{style}>{h}</span>', 1)
    return t


# ---- 字幕第二段特效:兩行字幕(line2)+ 螢光筆(kw_fx: marker)----
# 原型與比較:kw_d.py / kw_fx.py(2026-10-06 實測)。教練 選了兩行字幕 C 質感 + 溫和進場、螢光筆。
# 字級時間 → 進場秒數要不要加偏移:實測 6 句,跟「人聲 + 波形手對」的進場點比,
# EDL 對映的逐字稿平均晚 0.08 秒、重轉 preview 的逐字稿平均早 0.01 秒 → 不加。
WORD_LAG = 0.0
PUNCT = set("，。、！？：；「」『』（）—…,.!?:;\"' ")
# 情緒高點大字的手寫字(辰宇落雁體 2.0,OFL 1.1,github.com/Chenyu-otf/chenyuluoyan_thin)。
# 放在 freecut/templates/,工具包更新會帶到;用到時複製進專案的 fonts/,render 才讀得到。
PEAK_FONT_FILE = "ChenYuluoyan-2.0-Thin.ttf"
PEAK_FONT_SRC = Path(__file__).resolve().parent.parent / "templates" / PEAK_FONT_FILE
PEAK_MAX = 2   # 一支最多幾句,多了就不是「高點」
HEAVY = '"CJKHeavy","Source Han Serif TC VF","Source Han Serif TC",sans-serif'
L2_TRACK = 30          # 第二行的時間軌(句子不重疊,一條軌就夠;避開特效層常用的 6-19、轉場的 40+)
ENTRANCES = ["rise", "slide", "drop", "type", "pop", "stamp"]   # 沒寫 enter 時的輪替順序(rise 先:參考 IG 講座剪輯第二行最常這樣進)
# 進場 → (音效 預設包/音效/ 底下, volume, 比進場早/晚幾秒放, 只用前幾秒)
# volume 是量「音效發聲那 0.5 秒」比人聲平均低 ~11dB 調的。hit 有 4 秒長尾,整檔 LUFS 換算會太大聲(對照表的 0.27 剪短用要降)。
L2_SFX = {
    "rise":  ("3-轉場/whoosh-soft.mp3", 0.54, -0.05, 0.4),    # 2026-10-26:從第一行底下冒上來(IG「有超過 / 9000多家店」)
    "stamp": ("4-電影感/hit.mp3", 0.075, -0.04, 0.6),
    "slide": ("3-轉場/woosh-1.mp3", 0.357, -0.05, 0.42),
    "drop":  ("3-轉場/woop.mp3", 0.26, -0.05, 0.4),
    "type":  ("2-介面科技/keyboard-typing.mp3", 1.44, 0.0, 0.5),
    "pop":   ("6-卡通復古/pop.mp3", 0.341, -0.18, 0.6),       # 檔案前面有 0.22 秒空白,提早放
}
# 第二行強度。soft = 教練 選的預設(C 質感:黃字、跟第一行同款黑框);mid / heavy = 使用者說「大一點、強一點」
L2_STYLES = {
    "soft":  {"cap": 84, "pad": 34, "css": "font-weight:700; color:#FFDD55; padding:6px 24px; border-radius:14px; "
                                           "background:rgba(0,0,0,0.72); box-shadow:0 4px 18px rgba(0,0,0,0.35);"},
    "mid":   {"cap": 96, "pad": 22, "css": "font-weight:800; color:#FFD400; -webkit-text-stroke:6px #111; "
                                           "paint-order:stroke fill; text-shadow:0 4px 12px rgba(0,0,0,.45);"},
    "heavy": {"cap": 120, "pad": 22, "css": "font-weight:900; color:#FFD400; -webkit-text-stroke:12px #111; "
                                            "paint-order:stroke fill; text-shadow:0 8px 22px rgba(0,0,0,.55);"},
}
KW_FX = ("marker", *KW_LOOKS)
# 螢光筆的提示音:相機對焦「嗶」(教練 2026-10-07 挑的,Pixabay)。嗶在檔案第 0.78 秒 → 提早 0.68 秒放,
# 嗶落在螢光筆刷到一半(T+0.1)。前面那段是鏡頭對焦的馬達聲,當前導。一樣算在整支音效額度裡。
MARKER_SFX = ("3-轉場/camera-focus.mp3", 1.6, -0.68)   # 教練 耳朵挑的(0.6/1.0/1.6/2.5 選 1.6):嗶只有 0.15 秒,LUFS 公式算的 0.327 會被人聲蓋掉


def _n_units(s: str) -> int:
    return sum(1 for ch in s if ch not in PUNCT and not ch.isspace())


def _onset(c: dict, idx: int) -> tuple[float, str]:
    """text 第 idx 個字開口的秒數。有 char_times(長度跟 text 一樣)就用字的時間,
    否則比例估算(工具箱第 4 點的規則:句首 + 句長 × 前面字數 / 總字數,提早 0.08)。"""
    s, e = float(c["start"]), float(c["end"])
    ct = c.get("char_times")
    if isinstance(ct, list) and len(ct) == len(c["text"]) and 0 <= idx < len(ct):
        try:
            t = float(ct[idx]) + WORD_LAG
            if s - 0.6 <= t <= e:
                return t, "字級時間"
        except (TypeError, ValueError):
            pass
    t = s + (e - s) * _n_units(c["text"][:idx]) / max(1, _n_units(c["text"])) - 0.08
    return t, "比例估算"


def plan_caption_fx(captions: list[dict]) -> tuple[dict, list[str]]:
    """決定每句的第二段特效。回傳 (plan, notes)。
    plan[i] = {"kind": "line2", "line1", "line2", "enter", "T", "src", "sfx"} 或 {"kind": "marker"/"punch"/"box"/"write", "T", "src"}。
    規則(Round 2 實測):同一種進場不連續兩次;stamp 每 30 秒最多 1 次;一分鐘最多 4 個兩行字幕;
    同一個音效 15 秒內不重複。違反的「不連續 / stamp」自動改掉並印出來,密度只提醒(要刪哪句是內容判斷)。"""
    plan, notes = {}, []
    for i, c in enumerate(captions):
        text, s, e = c["text"], float(c["start"]), float(c["end"])
        l2 = c.get("line2")
        if l2:
            l2 = str(l2)
            line1 = text[: len(text) - len(l2)].rstrip() if text.endswith(l2) else ""
            if not text.endswith(l2) or _n_units(line1) < 1:
                notes.append(f"⚠ sub-{i} line2「{l2}」不是「{text}」的結尾(字改過?),這句照一行出")
            elif e - s < 0.6:
                notes.append(f"⚠ sub-{i} 句子只有 {e - s:.2f} 秒,兩段看不出來,這句照一行出")
            else:
                if "line2_at" in c:
                    t, src = float(c["line2_at"]), "手動"
                else:
                    t, src = _onset(c, len(text) - len(l2))
                T = round(min(max(t, s + 0.2), e - 0.3), 3)
                plan[i] = {"kind": "line2", "line1": line1, "line2": l2, "T": T, "src": src}
                if c.get("kw_fx"):
                    notes.append(f"  sub-{i} 有 line2,kw_fx 不用(第二行本身就是重點)")
                continue
        fx = c.get("kw_fx")
        if fx:
            hl = c.get("hl")
            if fx not in KW_FX:
                notes.append(f"⚠ sub-{i} kw_fx「{fx}」不認得({'/'.join(KW_FX)}),照舊靜態塗黃")
            elif not hl or hl not in text:
                notes.append(f"⚠ sub-{i} kw_fx 要搭 hl,而且 hl 要在句子裡,照一般字幕出")
            else:
                if "kw_at" in c:
                    t, src = float(c["kw_at"]), "手動"
                else:
                    t, src = _onset(c, text.index(hl))
                T = round(min(max(t, s + 0.15), max(s + 0.15, e - 0.25)), 3)
                plan[i] = {"kind": fx, "T": T, "src": src}
                if fx == "rise" and not text.rstrip().endswith(hl):
                    notes.append(f"⚠ sub-{i} 重點字「{hl}」後面還有字,下往上出來前中間會空一格。把後面的字一起包進 hl,或換一種")
                if fx in KW_LOOKS and plan.get(i - 1, {}).get("kind") == fx:
                    notes.append(f"⚠ sub-{i} 跟上一句同一種重點字特效({fx}),換一種或拿掉一個")

    # 進場輪替 + 音效
    prev, stamps, last_sfx = None, [], {}
    l2s = sorted((p["T"], i) for i, p in plan.items() if p["kind"] == "line2")
    for T, i in l2s:
        c, p = captions[i], plan[i]

        def ok(k: str) -> bool:
            return k != prev and not (k == "stamp" and stamps and T - stamps[-1] < 30)

        want = c.get("enter")
        if want and want not in L2_SFX:
            notes.append(f"⚠ sub-{i} enter「{want}」不認得(rise/stamp/slide/drop/type/pop),改自動")
            want = None
        if want and not ok(want):
            why = "跟上一句同一種進場" if want == prev else "30 秒內已經有一個 stamp"
            notes.append(f"⚠ sub-{i} enter「{want}」{why},改自動")
            want = None
        if not want:
            k0 = ENTRANCES.index(prev) + 1 if prev in ENTRANCES else 0
            want = next(ENTRANCES[(k0 + k) % len(ENTRANCES)] for k in range(len(ENTRANCES))
                        if ok(ENTRANCES[(k0 + k) % len(ENTRANCES)]))
        p["enter"], prev = want, want
        if want == "stamp":
            stamps.append(T)
        f, vol, off, trim = L2_SFX[want]
        if c.get("line2_sfx") is False:
            p["sfx"] = None
        elif f in last_sfx and T - last_sfx[f] < 15:
            p["sfx"] = None
            notes.append(f"  sub-{i} 音效 {f} 跟 {last_sfx[f]}s 那個太近(< 15 秒),這句不配音效")
        else:
            p["sfx"] = sfx_cues.make_cue(f, T + off, vol, "兩行字幕", note=f"sub-{i} {want} {p['line2']}", trim=trim)
            last_sfx[f] = T
    # 螢光筆提示音:同一個音效 15 秒內不重複;寫 "kw_sfx": false 就不配
    last_mk = None
    for T, i in sorted((p["T"], i) for i, p in plan.items() if p["kind"] == "marker"):
        p, f, vol, off = plan[i], *MARKER_SFX
        if captions[i].get("kw_sfx") is False:
            p["sfx"] = None
        elif last_mk is not None and T - last_mk < 15:
            p["sfx"] = None
            notes.append(f"  sub-{i} 螢光筆提示音跟 {last_mk}s 那個太近(< 15 秒),這句不配")
        else:
            p["sfx"] = sfx_cues.make_cue(f, max(0.0, T + off), vol, "螢光筆", note=f"sub-{i} 對焦嗶 {captions[i]['hl']}")
            last_mk = T
    for k, (T, i) in enumerate(l2s):
        n = sum(1 for T2, _ in l2s if T <= T2 < T + 60)
        if n > 4:
            notes.append(f"⚠ {T:.1f}s 起一分鐘內有 {n} 個兩行字幕(建議最多 4 個),挑掉比較不重要的")
            break
    return plan, notes


# ---- 整句進場(captions.json 的 "in")----
# 2026-10-26:參考 IG 講座剪輯(逐格看完 130 句):超過一半直接切換,有重點字的句子淡入,
# 少數重點句用條紋掃出/升上來/放大;講 AI、輸入的句子用電腦輸入(教練 看樣本選「快速打出來」)。
# 所以預設:有 hl → fade,沒有 → cut;特別的進場由 AI 照句子挑,程式只擋用太多。
ENTRY_KINDS = ("cut", "fade", "glitch", "rise", "zoom", "typing")
ENTRY_ALIAS = {"切換": "cut", "直接切換": "cut", "淡入": "fade", "條紋": "glitch", "條紋掃出": "glitch",
               "升上來": "rise", "放大": "zoom", "電腦輸入": "typing"}
ENTRY_GLITCH_MAX = 2       # 條紋一支最多 2 次(多了像壞掉)
# 8 條就好:每條是一個帶 clip-path 的元素,hyperframes lint 警告整支 ~40 個 clip-path/blur 元素會讓前半段錄成全黑
# (14 條 × 2 句 = 28 個就被警告)。8 條 × 上限 2 句 = 16 個。
GLITCH_SLICES = 8
RISE = .42                 # 下往上的秒數(整句、重點字、第二行共用)
# 每條的上下錯位(px)跟出現順序都寫死(seek 安全,不用 random)
GLITCH_OFFS = [-34, 22, -14, 40, -26, 10, 30, -40]
GLITCH_ORDER = [3, 6, 1, 4, 0, 7, 2, 5]
ENTRY_TYPING_GAP = 15.0    # 電腦輸入 15 秒內最多 1 次(慢、搶戲)
TYPING_STEP = 0.06         # 電腦輸入每個字 0.06 秒(教練 2026-10-26:「應該要快速打出來」,0.19 太慢)
TYPING_SFX = ("2-介面科技/keyboard-typing.mp3", 1.5)   # 對照表:很小聲要放大;只放打字那段


def plan_entries(captions: list[dict], plan: dict) -> tuple[dict, list[str]]:
    """每句的整句進場。回傳 ({i: {"kind", "T", "sfx"}}, notes)。cut 不放進去。"""
    out, notes = {}, []
    glitches, last_typing, prev = 0, None, None
    for i, c in enumerate(captions):
        want = c.get("in")
        want = ENTRY_ALIAS.get(want, want) if isinstance(want, str) else None
        if want and want not in ENTRY_KINDS:
            notes.append(f"⚠ sub-{i} in「{c.get('in')}」不認得(cut/fade/glitch/rise/zoom/typing),改自動")
            want = None
        has_hl = bool(c.get("hl")) and str(c.get("hl")) in c["text"] and plan.get(i, {}).get("kind") != "line2"
        if not want:
            want = "fade" if has_hl else "cut"
        T = float(c["start"])
        if want in ("glitch", "rise", "zoom") and plan.get(i, {}).get("kind") in KW_FX:
            notes.append(f"  sub-{i} 重點字已經有特效,整句進場再動會打架,改淡入")
            want = "fade"
        if want == "typing" and plan.get(i):
            notes.append(f"  sub-{i} 有兩行字幕/螢光筆,電腦輸入會打架,改淡入")
            want = "fade"
        if want == "typing" and last_typing is not None and T - last_typing < ENTRY_TYPING_GAP:
            notes.append(f"⚠ sub-{i} 電腦輸入跟 {last_typing:.1f}s 那句太近(< 15 秒),改淡入")
            want = "fade"
        if want == "glitch" and glitches >= ENTRY_GLITCH_MAX:
            notes.append(f"⚠ sub-{i} 條紋已經用了 {ENTRY_GLITCH_MAX} 次,改淡入")
            want = "fade"
        if want in ("glitch", "rise", "zoom", "typing") and want == prev:
            notes.append(f"⚠ sub-{i} 跟上一句同一種特別進場({want}),改淡入")
            want = "fade"
        prev = want
        if want == "cut":
            continue
        e = {"kind": want, "T": round(T, 3), "sfx": None}
        if want == "glitch":
            glitches += 1
        if want == "typing":
            last_typing = T
            n = _n_units(c["text"])
            f, vol = TYPING_SFX
            e["sfx"] = sfx_cues.make_cue(f, T, vol, "字幕進場", note=f"sub-{i} 電腦輸入 {c['text']}",
                                         trim=round(n * TYPING_STEP + 0.1, 2))
        out[i] = e
    return out, notes


def _typing_html(text: str, hl: str | None, hl_color: str | None = None, peak: bool = False) -> str:
    """電腦輸入:每個字一個 span(先藏起來,佔位不動,所以從固定的左邊打出來);hl 的字包在 kw 裡。"""
    k = text.find(hl) if hl else -1
    style = f' style="color:{html.escape(hl_color)}"' if hl_color else ""
    parts = []
    for j, ch in enumerate(text):
        span = f'<span class="tyc">{"&nbsp;" if ch == " " else html.escape(ch)}</span>'
        if k >= 0 and j == k:
            parts.append(f'<span class="{"kw peak" if peak else "kw"}"{style}>')
        parts.append(span)
        if k >= 0 and j == k + len(hl) - 1:
            parts.append("</span>")
    return "".join(parts)


def _rise_js(target: str, T: float) -> str:
    """下往上跑出來:字從一條看不見的線底下滑上來。遮罩跟位移同一個 ease、同一個距離,線才會停在原地不動。
    教練 2026-12-12 看 0.18 秒的版本:「沒有很絲滑」(30 格只有 5 格,又跟遮罩反方向)→ 0.42 秒、早 0.06 秒起步。"""
    return f"""
      tl.fromTo("{target}", {{ yPercent:125, clipPath:"inset(-25% -25% 100% -25%)" }}, {{ yPercent:0, clipPath:"inset(-25% -25% -25% -25%)", duration:{RISE}, ease:"power2.out" }}, {round(max(0, T - .06), 3)});"""


def _entry_js(kind: str, i: int, T: float, n_chars: int, end: float) -> str:
    t = f"#sub-{i} .sub-inner"
    js = f"\n      // sub-{i} 進場 · {kind} @ {T}"
    if kind == "fade":
        js += f"""
      tl.fromTo("{t}", {{ opacity:0, x:-14 }}, {{ opacity:1, x:0, duration:.15, ease:"power2.out" }}, {T});"""
    elif kind == "glitch":
        # 8 條直條各自從上下錯位、半透明,照打散的順序在 0.25 秒內歸位;底下的整句先藏著
        js += f"""
      tl.set("#gb-{i}", {{ visibility:"hidden" }}, {T});"""
        for k in range(GLITCH_SLICES):
            at = round(T + GLITCH_ORDER[k] * 0.022, 3)
            js += f"""
      tl.fromTo("#gs-{i}-{k}", {{ y:{GLITCH_OFFS[k]}, opacity:0 }}, {{ y:0, opacity:1, duration:.09, ease:"steps(3)" }}, {at});"""
    elif kind == "rise":
        js += _rise_js(t, T)
    elif kind == "zoom":
        js += f"""
      tl.fromTo("{t}", {{ scale:.3, opacity:0, transformOrigin:"50% 100%" }}, {{ scale:1, opacity:1, duration:.2, ease:"back.out(1.5)" }}, {T});"""
    elif kind == "typing":
        # 每個字到時間才出現(visibility,佔位不動 → 從固定的左邊打出來);
        # 游標 = 最新那個字右邊一條黃線;打完每半秒閃一下到句尾(有限次數,seek 安全)
        tt = round(T + n_chars * TYPING_STEP, 3)
        js += f"""
      gsap.utils.toArray("{t} .tyc").forEach((el, k, all) => {{
        const at = {T} + k * {TYPING_STEP};
        tl.set(el, {{ visibility:"hidden", boxShadow:"none" }}, {T});
        tl.set(el, {{ visibility:"visible", boxShadow:"6px 0 0 #FFD400" }}, at);
        if (k < all.length - 1) tl.set(el, {{ boxShadow:"none" }}, at + {TYPING_STEP});
        else for (let b = {tt} + .25; b < {end}; b += .5) {{ tl.set(el, {{ boxShadow:"none" }}, b); tl.set(el, {{ boxShadow:"6px 0 0 #FFD400" }}, b + .25); }}
      }});"""
    return js


def _marker_html(text: str, hl: str, i: int) -> str:
    t, h = html.escape(text), html.escape(hl)
    chars = "".join(f'<span class="mkc">{html.escape(ch)}</span>' for ch in hl)
    mk = (f'<span class="kwmk" id="kwm-{i}"><span class="mkbar" id="mkb-{i}"></span>'
          f'<span class="mkt" id="mkt-{i}">{chars}</span></span>')
    return t.replace(h, mk, 1)


def _kw_js(kind: str, i: int, T: float, color: str, ink_: str) -> str:
    """講到重點字那一刻(字本來就在,位置不動)。box:色塊從左邊長出來、字換成疊在色塊上的顏色;punch:變色、彈一下;write:從左到右寫出來。"""
    t = f"#sub-{i} .kw"
    js = f"\n      // sub-{i} 重點字 · {kind} @ {T}"
    if kind == "box":
        js += f"""
      tl.fromTo("{t}", {{ backgroundSize:"0% 100%", color:"{{BASE}}" }}, {{ backgroundSize:"100% 100%", color:"{ink_}", duration:.16, ease:"power2.out" }}, {T});
      tl.fromTo("{t}", {{ scale:1 }}, {{ scale:1.07, duration:.1, yoyo:true, repeat:1, ease:"power2.out" }}, {T});"""
    elif kind == "rise":
        js += _rise_js(t, T)
    elif kind == "write":
        js += f"""
      tl.fromTo("{t}", {{ clipPath:"inset(-30% 105% -30% -5%)" }}, {{ clipPath:"inset(-30% -10% -30% -5%)", duration:.38, ease:"power1.inOut" }}, {T});"""
    else:
        js += f"""
      tl.fromTo("{t}", {{ color:"{{BASE}}" }}, {{ color:"{color}", duration:.06 }}, {T});
      tl.fromTo("{t}", {{ scale:.82, transformOrigin:"50% 85%" }}, {{ scale:1, duration:.26, ease:"back.out(2.6)" }}, {T});"""
    return js


def _l2_js(kind: str, i: int, T: float, shift: int) -> str:
    t = f"#l2t-{i}"
    js = f"""
      // sub-{i} 兩行字幕 · {kind} @ {T}(第一行往上讓位)
      tl.fromTo("#sub-{i} .sub-inner", {{ y:0 }}, {{ y:-{shift}, duration:{RISE if kind == "rise" else ".2"}, ease:"power2.out" }}, {round(T - .06, 3) if kind == "rise" else T});"""
    if kind == "rise":
        js += _rise_js(t, T)
    elif kind == "drop":
        js += f"""
      tl.fromTo("{t}", {{ opacity:0, y:-50 }}, {{ opacity:1, y:0, duration:.4, ease:"back.out(1.4)" }}, {T});"""
    elif kind == "stamp":
        js += f"""
      tl.fromTo("{t}", {{ opacity:0 }}, {{ opacity:1, duration:.04, ease:"none" }}, {T});
      tl.fromTo("{t}", {{ scale:1.3, rotation:-3 }},
        {{ scale:1, rotation:0, duration:.2, ease:"power2.out", immediateRender:false }}, {T});"""
    elif kind == "slide":
        js += f"""
      tl.fromTo("{t}", {{ opacity:0, x:220 }}, {{ opacity:1, x:0, duration:.38, ease:"back.out(1.2)" }}, {T});"""
    elif kind == "type":
        js += f"""
      tl.fromTo("{t} .l2c", {{ opacity:0, y:12, scale:.85 }}, {{ opacity:1, y:0, scale:1, duration:.16, ease:"power2.out", stagger:.07 }}, {T});"""
    elif kind == "pop":
        js += f"""
      tl.fromTo("{t}", {{ opacity:0, scale:.6 }}, {{ opacity:1, scale:1, duration:.32, ease:"back.out(1.6)" }}, {T});"""
    return js


def _marker_js(i: int, T: float, n: int, base: str = "#ffffff", ink_: str = "#111111", clean: bool = False) -> str:
    off = f'\n      tl.set("#mkt-{i}", {{ textShadow:"none", webkitTextStroke:"0px" }}, {round(T + .1, 3)});' if clean else ""
    return f"""
      // sub-{i} 螢光筆 @ {T}
      gsap.set("#mkb-{i}", {{ scaleX:0, skewX:-6, transformOrigin:"0% 50%" }});
      tl.fromTo("#mkb-{i}", {{ scaleX:0 }}, {{ scaleX:1, duration:.32, ease:"power2.out" }}, {T});
      tl.fromTo("#mkt-{i} .mkc", {{ color:"{base}" }}, {{ color:"{ink_}", duration:.06, stagger:{round(.3 / max(1, n), 3)} }}, {round(T + .03, 3)});
      tl.fromTo("#kwm-{i}", {{ scale:1 }}, {{ scale:1.05, duration:.13, yoyo:true, repeat:1, ease:"power2.out" }}, {round(T + .22, 3)});""" + off


def build(captions: list[dict], video: str, w: int, h: int,
          duration: float, font_key: str, style_key: str = "classic",
          font_size: int = 56, sub_bottom: str = "var(--safe-bottom)",
          l2_style: str = "soft", fx_out: dict | None = None, hl_color: str | None = None,
          look: dict | None = None) -> str:
    """fx_out(可選):傳一個 dict 進來,會填 {"plan", "notes", "cues"}(兩行字幕/螢光筆的決定跟音效)。"""
    f = FONTS[font_key]
    st = STYLES[style_key]
    sc = style_css(style_key, hl_color, look)
    look = {**MIX_DEFAULT, **(look or {})}
    st_inner, st_kw = sc["inner"], sc["kw"]
    # Instagram Reels 安全區。螢幕尺寸 / IG 版本會變動,用比例算不綁單一機型。
    # 數值對齊公開規格(1080x1920):上 ~220px、下 ~450px(UI 蓋住)、右 ~100px(按鈕欄)、左 ~50px。
    # 上=標題列 下=帳號+字幕+音軌+進度條 右=按鈕欄 左=留白。要微調就改這四個係數。
    sz_top, sz_bottom = round(h * 0.115), round(h * 0.235)

    # ★ 安全區只在「用預設值」時保護得到。使用者說「字幕再低一點」而你直接照做,
    # 字幕會安靜地跑進 IG 的介面區(帳號列/進度條會蓋住),而且**在電腦上預覽完全
    # 看不出來** — 要等發到 IG 才發現。所以覆蓋安全區時一定要出聲。
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)px\s*", sub_bottom or "")
    if m and float(m.group(1)) < sz_bottom:
        print(f"⚠ 字幕底部設在 {m.group(1)}px,低於 IG Reels 安全區下緣 {sz_bottom}px。\n"
              f"  發 IG Reels 的話,字幕可能被帳號名稱/字幕列/進度條蓋到"
              f"(電腦上預覽看不出來)。\n"
              f"  發別的平台通常沒差。要貼回安全區就用 --sub-bottom {sz_bottom}px。",
              file=sys.stderr)
    sz_left, sz_right = round(w * 0.05), round(w * 0.11)
    # 每個平台家族各一條 @font-face(宣告本身就能擋 renderer fallback 成通用字型),
    # font-family 全部列上 — 哪個平台裝了哪個,瀏覽器自己挑得到。
    font_faces = font_face_css(font_key)
    fam_stack = ", ".join(f'"{fam}"' for fam in f["families"])
    st_kw = st_kw.replace("{FAM}", fam_stack)

    # ★ 長句自動縮字級。字幕是 nowrap + 置中,寬度超過字幕框(左右各讓出按鈕欄)時
    # 不會換行,而是往右溢出被切掉,而且整句看起來「偏一邊」(選段demo 2026-09-29:
    # 66px 的 14 字句要 924px,框只有 842px,教練 審成品才抓到,五句都中)。
    # 所以逐句量:全形字/標點算 1 個字寬,ASCII 算 0.55,emphasis 款的關鍵字算 1.4,
    # 超出就只把那一句縮到剛好放得下。其他句維持使用者指定的字級。
    room = (w - 2 * round(w * 0.11)) - 2 * sc["pad"] - 8
    kw_scale = sc["kw_scale"]

    def units(text: str, hl: str | None, scale: float = kw_scale, pad: float = 0) -> float:
        u = sum(0.55 if ord(ch) < 0x2E80 else 1.0 for ch in text if not ch.isspace())
        u += 0.55 * sum(1 for ch in text if ch == " ")
        if hl and hl in text:
            u += (scale - 1.0) * sum(0.55 if ord(ch) < 0x2E80 else 1.0 for ch in hl) + pad
        return u

    plan, notes = plan_caption_fx(captions)
    if any(p["kind"] == "write" for p in plan.values()):
        font_faces += "\n" + HAND_FACE
    entries, en_notes = plan_entries(captions, plan)
    notes += en_notes
    en_cues = []
    l2st = L2_STYLES[l2_style]
    mix_l2 = style_key == "mix" and l2_style == "soft"   # 第二行跟著他配的框、描邊、陰影;mid / heavy 是特別要求加重,照舊
    subs, shrunk, l2_clips, fx_js, cues, mk_cues = [], [], [], [], [], []
    for i, c in enumerate(captions):
        dur = round(float(c["end"]) - float(c["start"]), 2)
        p = plan.get(i, {})
        text = p["line1"] if p.get("kind") == "line2" else c["text"]
        hl = None if p.get("kind") == "line2" else c.get("hl")   # 有第二行就不塗第一行(兩個黃搶戲)
        kfx = p.get("kind") if p.get("kind") in KW_LOOKS else None
        if kfx:
            u = units(text, hl, KW_LOOKS[kfx]["scale"], KW_LOOKS[kfx]["pad"])
        else:
            u = units(text, hl if p.get("kind") != "marker" else None) + (0.1 if p.get("kind") == "marker" else 0)
        size_attr = ""
        if u * font_size > room:
            fs = int(room / u * 10) / 10
            size_attr = f' style="font-size:{fs}px"'
            shrunk.append((i, text, fs))
        en = entries.get(i)
        if p.get("kind") == "marker":
            inner = _marker_html(text, hl, i)
        elif en and en["kind"] == "typing":
            inner = _typing_html(text, hl if hl and hl in text else None, c.get("hl_color"), bool(c.get("peak")))
        else:
            inner = hl_html(text, hl, c.get("hl_color"), bool(c.get("peak")), kfx)
        if kfx:
            kc = c.get("hl_color") or hl_color or "#FFD400"
            fx_js.append(_kw_js(kfx, i, p["T"], kc, ink(kc)).replace("{BASE}", sc["base"]))
        en_cls = " en-glitch" if en and en["kind"] == "glitch" else ""
        if en and en["kind"] == "glitch":
            n = GLITCH_SLICES
            slices = "".join(
                f'<span class="gls" id="gs-{i}-{k}" style="clip-path:inset(-30% {round(100 - (k + 1) * 100 / n, 3)}% -30% {round(k * 100 / n, 3)}%)">{inner}</span>'
                for k in range(n))
            inner = f'<span class="glb" id="gb-{i}">{inner}</span>{slices}'
        subs.append(
            f'      <div id="sub-{i}" class="clip sub"{size_attr} data-start="{c["start"]}" '
            f'data-duration="{dur}" data-track-index="5">'
            f'<span class="sub-inner{en_cls}">{inner}</span></div>'
        )
        if en:
            fx_js.append(_entry_js(en["kind"], i, en["T"], len(text), float(c["end"])))
            if en.get("sfx"):
                en_cues.append(en["sfx"])
        if p.get("kind") == "line2":
            T, l2 = p["T"], p["line2"]
            fs2 = int(min(l2st["cap"], 800 / max(1, units(l2, None))))
            shift = int(fs2 * 1.2 + l2st["pad"])
            if mix_l2 and look["box"]:   # 底框留得大,第一行就要讓更多
                shift = max(shift, int(fs2 * 1.1 + 2 * round(look["box_pad"] * .4) + 12))
            body = ("".join(f'<span class="l2c">{"&nbsp;" if ch == " " else html.escape(ch)}</span>' for ch in l2)
                    if p["enter"] == "type" else html.escape(l2))
            l2_clips.append(f'      <div id="l2-{i}" class="clip l2w" data-start="{T}" '
                            f'data-duration="{round(float(c["end"]) - T, 3)}" data-track-index="{L2_TRACK}">'
                            f'<span class="l2{" peak" if c.get("peak") else ""}" id="l2t-{i}" style="font-size:{fs2}px">{body}</span></div>')
            fx_js.append(_l2_js(p["enter"], i, T, shift))
            if p["sfx"]:
                cues.append(p["sfx"])
        elif p.get("kind") == "marker":
            if style_key == "mix":   # 字色、重點色是使用者挑的:刷過去以後字要換成看得清楚的顏色,陰影和描邊拿掉
                fx_js.append(_marker_js(i, p["T"], len(hl), look["text_color"], ink(hl_color or "#FFD400"), True))
            else:
                fx_js.append(_marker_js(i, p["T"], len(hl)))
            if p.get("sfx"):
                mk_cues.append(p["sfx"])
    subs_html = "\n".join(subs)
    if fx_out is not None:
        fx_out.update(plan=plan, notes=notes, cues=cues, mk_cues=mk_cues, entries=entries, en_cues=en_cues)

    used = {p["kind"] for p in plan.values()}
    fx_css = ""
    for k in [k for k in KW_LOOKS if k in used]:
        css = KW_LOOKS[k]["css"].replace("HL", hl_color or "#FFD400").replace("INK", ink(hl_color or "#FFD400")).replace("{FAM}", fam_stack)
        fx_css += f"      .kw-{k} {{ -webkit-text-fill-color:currentColor; {css}{hand_css(look) if k == 'write' else ''} }}   /* 重點字特效(captions.json 的 kw_fx) */\n"
    peaks = [i for i, c in enumerate(captions) if c.get("peak")]
    hands = len(peaks) + sum(p["kind"] == "write" for p in plan.values())
    for i in peaks:
        c, p = captions[i], plan.get(i, {})
        if p.get("kind") != "line2" and not (c.get("hl") and str(c["hl"]) in c["text"]):
            notes.append(f"⚠ sub-{i} 有 peak 但沒有 hl 也沒有第二行,手寫字沒地方放(要指定 hl 那個詞)")
        if re.search(r"[0-9０-９]", str(c.get("hl") or p.get("line2") or "")):
            notes.append(f"⚠ sub-{i}「{c['text']}」手寫字放在數字上。規則:手寫只給情緒高點,數字用宋體/黑體")
    if hands > PEAK_MAX:
        notes.append(f"⚠ 手寫字用了 {hands} 句(上限 {PEAK_MAX}),太多就不是高點了,挑最重要的留")
    if peaks:
        fx_css += f"""      /* ==== 情緒高點大字(captions.json 的 peak):hl 或第二行改用手寫的辰宇落雁體 ==== */
      @font-face {{ font-family:"ChenYuluoyan"; src:url("fonts/{PEAK_FONT_FILE}") format("truetype"); font-display:block; }}
      .kw.peak {{ font-family:"ChenYuluoyan", serif; font-weight:400; font-size:1.6em; letter-spacing:.02em; }}
      .l2.peak {{ font-family:"ChenYuluoyan", serif; font-weight:400; }}
"""
    l2_css, l2_fam = recolor(l2st["css"], hl_color), HEAVY
    if mix_l2:
        l2_css, l2_fam = f"color:{hl_color or '#FFD400'}; " + mix_css(look)[0], f"{fam_stack},sans-serif"
    elif font_key != "宋體":   # 備用字型用這支片選的那款:HEAVY 寫死宋體,lint 會報「沒宣告的字型」
        l2_fam = f'"CJKHeavy",{fam_stack},sans-serif'
    if "line2" in used:
        fx_css += f"""      /* ==== 兩行字幕(captions.json 的 line2,強度 {l2_style}):第一行 = 鋪陳,第二行 = 重點,講到才進場 ====
         第二行在第一行後面一層(z 19),整組底線不變、往上長。改內容請改 captions.json 重跑 gen_captions。 */
      @font-face {{ font-family:"CJKHeavy";
        src: local("FZLTTHB--B51-0"), local("Lantinghei TC Heavy"), local("PingFangTC-Semibold"),
             local("MicrosoftJhengHeiBold"), local("Microsoft JhengHei Bold"); font-weight:100 900; }}
      .l2w {{ position:absolute; left:0; right:0; bottom:{sub_bottom}; text-align:center; z-index:19; pointer-events:none; }}
      .l2 {{ display:inline-block; font-family:{l2_fam}; line-height:1.1; white-space:nowrap; {l2_css} }}
      .l2 .l2c {{ display:inline-block; }}
"""
    if "marker" in used:
        fx_css += recolor("""      /* ==== 螢光筆(captions.json 的 kw_fx: marker):講到關鍵字時黃色螢光筆從左刷過去、字變黑 ==== */
      .kwmk { position:relative; display:inline-block; margin:0 .12em; }
      .kwmk .mkbar { position:absolute; z-index:1; left:-.04em; right:-.04em; top:.15em; bottom:.1em;
        background:#FFD400; border-radius:.1em .22em .12em .2em; }
      .kwmk .mkt { position:relative; z-index:2; color:#fff; }
      .kwmk .mkc { -webkit-text-fill-color:currentColor; }
""", hl_color)
    if any(e["kind"] == "glitch" for e in entries.values()):
        fx_css += """      /* ==== 條紋掃出(captions.json 的 in: glitch):整句切成 8 條直條疊在原位,
         每條從上下錯位歸位(參考 IG「一堆問題」的訊號雜訊感)。.glb 是佔位的整句(藏起來撐住框的大小) ==== */
      .en-glitch { position:relative; }
      .en-glitch .gls { position:absolute; left:0; top:0; right:0; bottom:0; padding:inherit;
        white-space:nowrap; text-align:center; }
"""
    fx_clips = ("\n" + "\n".join(l2_clips)) if l2_clips else ""
    fx_js_block = ("\n      /* ==== CAPTION FX:gen_captions 依 captions.json(line2 / kw_fx / in)產生,"
                   "要改請改 captions.json 重跑 ==== */" + "".join(fx_js) + "\n") if fx_js else ""
    if shrunk:
        print(f"長句縮字級({len(shrunk)} 句超過字幕框 {room}px,只縮這幾句):", file=sys.stderr)
        for i, t, fs in shrunk:
            print(f"  sub-{i}  {fs}px  {t}", file=sys.stderr)

    return f'''<!doctype html>
<html lang="zh-Hant">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
    <style>
      /* @font-face is REQUIRED even for a system font — the declaration alone
         stops the renderer falling back to a generic face. */
{font_faces}
      * {{ margin:0; padding:0; box-sizing:border-box; }}
      html, body {{ width:{w}px; height:{h}px; overflow:hidden; background:#000; }}
      #root {{
        position:absolute; inset:0;
        /* Instagram Reels 安全區(可調)。重要元素別進下 ~450px(帳號/字幕/進度條)
           與右 ~100px(按鈕欄);螢幕/版本會變,故取保守值。 */
        --safe-top:{sz_top}px; --safe-bottom:{sz_bottom}px;
        --safe-left:{sz_left}px; --safe-right:{sz_right}px;
      }}

      /* subtitles: white text on a black box. z-index MUST beat the a-roll
         (a-roll is z-index:1) or captions render behind the video and vanish.
         bottom 用安全區下緣,才不會被 IG 帳號/字幕/進度條蓋到;
         max-width 兩側各清出按鈕欄寬度(取較大的 right,置中對稱)。 */
      .sub {{
        position:absolute; left:50%; bottom:{sub_bottom}; transform:translateX(-50%);
        width:auto; max-width:calc(100% - 2*var(--safe-right)); text-align:center; z-index:20;
        font-family:{fam_stack},sans-serif; font-weight:{f["weight"]};
        font-size:{font_size}px; line-height:1.32; color:#fff; white-space:nowrap;
      }}
      /* 樣式 = {style_key}。sub-inner / kw 由 STYLES 決定;定位與安全區在 .sub。 */
      .sub-inner {{ {st_inner} }}
      .kw {{ {st_kw} }}   /* keyword highlight（樣式決定顏色/大小） */
{fx_css}
      /* ==== CREATIVE LAYER styles: add your title-card / sprite / b-roll / callout CSS here ==== */

    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{duration}"
         data-width="{w}" data-height="{h}">

      <!-- a-roll: data-start="0" is REQUIRED (untimed media diverges preview vs render) -->
      <video id="a-roll" class="clip" src="{video}" muted playsinline
             data-start="0" data-duration="{duration}" data-track-index="0"
             style="position:absolute; inset:0; width:100%; height:100%; object-fit:cover; z-index:1;"></video>
      <audio id="a-roll-audio" src="{video}" data-start="0" data-duration="{duration}"
             data-track-index="2" data-volume="1"></audio>

      <!-- ==== CREATIVE LAYER: title cards, pixel sprites, b-roll cutaways, callouts, montage ====
           Rules that keep lint + render happy:
             - every timed element: class="clip" + data-start + data-duration + data-track-index + a unique id
             - b-roll <video> is its OWN clip (never nested in a timed <div>); unique id; muted
             - overlays that must sit above the video need z-index > 1 (subtitles use 20; keep captions on top)
             - camera moves = GSAP transform on #a-roll (transform-origin ~ "50% 42%" for a centred face)
             - IG 安全區:字卡 / callout / logo / lower-third 一律放進安全區內,用
               var(--safe-top/bottom/left/right)。重要元素別進下 ~450px(帳號/字幕/進度條)與右 ~100px(按鈕欄)。
           Add elements here. -->

      <!-- 安全區參考框:要檢查位置時把下面這段的註解打開(render 前記得再註解回去)。
      <div class="clip" data-start="0" data-duration="{duration}" data-track-index="98"
           style="position:absolute; top:var(--safe-top); bottom:var(--safe-bottom);
                  left:var(--safe-left); right:var(--safe-right);
                  border:2px dashed rgba(0,255,0,.6); z-index:90; pointer-events:none;"></div>
      -->

      <!-- subtitles -->
{subs_html}{fx_clips}
    </div>

    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      gsap.set("#a-roll", {{ transformOrigin: "50% 42%" }});
{fx_js_block}
      /* ==== CREATIVE TIMELINE: add GSAP tweens at absolute output seconds ====
         Only deterministic animation (no Math.random / Date.now / infinite repeat).
         Examples:
           tl.to("#a-roll", {{ scale:1.12, duration:0.28 }}, 65.5);   // punch-in
           tl.to("#a-roll", {{ scale:1.0,  duration:0.5  }}, 67.1);
      */

      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
'''


def main() -> None:
    ap = argparse.ArgumentParser(description="captions.json → lint-safe HyperFrames index.html")
    ap.add_argument("captions", type=Path, help="captions JSON: [{start,end,text,hl?}, ...]")
    ap.add_argument("--video", required=True, help="a-roll filename (relative to index.html)")
    ap.add_argument("--w", type=int, default=1080)
    ap.add_argument("--h", type=int, default=1920)
    ap.add_argument("--duration", type=float, required=True, help="ffprobe duration of the a-roll")
    ap.add_argument("--font", choices=list(FONTS), default="宋體")
    ap.add_argument("--style", choices=list(STYLES), default="classic",
                    help="字幕樣式:classic(預設) / clean / outline / neon / gradient / emphasis;"
                         "mix = 風格室挑的,下面 --text-color 到 --shadow 只有它吃")
    ap.add_argument("--font-size", type=int, default=56,
                    help="字幕字級 px(預設 56)。使用者說「字大一點」就調這個,不要手改 index.html —— "
                         "手改的會在下次重跑 gen_captions 時整個被蓋掉。")
    ap.add_argument("--sub-bottom", default="var(--safe-bottom)",
                    help="字幕離畫面底部多高,例如 340px(預設 var(--safe-bottom) = IG 安全區下緣 451px)。"
                         "調低於 450px 會進到 IG 介面區,發 Reels 可能被帳號列/進度條蓋到 —— 要跟使用者講。")
    ap.add_argument("--hl-color", default=None,
                    help="重點字顏色(例 #FF9EC4),第二行和螢光筆一起換。不給 = 黃")
    ap.add_argument("--text-color", default="#FFFFFF", help="字幕本身的顏色")
    ap.add_argument("--box", default=None, help="底框:#RRGGBB 或 #RRGGBB@60(六成濃)。不給 = 沒有框")
    ap.add_argument("--box-pad", type=int, default=26, help="底框左右留多寬 px(上下是它的四成)")
    ap.add_argument("--box-radius", type=int, default=14, help="底框圓角 px")
    ap.add_argument("--stroke", default=None, help="描邊顏色 #RRGGBB。不給 = 沒有描邊")
    ap.add_argument("--stroke-width", type=int, default=4, help="描邊粗細 px")
    ap.add_argument("--shadow", type=int, default=0, help="陰影濃淡 0-100")
    ap.add_argument("--l2-style", choices=list(L2_STYLES), default="soft",
                    help="兩行字幕第二行的強度:soft(預設,84px 黃字黑框)/ mid(96px 描邊)/ heavy(120px 粗描邊)")
    ap.add_argument("--sfx-cues", type=Path, default=None,
                    help="第二行進場音效寫到哪(預設跟 index.html 同資料夾的 sfx_cues.json;"
                         "只改「兩行字幕」那幾筆,轉場的保留)")
    ap.add_argument("-o", "--out", type=Path, required=True)
    args = ap.parse_args()

    if not args.captions.exists():
        sys.exit(f"captions not found: {args.captions}")
    for flag in ("hl_color", "text_color", "stroke"):
        v = getattr(args, flag)
        if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            sys.exit(f"--{flag.replace('_', '-')} 要寫成 #RRGGBB,收到的是 {v}")
    if args.box:
        try:
            box_rgba(args.box)
        except ValueError as e:
            sys.exit(f"--box:{e}")
    look = {k: getattr(args, k) for k in MIX_DEFAULT}
    if args.style != "mix" and look != MIX_DEFAULT:
        sys.exit("--text-color、--box、--stroke、--shadow 這些要搭 --style mix")
    captions = json.loads(args.captions.read_text(encoding="utf-8-sig"))
    if not isinstance(captions, list) or not captions:
        sys.exit("captions JSON must be a non-empty list of {start,end,text}")

    fx: dict = {}
    html_out = build(captions, args.video, args.w, args.h, args.duration, args.font, args.style,
                     args.font_size, args.sub_bottom, args.l2_style, fx_out=fx, hl_color=args.hl_color, look=look)
    args.out.write_text(html_out, encoding="utf-8")
    try:
        copy_fonts(args.font, args.out.parent, hand=any(p["kind"] == "write" for p in fx["plan"].values()))
    except FileNotFoundError as e:
        sys.exit(str(e))
    if any(c.get("peak") for c in captions):
        import shutil
        dst = args.out.parent / "fonts" / PEAK_FONT_FILE
        if not PEAK_FONT_SRC.exists():
            print(f"⚠ 找不到手寫字型 {PEAK_FONT_SRC}(工具包可能太舊,先更新)。這幾句會退回一般字型。",
                  file=sys.stderr)
        elif not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PEAK_FONT_SRC, dst)
            print(f"wrote {dst}(情緒高點大字用的手寫字型)")

    # 兩行字幕 / 螢光筆:印出每句的決定(時間是字級時間還是比例估算),音效寫進共用的 sfx_cues.json
    for i, p in sorted(fx["plan"].items()):
        c = captions[i]
        if p["kind"] == "line2":
            snd = Path(p["sfx"]["sfx"]).stem if p.get("sfx") else "無音效"
            print(f"兩行字幕 sub-{i}  {p['line1']} / {p['line2']}  {p['enter']} @ {p['T']}({p['src']},{snd})")
        elif p["kind"] != "marker":
            print(f"重點字   sub-{i}  {c['text']} [{c['hl']}] {p['kind']} @ {p['T']}({p['src']})")
        else:
            snd = "對焦嗶" if p.get("sfx") else "無音效"
            print(f"螢光筆   sub-{i}  {c['text']} [{c['hl']}] @ {p['T']}({p['src']},{snd})")
    en = fx["entries"]
    if en:
        cnt = {}
        for e in en.values():
            cnt[e["kind"]] = cnt.get(e["kind"], 0) + 1
        print("整句進場:" + "、".join(f"{k} {v} 句" for k, v in cnt.items())
              + f",其他 {len(captions) - len(en)} 句直接切換")
    for n in fx["notes"]:
        print(n)
    cues_path = args.sfx_cues or args.out.with_name("sfx_cues.json")
    sfx_cues.save(cues_path, "螢光筆", fx["mk_cues"])
    for wmsg in sfx_cues.save(cues_path, "字幕進場", fx["en_cues"]):
        print(wmsg)
    for wmsg in sfx_cues.save(cues_path, "兩行字幕", fx["cues"]):
        print(wmsg)
    if fx["cues"] or fx["mk_cues"] or fx["en_cues"]:
        print(f"wrote {cues_path}({len(fx['cues'])} 個第二行音效、{len(fx['mk_cues'])} 個螢光筆提示音、"
              f"{len(fx['en_cues'])} 個電腦輸入鍵盤聲,"
              f"第 7 步 sfx_cues.py mix 會一起混)")

    # 樣式側檔:給審片頁用,讓預覽字幕跟成品同字型/字級/位置。
    # 學員回報(五份):審片頁用自己的通用樣式,使用者對「不存在的問題」下指令
    # (字級誤報跑出鏡、字型不對白繞兩輪)。把實際參數寫出來,審片頁直接吃。
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)px\s*", args.sub_bottom or "")
    bottom_px = float(m.group(1)) if m else round(args.h * 0.235)  # 預設 = IG 安全區下緣
    style_meta = {
        "font": args.font, "families": FONTS[args.font]["families"],
        "weight": FONTS[args.font]["weight"], "style": args.style,
        "font_size": args.font_size, "video_w": args.w, "video_h": args.h,
        "sub_bottom_px": bottom_px, "l2_style": args.l2_style,
        "hl_color": args.hl_color or ("#FFD400" if args.style == "mix" else None),
        # 審片頁直接用這份 CSS 畫預覽,新樣式不用兩邊各寫一次
        "css": {k: style_css(args.style, args.hl_color, look)[k].replace(
                    "{FAM}", ",".join(f'"{x}"' for x in FONTS[args.font]["families"])) for k in ("inner", "kw")},
        **(look if args.style == "mix" else {}),
    }
    args.out.with_name("樣式.json").write_text(
        json.dumps(style_meta, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"wrote {args.out}  ({len(captions)} subtitles, font={args.font}, style={args.style})")
    print(f"wrote {args.out.with_name('樣式.json')}(審片頁同步樣式用 — 跟 captions.json 一起複製進審片區)")
    print("next: add creative layers in the marked slots → npx hyperframes lint → render")


if __name__ == "__main__":
    main()
