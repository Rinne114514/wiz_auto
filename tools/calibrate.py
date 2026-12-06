"""校正卡片位置：在「戰鬥畫面」執行，由左到右依序框選 5 張卡，結果寫回 config.json"""
import json
import os
import sys

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import AdbDevice  # noqa: E402


def main():
    cfg = load_config()
    dev = AdbDevice(resolve_adb(cfg["adb_path"]), cfg["serial"])
    dev.connect()
    img = dev.screenshot()
    s = min(1.0, 900 / img.shape[0])
    disp = cv2.resize(img, None, fx=s, fy=s)
    dh, dw = disp.shape[:2]

    boxes = []
    for i in range(1, 6):
        x, y, w, h = cv2.selectROI(f"框選第 {i} 張卡（Enter 確認，c 取消）", disp, showCrosshair=False)
        cv2.destroyAllWindows()
        if w == 0:
            print("已取消")
            return
        boxes.append([round(x / dw, 3), round(y / dh, 3), round((x + w) / dw, 3), round((y + h) / dh, 3)])

    path = os.path.join(ROOT, "config.json")
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw["card_boxes"] = boxes
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=4)
    print("已寫入 config.json：", boxes)


if __name__ == "__main__":
    main()
