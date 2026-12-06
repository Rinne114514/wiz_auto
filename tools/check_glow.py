r"""顯示目前戰鬥畫面 5 張卡的發光數值，用來調整 config.json 的 glow_threshold
用法：python tools\check_glow.py            （從模擬器即時截圖）
     python tools\check_glow.py 圖片.png
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import AdbDevice  # noqa: E402
from wiz.bot import WizBot  # noqa: E402


def main():
    cfg = load_config()
    if len(sys.argv) > 1:
        img = cv2.imdecode(np.fromfile(sys.argv[1], np.uint8), cv2.IMREAD_COLOR)
        bot = WizBot(None, cfg, ROOT)
    else:
        dev = AdbDevice(resolve_adb(cfg["adb_path"]), cfg["serial"])
        dev.connect()
        img = dev.screenshot()
        bot = WizBot(dev, cfg, ROOT)
    th = cfg["glow_threshold"]
    for i, box in enumerate(cfg["card_boxes"], 1):
        r = bot.card_glow(img, box)
        print(f"第 {i} 張卡：{r:.3f}  {'發光' if r >= th else '-'}")
    print(f"（門檻 glow_threshold = {th}）")


if __name__ == "__main__":
    main()
