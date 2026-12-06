"""黑貓維茲 禮物盒領取介面

列出 card\\ 資料夾內所有卡片，勾選要領取的卡與數量，按「開始」即自動翻找禮物盒並領取。
使用前請先在遊戲中打開禮物盒（禮物一覽）。
"""
import base64
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from main import adb_candidates, load_config, resolve_adb  # noqa: E402
from wiz.adb import AdbDevice, DeviceNotFound, scan_devices  # noqa: E402
from wiz.bot import WizBot  # noqa: E402

CARD_DIR = os.path.join(ROOT, "card")
CONFIG = os.path.join(ROOT, "config.json")
ICON = 72
COLS = 5            # 初始每行張數，之後依視窗寬度自動調整
CELL_W, CELL_H = 132, 180   # 每張卡片格固定大小（100% 縮放時的像素，會依螢幕 DPI 放大）
ELEMENTS = ("火", "水", "雷")
ELEM_COLOR = {"火": "#d03020", "水": "#2060d0", "雷": "#b08800"}
PREVIEW_W = 220      # 預覽窗寬度（像素）
log = logging.getLogger("wiz")


_RANK_TPL = None


def analyze_card(img):
    """回傳 (階級, 屬性)。階級比對右下角字樣（assets\\rank），屬性看左上角屬性球顏色"""
    global _RANK_TPL
    if _RANK_TPL is None:
        _RANK_TPL = {}
        rdir = os.path.join(ROOT, "assets", "rank")
        for f in os.listdir(rdir):
            if f.endswith(".png"):
                t = cv2.imdecode(np.fromfile(os.path.join(rdir, f), np.uint8), cv2.IMREAD_COLOR)
                _RANK_TPL[os.path.splitext(f)[0]] = cv2.resize(t, None, fx=1.5, fy=1.5)
    im = cv2.resize(img, (177, 177), interpolation=cv2.INTER_CUBIC)
    corner = im[100:177, 100:177]
    rank, best = "?", 0.4
    for r, t in _RANK_TPL.items():
        sc = cv2.minMaxLoc(cv2.matchTemplate(corner, t, cv2.TM_CCOEFF_NORMED))[1]
        if sc > best:
            rank, best = r, sc
    hsv = cv2.cvtColor(im[4:40, 4:40], cv2.COLOR_BGR2HSV)
    hue = hsv[..., 0][(hsv[..., 1] > 120) & (hsv[..., 2] > 120)]
    cnt = {"火": int(((hue < 10) | (hue > 165)).sum()),
           "水": int(((hue >= 90) & (hue <= 130)).sum()),
           "雷": int(((hue >= 18) & (hue <= 35)).sum())}
    elem = max(cnt, key=cnt.get) if max(cnt.values()) > 50 else "?"
    return rank, elem


RANK_ORDER = {"L": 0, "SS": 1, "S": 2, "A": 3, "B": 4}


class QueueHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put(self.format(record))


def to_photo(img, size=ICON):
    img = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    return tk.PhotoImage(data=base64.b64encode(buf.tobytes()))


class GiftApp:
    def __init__(self, root):
        self.root = root
        root.title("黑貓維茲 禮物盒領取")
        root.geometry("1000x800")
        root.minsize(860, 600)

        try:
            self.ui_scale = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self.ui_scale = 1.0
        self.cell_w = int(CELL_W * self.ui_scale)
        self.cell_h = int(CELL_H * self.ui_scale)
        self.cfg = load_config()
        self.cards = []          # [{name, path, photo, var, count, frame}]
        self.worker = None
        self.bot = None
        self.q = queue.Queue()
        self.preview_dev = None
        self.preview_photo = None
        self.last_frame = 0.0
        self.capturing = False

        h = QueueHandler(self.q)
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        fh = logging.FileHandler(os.path.join(ROOT, "wiz.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        log.addHandler(fh)

        self.build()
        self.load_cards()
        root.after(100, self.poll_log)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------------------ 介面
    def build(self):
        pad = {"padx": 6, "pady": 4}

        # 裝置
        top = ttk.LabelFrame(self.root, text="裝置")
        top.pack(fill="x", **pad)
        ttk.Button(top, text="🔍 搜尋模擬器", command=self.scan).pack(side="left", padx=4)
        ttk.Label(top, text="裝置：").pack(side="left", padx=(6, 2))
        self.serial = tk.StringVar(value=self.cfg.get("serial", "127.0.0.1:16384"))
        self.device_box = ttk.Combobox(top, textvariable=self.serial, width=34)
        self.device_box.pack(side="left")
        self.device_box.bind("<<ComboboxSelected>>", self.on_select_device)
        ttk.Button(top, text="連線", command=self.test_connect).pack(side="left", padx=(6, 2))
        ttk.Button(top, text="✏ 手動輸入 ADB", command=self.manual_connect).pack(side="left", padx=2)
        self.status = ttk.Label(top, text="未連線", foreground="gray")
        self.status.pack(side="left", padx=4)

        # 卡片清單
        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, **pad)

        # 右側：畫面預覽
        pv = ttk.LabelFrame(body, text="畫面預覽")
        pv.pack(side="right", fill="y", padx=(6, 0))
        self.preview = tk.Label(pv, text="尚未擷取", width=PREVIEW_W // 8, height=20,
                                bg="#202020", fg="#aaaaaa")
        self.preview.pack(padx=4, pady=4)
        ttk.Button(pv, text="擷取一次", command=self.capture_once).pack(fill="x", padx=4)
        self.auto_preview = tk.BooleanVar(value=False)
        ttk.Checkbutton(pv, text="自動更新（每秒）", variable=self.auto_preview,
                        command=self.toggle_auto).pack(anchor="w", padx=4, pady=2)
        self.preview_info = ttk.Label(pv, text="", foreground="gray")
        self.preview_info.pack(anchor="w", padx=4)

        mid = ttk.LabelFrame(body, text="要領取的卡片（數量 0 = 全部）")
        mid.pack(side="left", fill="both", expand=True)

        bar = ttk.Frame(mid)
        bar.pack(fill="x", pady=2)
        ttk.Label(bar, text="搜尋：").pack(side="left", padx=4)
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.layout_cards())
        ttk.Entry(bar, textvariable=self.search, width=14).pack(side="left")
        ttk.Label(bar, text="  屬性：").pack(side="left")
        self.elem_filter = tk.StringVar(value="全部")
        for e in ("全部",) + ELEMENTS:
            ttk.Radiobutton(bar, text=e, value=e, variable=self.elem_filter,
                            command=self.layout_cards).pack(side="left")
        ttk.Label(bar, text="  顯示：").pack(side="left")
        self.sel_filter = tk.StringVar(value="全部")
        for e in ("全部", "已選取", "未選取"):
            ttk.Radiobutton(bar, text=e, value=e, variable=self.sel_filter,
                            command=self.layout_cards).pack(side="left")
        ttk.Label(bar, text="  ").pack(side="left")
        ttk.Button(bar, text="全選", command=lambda: self.select_all(True)).pack(side="left", padx=2)
        ttk.Button(bar, text="全不選", command=lambda: self.select_all(False)).pack(side="left", padx=2)
        ttk.Button(bar, text="重新載入", command=self.load_cards).pack(side="left", padx=2)
        ttk.Button(bar, text="開啟資料夾", command=lambda: os.startfile(CARD_DIR)
                   if hasattr(os, "startfile") else None).pack(side="left", padx=2)
        self.count_label = ttk.Label(bar, text="")
        self.count_label.pack(side="right", padx=6)

        wrap = ttk.Frame(mid)
        wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(wrap, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.grid = ttk.Frame(self.canvas)
        self.grid.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.grid, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.cols = COLS
        self.canvas.bind("<Configure>", self.on_canvas_resize)
        sb.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self.on_wheel)

        # 開始 / 停止
        ctl = ttk.Frame(self.root)
        ctl.pack(fill="x", **pad)
        style = ttk.Style()
        style.configure("Big.TButton", font=("Microsoft JhengHei", 13, "bold"), padding=8)
        self.btn_start = ttk.Button(ctl, text="▶ 開始領取", style="Big.TButton", command=self.start)
        self.btn_start.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_sell = ttk.Button(ctl, text="💰 販售全部", style="Big.TButton", command=self.start_sell)
        self.btn_sell.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_stop = ttk.Button(ctl, text="■ 停止", style="Big.TButton", command=self.stop, state="disabled")
        self.btn_stop.pack(side="left", expand=True, fill="x", padx=3)
        opt0 = ttk.Frame(self.root)
        opt0.pack(fill="x", padx=6)
        ttk.Label(opt0, text="領取起點：").pack(side="left")
        self.start_first = tk.BooleanVar(value=bool(self.cfg.get("gift_start_from_first", True)))
        ttk.Radiobutton(opt0, text="從第一頁開始領取", value=True, variable=self.start_first).pack(side="left")
        ttk.Radiobutton(opt0, text="從目前頁數開始領取", value=False, variable=self.start_first).pack(side="left", padx=8)
        opt = ttk.Frame(self.root)
        opt.pack(fill="x", padx=6)
        self.auto_sell = tk.BooleanVar(value=bool(self.cfg.get("auto_sell_after_gift", False)))
        ttk.Checkbutton(opt, text="領取完自動販售", variable=self.auto_sell).pack(side="left")
        self.sell_when_full = tk.BooleanVar(value=bool(self.cfg.get("auto_sell_when_full", False)))
        ttk.Checkbutton(opt, text="背包滿時自動販賣後繼續領取（未勾選：背包滿就停止）",
                        variable=self.sell_when_full).pack(side="left", padx=10)
        ttk.Label(self.root, text="※ 領取：先打開「禮物一覽」；販售：任何有 menu 鈕的畫面皆可",
                  foreground="#a05000").pack(anchor="e", padx=8)

        # 記錄
        lf = ttk.LabelFrame(self.root, text="執行記錄")
        lf.pack(fill="both", **pad)
        self.logbox = tk.Text(lf, height=9, state="disabled", wrap="char", font=("Consolas", 9))
        lsb = ttk.Scrollbar(lf, orient="vertical", command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=lsb.set)
        self.logbox.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

    def on_wheel(self, e):
        w = self.root.winfo_containing(e.x_root, e.y_root)
        if w is not None and str(w).startswith(str(self.logbox)):
            return
        self.canvas.yview_scroll(int(-e.delta / 120), "units")

    # ------------------------------------------------------------ 卡片
    def load_cards(self):
        # 介面儲存的勾選（名稱 → 數量）；從未儲存過 → 預設勾選 S 階
        saved = self.cfg.get("gift_gui_selection")
        old = {c["name"]: (c["var"].get(), c["count"].get()) for c in self.cards}
        for c in self.cards:
            c["frame"].destroy()
        self.cards = []
        os.makedirs(CARD_DIR, exist_ok=True)
        items = []
        for f in os.listdir(CARD_DIR):
            if os.path.splitext(f)[1].lower() not in (".webp", ".png", ".jpg", ".jpeg"):
                continue
            img = cv2.imdecode(np.fromfile(os.path.join(CARD_DIR, f), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            rank, elem = analyze_card(img)
            items.append((os.path.splitext(f)[0], img, rank, elem))
        # 排序：階級高的在前（S 在最上面）→ 屬性（火水雷）→ 名稱
        items.sort(key=lambda x: (RANK_ORDER.get(x[2], 9),
                                  ELEMENTS.index(x[3]) if x[3] in ELEMENTS else 9, x[0]))
        for name, img, rank, elem in items:
            photo = to_photo(img)
            if name in old:
                checked, cnt = old[name]
            elif saved is not None:
                checked, cnt = name in saved, saved.get(name, 0)
            else:
                checked, cnt = rank == "S", 0
            var = tk.BooleanVar(value=checked)
            count = tk.IntVar(value=cnt)
            frame = ttk.Frame(self.grid, width=self.cell_w, height=self.cell_h, relief="groove")
            frame.pack_propagate(False)       # 固定格子大小，不隨內容伸縮
            lbl = tk.Label(frame, image=photo, cursor="hand2")
            lbl.pack(pady=(4, 0))
            lbl.bind("<Button-1>", lambda e, v=var: (v.set(not v.get()), self.on_toggle()))
            head = ttk.Frame(frame)
            head.pack()
            ttk.Checkbutton(head, variable=var, command=self.on_toggle).pack(side="left")
            name_lbl = tk.Label(frame, text=name, wraplength=int((CELL_W - 12) * self.ui_scale),
                                justify="center", height=2, font=("Microsoft JhengHei", 9), cursor="hand2")
            name_lbl.pack(fill="x", padx=2)
            name_lbl.bind("<Button-1>", lambda e, v=var: (v.set(not v.get()), self.on_toggle()))
            row = ttk.Frame(frame)
            row.pack(side="bottom", pady=(0, 4))
            ttk.Label(row, text="數量").pack(side="left")
            ttk.Spinbox(row, from_=0, to=999, width=4, textvariable=count).pack(side="left")
            self.cards.append({"name": name, "rank": rank, "elem": elem, "photo": photo,
                               "var": var, "count": count, "frame": frame})
        self.layout_cards()
        n_s = sum(c["rank"] == "S" for c in self.cards)
        log.info("載入 %d 張卡片（S 階 %d 張）", len(self.cards), n_s)
        if not self.cards:
            log.info("card 資料夾沒有卡片圖示，請放入圖示（檔名 = 卡片名稱）後按「重新載入」")

    def visible(self, c):
        kw = self.search.get().strip()
        ef = self.elem_filter.get()
        sf = self.sel_filter.get()
        return (not kw or kw in c["name"]) and (ef == "全部" or c["elem"] == ef) and \
            (sf == "全部" or c["var"].get() == (sf == "已選取"))

    def cell_width(self):
        """卡片格固定寬度 + 左右間距"""
        return self.cell_w + 6

    def on_canvas_resize(self, event):
        cols = max(1, event.width // self.cell_width())
        if cols != self.cols:
            self.cols = cols
            self.layout_cards(reset_scroll=False)

    def layout_cards(self, reset_scroll=True):
        cols = self.cols
        i = 0
        for c in self.cards:
            if not self.visible(c):
                c["frame"].grid_forget()
                continue
            c["frame"].grid(row=i // cols, column=i % cols, padx=3, pady=3)
            i += 1
        if reset_scroll:
            self.canvas.yview_moveto(0)
        self.update_count()

    def select_all(self, value):
        targets = [c for c in self.cards if self.visible(c)]
        for c in targets:
            c["var"].set(value)
        self.on_toggle()

    def on_toggle(self):
        """勾選變更：篩選「已選取／未選取」時立即更新列表（保留捲動位置）"""
        if self.sel_filter.get() != "全部":
            self.layout_cards(reset_scroll=False)
        else:
            self.update_count()

    def update_count(self):
        sel = [c for c in self.cards if c["var"].get()]
        n_s = sum(c["rank"] == "S" for c in sel)
        n_a = sum(c["rank"] == "A" for c in sel)
        self.count_label.config(text=f"已選 {len(sel)} / {len(self.cards)} 張（S:{n_s}張 A:{n_a}張）")

    def targets(self):
        out = []
        for c in self.cards:
            if c["var"].get():
                try:
                    cnt = max(0, int(c["count"].get()))
                except (tk.TclError, ValueError):
                    cnt = 0
                out.append({"rank": None if c["rank"] == "?" else c["rank"], "name": c["name"], "count": cnt})
        return out

    # ------------------------------------------------------------ 設定
    def save_config(self, targets):
        with open(CONFIG, encoding="utf-8") as f:
            raw = json.load(f)
        raw["serial"] = self.current_serial()
        raw["gift_targets"] = targets
        raw["gift_gui_selection"] = {t["name"]: t["count"] for t in targets}
        raw["auto_sell_after_gift"] = bool(self.auto_sell.get())
        raw["auto_sell_when_full"] = bool(self.sell_when_full.get())
        raw["gift_start_from_first"] = bool(self.start_first.get())
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=4)
        self.cfg = load_config()

    def save_serial(self, serial):
        with open(CONFIG, encoding="utf-8") as f:
            raw = json.load(f)
        if raw.get("serial") != serial:
            raw["serial"] = serial
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=4)
            log.info("已將裝置 %s 存入設定", serial)
        self.cfg = load_config()

    def make_device(self):
        cfg = self.cfg
        cands = adb_candidates(cfg["adb_path"])
        dev = AdbDevice(cands[0] if cands else resolve_adb(cfg["adb_path"]), self.current_serial(),
                        cfg.get("package"), cfg.get("tap_mode", "swipe"), cfg.get("tap_ms", 120),
                        alt_adbs=cands[1:], allow_fallback=bool(cfg.get("adb_fallback", False)))
        w, h = dev.connect()
        log.info("已連線 %s（%dx%d，adb：%s）", dev.serial, w, h, os.path.basename(os.path.dirname(dev.adb)))
        return dev, w, h

    # ------------------------------------------------------------ 預覽
    def push_frame(self, img, force=False):
        """（背景執行緒）縮小畫面並送到介面；最多每 0.5 秒一次"""
        now = time.time()
        if not force and now - self.last_frame < 0.5:
            return
        self.last_frame = now
        h, w = img.shape[:2]
        small = cv2.resize(img, (PREVIEW_W, int(h * PREVIEW_W / w)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", small)
        if ok:
            self.q.put(("frame", base64.b64encode(buf.tobytes()), f"{w}x{h}  {time.strftime('%H:%M:%S')}"))

    def get_preview_dev(self):
        serial = self.current_serial()
        if self.preview_dev is None or self.preview_dev.serial != serial:
            dev, w, h = self.make_device()
            self.q.put(("status", f"已連線 {w}x{h}", "green"))
            self.preview_dev = dev
            self.save_serial(serial)
        return self.preview_dev

    def capture_once(self):
        if self.capturing:
            return
        self.capturing = True

        def job():
            try:
                img = self.get_preview_dev().screenshot()
                self.push_frame(img, force=True)
            except BaseException as e:
                self.preview_dev = None
                self.q.put(("status", "連線失敗", "red"))
                log.error("擷取失敗：%s", e)
                if self.auto_preview.get():
                    self.q.put(("auto_off",))
                if isinstance(e, DeviceNotFound):
                    log.info("目前可用的裝置：%s；請按「搜尋模擬器」選擇", "、".join(e.devices) or "無")
            finally:
                self.capturing = False
        threading.Thread(target=job, daemon=True).start()

    def toggle_auto(self):
        if self.auto_preview.get():
            self.auto_tick()

    def auto_tick(self):
        if not self.auto_preview.get():
            return
        # 腳本執行中時，預覽直接沿用腳本的截圖，不額外截圖
        if self.bot is None:
            self.capture_once()
        self.root.after(1000, self.auto_tick)

    def test_connect(self):
        self.preview_dev = None
        self.capture_once()

    def manual_connect(self):
        """手動輸入 ADB 位址（例如 127.0.0.1:5556，或只輸入埠號 5556）並連線"""
        addr = simpledialog.askstring(
            "手動輸入 ADB",
            "請輸入模擬器的 ADB 位址：\n"
            "例如 127.0.0.1:5556（藍疊：設定 → 進階 → Android 調試橋）\n"
            "只輸入埠號（如 5556）會自動補上 127.0.0.1",
            initialvalue=self.current_serial(), parent=self.root)
        if not addr:
            return
        addr = addr.strip().replace("：", ":").replace(" ", "")
        if addr.isdigit():
            addr = f"127.0.0.1:{addr}"
        vals = list(self.device_box["values"] or ())
        if addr not in vals:
            self.device_box["values"] = [addr] + vals
        self.serial.set(addr)
        log.info("手動連線到 %s", addr)
        self.test_connect()

    def current_serial(self):
        """下拉選單的文字是「序號  (說明)」，只取序號"""
        return self.serial.get().strip().split()[0] if self.serial.get().strip() else ""

    def scan(self):
        self.q.put(("status", "搜尋中…", "gray"))

        def job():
            try:
                found = scan_devices(resolve_adb(self.cfg["adb_path"]))
            except BaseException as e:
                log.error("搜尋失敗：%s", e)
                found = []
            self.q.put(("devices", found))
        threading.Thread(target=job, daemon=True).start()

    def on_devices(self, found):
        items = [f"{s}  ({d})" if d else s for s, d in found]
        self.device_box["values"] = items
        if not found:
            self.q.put(("status", "找不到模擬器", "red"))
            log.info("找不到模擬器：請確認模擬器已開啟、且設定中允許 ADB 連線")
            return
        log.info("找到 %d 台：%s", len(found), "、".join(items))
        cur = self.current_serial()
        pick = next((i for i, (s, _) in enumerate(found) if s == cur), 0)
        self.device_box.current(pick)
        if len(found) == 1 or found[pick][0] == cur:
            self.on_select_device()
        else:
            self.q.put(("status", "請從下拉選單選擇裝置", "#a05000"))

    def on_select_device(self, event=None):
        log.info("連線到 %s", self.current_serial())
        self.test_connect()

    # ------------------------------------------------------------ 執行
    def start(self):
        targets = self.targets()
        if not targets:
            messagebox.showinfo("提示", "請先勾選要領取的卡片")
            return
        self.save_config(targets)
        self.set_running(True)

        def job():
            try:
                dev, w, h = self.make_device()
                dev.on_frame = self.push_frame
                self.q.put(("status", f"已連線 {w}x{h}", "green"))
                log.info("開始領取 %d 種卡片", len(targets))
                self.bot = WizBot(dev, self.cfg, ROOT)
                self.bot.run_gift([dict(t) for t in targets])
                if self.auto_sell.get() and not self.bot.stop_requested:
                    self.bot.run_sell()
            except BaseException as e:
                log.error("發生錯誤：%s", e)
            finally:
                self.bot = None
                self.q.put(("done",))

        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def set_running(self, running):
        st = "disabled" if running else "normal"
        for b in (self.btn_start, self.btn_sell):
            b.config(state=st)
        self.btn_stop.config(state="normal" if running else "disabled")

    def start_sell(self):
        if not messagebox.askyesno("確認販售", "將把喵蓮社「販售卡片」清單裡的卡全部賣光（無法復原）。\n\n確定要開始嗎？"):
            return
        self.set_running(True)

        def job():
            try:
                dev, w, h = self.make_device()
                dev.on_frame = self.push_frame
                self.q.put(("status", f"已連線 {w}x{h}", "green"))
                self.bot = WizBot(dev, self.cfg, ROOT)
                self.bot.run_sell()
            except BaseException as e:
                log.error("發生錯誤：%s", e)
            finally:
                self.bot = None
                self.q.put(("done",))

        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def stop(self):
        if self.bot:
            self.bot.stop_requested = True
            log.info("停止中…（完成目前動作後停止）")
        self.btn_stop.config(state="disabled")

    def poll_log(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    if item[0] == "status":
                        self.status.config(text=item[1], foreground=item[2])
                    elif item[0] == "auto_off":
                        if self.auto_preview.get():
                            self.auto_preview.set(False)
                            log.info("連線失敗，已暫停「自動更新」預覽")
                    elif item[0] == "devices":
                        self.on_devices(item[1])
                    elif item[0] == "frame":
                        self.preview_photo = tk.PhotoImage(data=item[1])
                        self.preview.config(image=self.preview_photo, text="", width=0, height=0)
                        self.preview_info.config(text=item[2])
                    elif item[0] == "done":
                        self.set_running(False)
                    continue
                self.logbox.config(state="normal")
                self.logbox.insert("end", item + "\n")
                self.logbox.see("end")
                self.logbox.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self.poll_log)

    def on_close(self):
        self.auto_preview.set(False)
        if self.bot:
            self.bot.stop_requested = True
        # 關閉時刪除「疑似但未達門檻」的比對截圖（stuck_imgs\near），避免越積越多
        import shutil
        shutil.rmtree(os.path.join(ROOT, "stuck_imgs", "near"), ignore_errors=True)
        self.root.destroy()


def main():
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)  # 高 DPI 螢幕不模糊
    except Exception:
        pass
    root = tk.Tk()
    GiftApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
