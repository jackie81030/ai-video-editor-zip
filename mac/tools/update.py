"""檢查並套用更新。用法：python update.py        （有新版就自動更新小檔案）
                       python update.py --check（只檢查，不更新）

更新分兩種：
  小檔案（說明書、小程式、特效技能）→ 這支程式直接從 GitHub 抓下來覆蓋，幾秒鐘
  大檔案（Python、Chrome、模型）    → 很少換；換的時候印出提示，請學員重新下載 zip
學員自己的東西（我的剪輯偏好.md、我的影片、錯誤回報、素材庫裡他加的檔案）永遠不會被動到。
學員（或他的 AI）改過的工具檔：先備份到「我改過的檔案/<日期>/」再換新版，印提醒請 AI 把改的補回去
（Jake 2026-12-11 選「先備份再更新」；判斷方法：檔案的指紋不在 manifest 的 known 清單 = 不是任何一版官方檔）。
沒網路、GitHub 連不到 → 跳過、不影響剪片，但會印原因，也記進 tools/.last_update（回報會帶上）。
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 免安裝版 Python 不會自動找同資料夾的檔案
import common  # noqa: F401
from common import KIT, TOOLS

NEVER_TOUCH = {"我的剪輯偏好.md", "我的資料.md"}
import platform
if sys.platform != "darwin":
    KIT_ZIP = "AI-Cut-Kit-Windows.zip"
else:
    KIT_ZIP = "AI-Cut-Kit-Mac-Intel.zip" if platform.machine() == "x86_64" else "AI-Cut-Kit-Mac.zip"


def ver(s: str):
    return tuple(int(x) for x in s.strip().split("."))


def get(url: str, timeout=8) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


BACKUP_DIR = "我改過的檔案"
BACKED_UP: list[str] = []   # startup.py 讀這個，在總結提醒 AI


def note(status: str):
    """記下這次更新的結果。send_report.py 會把它附在回報的環境資訊裡（2026-12-11：學員停在舊版好幾天，回報看不出為什麼）。"""
    import datetime
    try:
        (TOOLS / ".last_update").write_text(f"{datetime.date.today().isoformat()} {status}\n", encoding="utf-8")
    except OSError:
        pass


# 舊版 zip 誤放了有真人的示範素材、下架的音效：每次執行都檢查，有就刪（不看版本號，所以舊版升上來也會刪）
REMOVE = ["tools/特效型錄/clips", "tools/特效型錄/posters", "tools/特效型錄/index.html",
          "素材庫/b-roll/獲客營-教室全景.mp4", "素材庫/b-roll/審片工具-瀏覽器畫面.mp4",
          "素材庫/b-roll/claude-code-對話畫面-直式填滿.mp4", "素材庫/b-roll/claude-code-對話畫面.mp4",
          "素材庫/b-roll/claude-code-終端機操作.mp4",
          # 下架的音效（v0.8.3）：說明書已不再指到它們，學員電腦上的舊檔也清掉
          "素材庫/預設包/音效/4-電影感/impact-bass-1.mp3", "素材庫/預設包/音效/4-電影感/impact-bass-2.mp3",
          # 下架的紙霧轉場（v0.8.7 誤帶出去，Jake 2026-12-08 看過說像假的）
          "素材庫/預設包/轉場素材/紙霧-1.png", "tools/freecut/helpers/make_paper_mist.py"]


def remove_private():
    import shutil
    for rel in REMOVE:
        p = KIT / rel
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()


def main():
    remove_private()
    cfg = json.loads((TOOLS / "config.json").read_text(encoding="utf-8"))
    base = cfg.get("update_base", "")
    if not base.startswith("http"):
        return  # 還沒設定更新來源
    local = (KIT / "VERSION").read_text().strip() if (KIT / "VERSION").exists() else "0.0.0"
    remote, err = None, None
    for timeout in (8, 20):   # 慢的網路多給一次機會
        try:
            remote = get(base + "VERSION", timeout).decode().strip()
            break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"[:160]
    if remote is None:
        print(f"這次沒檢查到更新（{err}）。不影響剪片，下次開對話會再試。")
        note(f"沒檢查到（{local}；{err}）")
        return
    if ver(remote) <= ver(local):
        print(f"已經是最新版（{local}）。")
        note(f"最新（{local}）")
        return
    if "--check" in sys.argv:
        print(f"有新版：{local} → {remote}")
        return

    try:
        manifest = json.loads(get(base + "manifest.json", 20))
    except Exception as e:  # noqa: BLE001
        print(f"這次沒更新成功（清單下載不到：{type(e).__name__}）。不影響剪片，下次開對話會再試。")
        note(f"失敗（{local}；清單下載不到 {type(e).__name__}）")
        return
    kit_ver = (TOOLS / "KIT_VERSION").read_text().strip() if (TOOLS / "KIT_VERSION").exists() else "0"
    if int(manifest.get("min_kit_version", 0)) > int(kit_ver):
        note(f"要重新下載 zip（{local} → {remote}）")
        print(f"新版（{remote}）需要新的工具包本體。請到下載頁重新下載「{KIT_ZIP}」，"
              "解壓縮後把舊資料夾裡的「我的剪輯偏好.md」和「我的影片」搬過去。")
        return

    known = manifest.get("known")   # {相對路徑: [每一版官方檔的指紋前 16 碼]}；舊 manifest 沒有就照舊直接換
    changed, edited = [], []
    for rel, sha in manifest["files"].items():
        if rel in NEVER_TOUCH or ".." in rel:
            continue
        p = KIT / rel
        cur = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
        if cur == sha:
            continue
        try:
            data = get(base + urllib.request.quote(rel), timeout=30)
        except Exception as e:  # noqa: BLE001
            print(f"更新失敗：{rel} 下載不到（{type(e).__name__}），這次先不更新。")
            note(f"失敗（{local}；{rel} 下載不到）")
            return
        if hashlib.sha256(data).hexdigest() != sha:
            print(f"更新失敗：{rel} 下載不完整，這次先不更新。")
            note(f"失敗（{rel} 下載不完整）")
            return
        if cur and known is not None and cur[:16] not in known.get(rel, []):
            edited.append(rel)   # 不是任何一版官方檔 = 學員或他的 AI 改過
        changed.append((p, data))

    if edited:  # 先備份，全部備份成功才換新版
        import datetime
        import shutil
        dest = KIT / BACKUP_DIR / datetime.date.today().isoformat()
        for rel in edited:
            b = dest / rel
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(KIT / rel, b)
    try:
        for p, data in changed:  # 全部下載成功才一起寫入，不會更新一半
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
    except OSError as e:   # Windows：檔案被別的程式開著
        note(f"失敗（{local}；寫入 {p.relative_to(KIT).as_posix()} 失敗 {type(e).__name__}）")
        raise
    (KIT / "VERSION").write_text(remote + "\n")
    print(f"已更新到 {remote}（{len(changed)} 個檔案）。")
    if edited:
        BACKED_UP.extend(edited)
        print(f"⚠ 其中 {len(edited)} 個檔案這台電腦改過，改過的版本先存在「{BACKUP_DIR}/{dest.name}/」：")
        for rel in edited:
            print(f"   - {rel}")
    note(f"成功（{local} → {remote}" + (f"，{len(edited)} 個改過的檔已備份" if edited else "") + "）")
    return [p.relative_to(KIT).as_posix() for p, _ in changed]


if __name__ == "__main__":
    main()
