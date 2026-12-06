"""截取模板：從模擬器截圖 → 用滑鼠框選按鈕 → 存成 assets/<名稱>.png

用法：python tools\\capture_template.py retry
     （框選後按 Enter／空白鍵確認，按 c 取消）
截圖會先縮放到 base_width，所以模板跟解析度無關。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import AdbDevice  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    name = sys.argv[1].removesuffix(".png") if hasattr(str, "removesuffix") else sys.argv[1].replace(".png", "")
    cfg = load_config()
    dev = AdbDevice(resolve_adb(cfg["adb_path"]), cfg["serial"])
    dev.connect()
    img = dev.screenshot()
    s = cfg["base_width"] / img.shape[1]
    img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)

    x, y, w, h = cv2.selectROI(f"框選 {name}", img, showCrosshair=True)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        print("已取消")
        return
    out_dir = os.path.join(ROOT, "assets")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name + ".png")
    cv2.imencode(".png", img[y:y + h, x:x + w])[1].tofile(path)
    print("已儲存", path)


if __name__ == "__main__":
    main()
