"""點擊診斷：找出 adb 點擊沒有反應的原因

會做的事（都不會影響遊戲資料）：
  1. 記錄模擬器的解析度、螢幕方向、觸控裝置等資訊
  2. 執行一次 input tap 並記錄錯誤訊息
  3. 暫時開啟「指標位置」顯示，在「禮物一覽」標題列（安全位置）按住 1.5 秒並截圖，
     截圖上會看到點擊實際落點的十字線與座標
  4. 關閉「指標位置」
結果存在 diagnose.txt 與 stuck_imgs\\diag_touch.png
"""
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import CREATE_NO_WINDOW  # noqa: E402

TEST_X, TEST_Y = 540, 300   # 「禮物一覽」標題列（1080x1920），點了不會有任何動作


def main():
    cfg = load_config()
    adb = resolve_adb(cfg["adb_path"])
    serial = cfg["serial"]
    lines = []

    def run(*args, timeout=20, binary=False):
        cmd = [adb, "-s", serial] + list(args)
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=timeout, creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            return "(逾時)" if not binary else b""
        if binary:
            return r.stdout
        out = (r.stdout + r.stderr).decode("utf-8", "ignore").strip()
        return f"[返回碼 {r.returncode}] {out}"

    def rec(title, text):
        lines.append(f"===== {title}\n{text}\n")
        print(f"[{title}]\n{text[:600]}\n")

    rec("adb 路徑 / 裝置", f"{adb}\n{serial}")
    rec("adb devices -l", subprocess.run([adb, "devices", "-l"], stdout=subprocess.PIPE,
                                          creationflags=CREATE_NO_WINDOW).stdout.decode("utf-8", "ignore"))
    rec("型號", run("shell", "getprop ro.product.model") + " / " + run("shell", "getprop ro.build.version.release"))
    rec("wm size", run("shell", "wm size"))
    rec("wm density", run("shell", "wm density"))
    rec("螢幕方向", run("shell", "dumpsys window displays | grep -iE 'rotation|cur=|app='"))
    rec("輸入裝置方向", run("shell", "dumpsys input | grep -iE 'SurfaceOrientation|orientation|viewport|DisplayId'"))
    rec("觸控裝置", run("shell", "getevent -p 2>/dev/null | grep -iE 'name|0035|0036|0030'", timeout=10))
    rec("前景 App", run("shell", "dumpsys window | grep -iE 'mCurrentFocus|mFocusedApp'"))
    rec("input tap 測試", run("shell", "input", "tap", str(TEST_X), str(TEST_Y)))

    # 開啟指標位置 → 長按 → 截圖
    rec("開啟指標位置", run("shell", "settings put system pointer_location 1"))
    rec("開啟觸控顯示", run("shell", "settings put system show_touches 1"))
    time.sleep(1.0)
    hold = threading.Thread(target=lambda: rec("長按測試", run(
        "shell", "input", "swipe", str(TEST_X), str(TEST_Y), str(TEST_X), str(TEST_Y), "2500")))
    hold.start()
    time.sleep(1.0)
    png = run("exec-out", "screencap", "-p", binary=True)
    hold.join()
    out_dir = os.path.join(ROOT, "stuck_imgs")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "diag_touch.png"), "wb") as f:
        f.write(png)
    time.sleep(0.5)
    rec("關閉指標位置", run("shell", "settings put system pointer_location 0"))
    rec("關閉觸控顯示", run("shell", "settings put system show_touches 0"))

    with open(os.path.join(ROOT, "diagnose.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("診斷完成：diagnose.txt、stuck_imgs\\diag_touch.png")


if __name__ == "__main__":
    main()
