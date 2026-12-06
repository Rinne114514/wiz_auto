"""黑貓維茲 自動化腳本 入口

用法（都是先手動進到該畫面再啟動）：
  python main.py            進關後啟動：戰鬥中自動開技能，戰鬥結束自動停止
  python main.py --gift                       打開禮物盒後啟動，再依提示輸入階級與名稱
  python main.py --gift --rank S --name 竹筍精 --count 1
  python main.py --gift --list               依 config.json 的 gift_targets 清單領取
  python main.py --check    檢查連線與缺少的圖片
"""
import argparse
import json
import logging
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from wiz.adb import AdbDevice, DeviceNotFound  # noqa: E402
from wiz.bot import WizBot  # noqa: E402

BATTLE_REQUIRED = ["battle", "skill_tab_ss", "skill_confirm", "close"]
SELL_REQUIRED = ["sell_menu", "sell_shop", "sell_nyan", "sell_tab", "sell_back",
                 "sell_btn", "sell_yes", "sell_ok", "sell_cancel"]
GIFT_REQUIRED = ["gift_receive", "gift_filter_spirit", "gift_dialog", "gift_dialog_ok", "gift_next_page"]


def load_config():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    return {k: v for k, v in cfg.items() if not k.startswith("_")}


def find_bluestacks_adb():
    """藍疊 / MSI App Player 自帶的 HD-Adb（這類模擬器只接受它的完整操作）"""
    import glob
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 r"C:\Program Files", r"D:\Program Files"):
        for p in sorted(glob.glob(os.path.join(base, "BlueStacks*", "HD-Adb.exe"))):
            return p
    return None


def adb_candidates(path="auto"):
    """所有找得到的 adb（依優先順序、去除重複）：指定路徑 → 藍疊 HD-Adb → wiz_auto\\adb → BBchannel →
    雷電 → MuMu → 系統 PATH"""
    import glob
    import shutil
    cands = []
    if path and path != "auto":
        cands.append(path if os.path.isabs(path) else os.path.join(ROOT, path))
    hd = find_bluestacks_adb()
    if hd:
        cands.append(hd)
    cands += [os.path.join(ROOT, "adb", "adb.exe"), r"D:\BBchannel\adb\33.0.2\adb.exe"]
    for base in (r"C:\LDPlayer", r"D:\LDPlayer", r"C:\Program Files\LDPlayer", r"D:\Program Files\LDPlayer"):
        cands += sorted(glob.glob(os.path.join(base, "LDPlayer*", "adb.exe")))
    cands += [
        r"C:\Program Files\Netease\MuMuPlayer\shell\adb.exe",
        r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
        r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    ]
    if shutil.which("adb"):
        cands.append(shutil.which("adb"))
    out, seen = [], set()
    for c in cands:
        c = os.path.normpath(c)
        if os.path.isfile(c) and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def resolve_adb(path):
    cands = adb_candidates(path)
    if not cands:
        raise SystemExit("找不到 adb.exe，請把 adb 放到 wiz_auto\\adb\\ 或在 config.json 的 adb_path 指定")
    return cands[0]


def save_serial(serial):
    save_key("serial", serial)


def save_key(key, value):
    path = os.path.join(ROOT, "config.json")
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw[key] = value
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=4)


def choose_device(devices):
    """設定的裝置不存在時，列出目前的裝置讓使用者選擇"""
    if not devices:
        raise SystemExit("沒有偵測到任何裝置，請確認模擬器已開啟並允許 ADB 連線")
    if len(devices) == 1:
        print(f"自動使用唯一的裝置：{devices[0]}")
        return devices[0]
    print("設定的裝置不存在，目前偵測到：")
    for i, d in enumerate(devices, 1):
        print(f"  {i}. {d}")
    while True:
        c = input("請輸入編號：").strip()
        if c.isdigit() and 1 <= int(c) <= len(devices):
            return devices[int(c) - 1]


def get_targets(args, cfg):
    if args.list:
        return cfg.get("gift_targets", [])
    if args.name:
        return [{"rank": args.rank, "name": args.name, "count": args.count}]
    print("請輸入要領取的卡片（名稱留空 = 輸入完畢）")
    targets = []
    while True:
        name = input("  卡片名稱：").strip()
        if not name:
            break
        rank = input("  階級（S / A …，不限直接按 Enter）：").strip() or None
        cnt = input("  數量（全部直接按 Enter）：").strip()
        targets.append({"rank": rank, "name": name, "count": int(cnt) if cnt.isdigit() else 0})
    return targets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gift", action="store_true", help="禮物盒領取指定卡片")
    ap.add_argument("--rank", default=None, help="卡片階級，例如 S、A、SS+；不限就省略")
    ap.add_argument("--name", default=None, help="卡片名稱（可只打一部分）")
    ap.add_argument("--count", type=int, default=0, help="領幾張，0 = 全部")
    ap.add_argument("--list", action="store_true", help="使用 config.json 的 gift_targets")
    ap.add_argument("--index", type=int, help="測試用：只領取第 1 頁的第 N 項")
    ap.add_argument("--goto-page", type=int, help="測試用：在禮物盒跳到第 N 頁")
    ap.add_argument("--sell", type=int, nargs="?", const=0, help="販售：--sell 全部賣光；--sell 1 只賣 1 張")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--serial", help="指定裝置，例如 127.0.0.1:5556")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(os.path.join(ROOT, "wiz.log"), encoding="utf-8")],
    )
    log = logging.getLogger("wiz")
    cfg = load_config()

    adb = resolve_adb(cfg["adb_path"])
    dev = AdbDevice(adb, args.serial or cfg["serial"], cfg.get("package"),
                    cfg.get("tap_mode", "swipe"), cfg.get("tap_ms", 120),
                    alt_adbs=adb_candidates(cfg["adb_path"])[1:],
                    allow_fallback=bool(cfg.get("adb_fallback", False)))
    try:
        w, h = dev.connect()
    except DeviceNotFound as e:
        dev.serial = choose_device(e.devices)
        w, h = dev.connect()
        save_serial(dev.serial)
        log.info("已將裝置 %s 存入 config.json", dev.serial)
    log.info("已連線 %s，解析度 %dx%d（adb：%s）", dev.serial, w, h, dev.adb)
    bot = WizBot(dev, cfg, ROOT)

    if args.check:
        for title, names in (("戰鬥", BATTLE_REQUIRED), ("禮物盒", GIFT_REQUIRED)):
            lack = [n for n in names if not bot.v.has(n)]
            log.info("%s圖片：%s", title, "齊全" if not lack else "缺少 " + ", ".join(lack))
        try:
            from wiz import ocr
            ocr.engine()
            log.info("OCR：可用")
        except RuntimeError as e:
            log.info("OCR：%s", e)
        return

    need = SELL_REQUIRED if args.sell is not None else \
        GIFT_REQUIRED if (args.gift or args.index or args.goto_page) else BATTLE_REQUIRED
    missing = [n for n in need if not bot.v.has(n)]
    if missing:
        log.error("缺少圖片：%s", ", ".join(missing))
        return
    try:
        if args.sell is not None:
            bot.run_sell(args.sell or None)
        elif args.goto_page:
            bot.goto_gift_page(args.goto_page)
            bot.save_stuck(dev.screenshot(), f"goto_page_{args.goto_page}")
        elif args.index:
            mode = bot.run_gift_index(args.index)
            if mode and mode != cfg.get("tap_mode"):
                save_key("tap_mode", mode)
                log.info("已將點擊方式 %s 存入 config.json", mode)
        elif args.gift:
            targets = get_targets(args, cfg)
            if not targets:
                log.error("沒有輸入要領取的卡片")
                return
            bot.run_gift(targets)
        else:
            bot.run_battle()
    except KeyboardInterrupt:
        log.info("手動中止：共發動技能 %d 次", bot.skills_used)


if __name__ == "__main__":
    main()
