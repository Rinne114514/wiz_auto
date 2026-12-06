"""把手機版（mobile 資料夾）傳到模擬器裡的 AutoJs6 腳本資料夾

用法：python tools\\push_mobile.py [--serial 127.0.0.1:5585]
會使用 config.json 的裝置與 adb（藍疊請用 HD-Adb），傳到 /sdcard/脚本/wiz_mobile/
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import CREATE_NO_WINDOW  # noqa: E402

DEST = "/sdcard/脚本/wiz_mobile"


def run(adb, *args, timeout=120):
    r = subprocess.run([adb] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, creationflags=CREATE_NO_WINDOW)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "ignore").strip()


ASSETS = ["gift_receive", "gift_filter_spirit", "gift_filter_all", "gift_dialog", "gift_dialog_ok",
          "gift_all_off", "gift_all_on", "gift_next_page", "gift_first_page", "gift_full", "gift_full_no",
          "menu_gift", "page_dialog", "page_ok", "sell_menu", "sell_shop", "sell_nyan", "sell_tab",
          "sell_back", "sell_btn", "sell_yes", "sell_no", "sell_ok", "sell_cancel", "sell_empty_count"]
# 禮物盒下方頁數「123/456」的數字樣板（1080 寬截圖，手機版用來讀頁數，不需 OCR）
ASSETS += ["page_digit_" + c for c in list("0123456789") + ["slash"]]


def build_cards_json(path):
    """依 card\\ 內的圖示重新計算階級與屬性（與電腦版介面相同的判斷方式）"""
    import json
    import cv2
    import numpy as np
    import gift_gui
    card_dir = os.path.join(ROOT, "card")
    out = {}
    for f in sorted(os.listdir(card_dir)):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in (".webp", ".png", ".jpg", ".jpeg"):
            continue
        img = cv2.imdecode(np.fromfile(os.path.join(card_dir, f), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        rank, elem = gift_gui.analyze_card(img)
        out[stem] = {"rank": rank, "elem": elem}
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=1)
    return len(out)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", help="指定裝置，例如 127.0.0.1:5585（不填則用 config.json 的裝置）")
    ap.add_argument("--dest", help="目的資料夾（AutoJs6 的工作路徑），預設 /sdcard/脚本/wiz_mobile")
    args = ap.parse_args()
    global DEST
    if args.dest:
        DEST = args.dest.rstrip("/")
    cfg = load_config()
    adb = resolve_adb(cfg["adb_path"])
    serial = args.serial or cfg["serial"]
    mobile = os.path.join(ROOT, "mobile")
    print(f"adb：{adb}\n裝置：{serial}\n目的：{DEST}\n")
    n = build_cards_json(os.path.join(mobile, "cards.json"))
    print(f"已產生 cards.json（{n} 張卡）")
    if ":" in serial:
        print(run(adb, "connect", serial)[1])
    # 有些模擬器（如 MSI App Player）限制 shell 指令；adb push 會自動建立資料夾，所以失敗也繼續
    code, out = run(adb, "-s", serial, "shell", f"mkdir -p '{DEST}/assets' '{DEST}/card'")
    if code != 0:
        print(f"（shell 指令被模擬器限制：{out}，改由傳檔時自動建立資料夾）")
    jobs = [(os.path.join(mobile, f), f"{DEST}/{f}") for f in ("main.js", "cards.json", "project.json", "icon.png")]
    jobs += [(os.path.join(ROOT, "assets", a + ".png"), f"{DEST}/assets/{a}.png") for a in ASSETS]
    card_dir = os.path.join(ROOT, "card")
    jobs += [(os.path.join(card_dir, f), f"{DEST}/card/{f}") for f in sorted(os.listdir(card_dir))
             if os.path.splitext(f)[1].lower() in (".webp", ".png", ".jpg", ".jpeg")]
    fail = 0
    for i, (src, dst) in enumerate(jobs, 1):
        code, out = run(adb, "-s", serial, "push", src, dst)
        if code != 0:
            fail += 1
            print(f"✘ {os.path.basename(src)}：{out}")
            if i == 1:
                print("第一個檔案就傳送失敗，停止。請把這個視窗截圖回報。")
                return
        if i % 20 == 0 or i == len(jobs):
            print(f"  已傳送 {i}/{len(jobs)}")
    # 驗證：把 main.js 下載回來比對（pull 不受 shell 限制）
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), "wiz_mobile_verify.js")
    if os.path.exists(tmp):
        os.remove(tmp)
    code, out = run(adb, "-s", serial, "pull", f"{DEST}/main.js", tmp)
    same = code == 0 and os.path.exists(tmp) and \
        open(tmp, "rb").read() == open(os.path.join(mobile, "main.js"), "rb").read()
    print(f"\n完成（失敗 {fail} 個）")
    if same:
        print(f"✔ 驗證成功：模擬器內確實有 {DEST}/main.js")
        print("若 AutoJs6 裡看不到，請檢查：")
        print("  1. AutoJs6 → 設定 → 工作路徑（或「腳本資料夾」）是哪個資料夾")
        print("  2. AutoJs6 是否已開啟「所有檔案存取權」（Android 設定 → 應用程式 → AutoJs6 → 權限）")
        print(f"  也可在 AutoJs6 的檔案頁面直接瀏覽到 {DEST} 執行 main.js")
    else:
        print(f"✘ 驗證失敗：無法從模擬器讀回 {DEST}/main.js（{out}）")


if __name__ == "__main__":
    main()
