"""黑貓維茲 自動化：戰鬥中自動開技能 + 禮物盒領取指定項目

兩個功能都是「先手動進到畫面，再啟動腳本」：
  - 戰鬥：進關後啟動，腳本負責在卡片發光時發動技能，戰鬥結束（一段時間看不到戰鬥畫面）就停止
  - 禮物盒：打開禮物盒後啟動，輸入卡片階級與名稱，腳本用 OCR 翻找並領取
"""
import logging
import os
import random
import re
import time

import cv2
import numpy as np

from .vision import Vision

log = logging.getLogger("wiz")


class WizBot:
    def __init__(self, device, cfg, root):
        self.d = device
        self.cfg = cfg
        self.root = root
        self.v = Vision(os.path.join(root, "assets"), cfg["base_width"], cfg["match_threshold"])
        self.stuck_dir = os.path.join(root, "stuck_imgs")
        self.skills_used = 0
        self.skip_until = {}
        self.current_card = None
        self.stop_requested = False   # 介面按「停止」時設為 True

    # ------------------------------------------------------------
    def sleep(self, base):
        time.sleep(base + random.uniform(0, self.cfg["random_delay"]))

    def tap_at(self, pos):
        self.d.tap(pos[0], pos[1])

    def save_stuck(self, screen, tag):
        os.makedirs(self.stuck_dir, exist_ok=True)
        name = time.strftime("%Y%m%d_%H%M%S") + f"_{tag}.png"
        cv2.imencode(".png", screen)[1].tofile(os.path.join(self.stuck_dir, name))
        log.warning("已儲存畫面：stuck_imgs/%s", name)

    # ============================================================
    # 戰鬥：自動開技能
    # ============================================================
    def run_battle(self):
        cfg = self.cfg
        log.info("開始自動開技能（施放順序 %s）", cfg["skill_order"])
        last_battle = time.time()
        skill_dialog_since = None
        while not self.stop_requested:
            screen = self.d.screenshot()
            if self.v.find(screen, "error_retry"):
                log.warning("通信錯誤，點擊重試")
                self.tap_at(self.v.find(screen, "error_retry"))
            elif self.v.find(screen, "skill_tab_ss"):
                last_battle = time.time()
                skill_dialog_since = skill_dialog_since or time.time()
                if time.time() - skill_dialog_since > 15:
                    self.save_stuck(screen, "skill_dialog")
                    self.d.back()
                    skill_dialog_since = None
                else:
                    self.on_skill_dialog(screen)
                    skill_dialog_since = None
            elif self.v.find(screen, "battle"):
                last_battle = time.time()
                self.on_battle(screen)
            elif time.time() - last_battle > cfg["battle_end_seconds"]:
                log.info("已 %d 秒沒看到戰鬥畫面，判定戰鬥結束", cfg["battle_end_seconds"])
                break
            self.sleep(cfg["loop_interval"])
        log.info("結束：共發動技能 %d 次", self.skills_used)

    def card_glow(self, screen, box):
        """卡片發光（技能可施放）判斷：取卡片左側邊框，計算亮黃色像素比例"""
        h, w = screen.shape[:2]
        x1, y1, x2, y2 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
        strip = screen[y1 + (y2 - y1) // 10:y2 - (y2 - y1) // 5, x1:x1 + max(4, (x2 - x1) // 10)]
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
        lo, hi = self.cfg["glow_hsv"]
        m = cv2.inRange(hsv, tuple(lo), tuple(hi))
        return cv2.countNonZero(m) / m.size

    def on_battle(self, screen):
        cfg = self.cfg
        slots = cfg["card_boxes"]
        now = time.time()
        for idx in cfg["skill_order"]:
            if not 1 <= idx <= len(slots) or self.skip_until.get(idx, 0) > now:
                continue
            box = slots[idx - 1]
            r = self.card_glow(screen, box)
            if r < cfg["glow_threshold"]:
                continue
            log.info("第 %d 張卡發光(%.2f)，開啟技能視窗", idx, r)
            self.current_card = idx
            self.d.tap_ratio((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            self.sleep(1.0)
            return

    def on_skill_dialog(self, screen):
        """有紅色「發動技能」就按，沒有就關閉並暫時略過這張卡"""
        btn = self.v.find(screen, "skill_confirm")
        idx = self.current_card
        if btn:
            log.info("發動第 %s 張卡的技能", idx)
            self.tap_at(btn)
            self.skills_used += 1
            self.sleep(self.cfg["after_skill_delay"])
        else:
            log.info("第 %s 張卡目前無法發動，%d 秒內略過", idx, self.cfg["skill_retry_seconds"])
            if idx:
                self.skip_until[idx] = time.time() + self.cfg["skill_retry_seconds"]
            close = self.v.find(screen, "close")
            self.tap_at(close) if close else self.d.back()
            self.sleep(0.8)
        self.current_card = None

    # ============================================================
    # 禮物盒：篩選「精靈」→ 依「階級 + 名稱」逐頁翻找並領取
    # ============================================================
    # 以下座標為 1080x1920 的像素，會依實際解析度換算
    FILTER_BTN = (762, 447)            # 上方篩選鈕（全部／精靈…）
    DIALOG_BTNS = {                    # 篩選視窗的類別按鈕
        "契約素材": (227, 597), "強化素材": (540, 597), "進化素材": (852, 597),
        "解放潛在能力": (227, 752), "瑪那": (540, 752), "金幣": (852, 752),
        "水晶": (227, 908), "友情點數": (540, 908), "精靈": (852, 908),
        "潛在結晶": (227, 1063), "其他": (540, 1063),
    }
    NAME_BOX = (250, -112, 730, -45)   # 名稱列：相對「領取」鈕中心 y
    RANK_BOX = (150, -40, 245, 80)     # 階級字樣：卡片圖示右下角
    ICON_SIZE = 177                    # 卡片圖示邊長
    ICON_AREA = (40, -140, 255, 75)
    ICON_CROP = (0.18, 0.12, 0.80, 0.72)  # 圖示中只拿來比對的人物區（比例）    # 搜尋圖示的範圍（相對「領取」鈕中心 y）

    def load_card_icons(self):
        """card\\ 資料夾內的卡片圖示，檔名 = 卡片名稱"""
        icons = {}
        self._icon_files = {}
        folder = os.path.join(self.root, "card")
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                stem, ext = os.path.splitext(f)
                if ext.lower() in (".webp", ".png", ".jpg", ".jpeg"):
                    img = cv2.imdecode(np.fromfile(os.path.join(folder, f), np.uint8), cv2.IMREAD_COLOR)
                    if img is not None and (stem not in icons or img.shape[0] > icons[stem].shape[0]):
                        icons[stem] = img
                        self._icon_files[stem] = os.path.join(folder, f)
        return icons

    def icon_score(self, screen, btn_y, icon):
        s = self.d.width / 1080
        x1, oy1, x2, oy2 = self.ICON_AREA
        area = screen[max(0, int(btn_y + oy1 * s)):int(btn_y + oy2 * s), int(x1 * s):int(x2 * s)]
        best = 0.0
        for k in (0.95, 1.0, 1.05):
            size = int(self.ICON_SIZE * s * k)
            if size >= min(area.shape[:2]):
                continue
            t = cv2.resize(icon, (size, size), interpolation=cv2.INTER_CUBIC)
            # 只比對中間的人物臉部：外框顏色、屬性球、A/S 字樣、+10 這些每張同屬性卡都一樣，
            # 整張比對時會讓不同卡分數偏高（例如藍框 A 卡都被認成索拉娜）
            x1c, y1c, x2c, y2c = (int(v * size) for v in self.ICON_CROP)
            t = t[y1c:y2c, x1c:x2c]
            best = max(best, cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))[1])
        return best

    LOWRES_PX = 120        # 圖示邊長小於這個就算畫質太低
    UPGRADE_SCORE = 0.85   # 比對分數高於這個，才拿遊戲畫面裁切替換（確定是同一張卡）

    def upgrade_icon(self, screen, btn_y, target, score):
        """card 資料夾裡的圖示太模糊時，用遊戲畫面裁下這張卡的圖示取代（原檔移到 card\\_lowres）"""
        icon = target.get("icon")
        if icon is None or icon.shape[0] >= self.LOWRES_PX or score < self.UPGRADE_SCORE:
            return
        try:
            s = self.d.width / 1080
            x1, oy1, x2, oy2 = self.ICON_AREA
            ay = max(0, int(btn_y + oy1 * s))
            area = screen[ay:int(btn_y + oy2 * s), int(x1 * s):int(x2 * s)]
            best = None
            for k in (0.95, 1.0, 1.05):
                size = int(self.ICON_SIZE * s * k)
                if size >= min(area.shape[:2]):
                    continue
                t = cv2.resize(icon, (size, size), interpolation=cv2.INTER_CUBIC)
                cx1, cy1, cx2, cy2 = (int(v * size) for v in self.ICON_CROP)
                _, sc, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, t[cy1:cy2, cx1:cx2], cv2.TM_CCOEFF_NORMED))
                if best is None or sc > best[0]:
                    best = (sc, loc[0] - cx1, loc[1] - cy1, size)
            if best is None:
                return
            _, lx, ly, size = best
            gx, gy = int(x1 * s) + lx, ay + ly
            if gx < 0 or gy < 0 or gy + size > screen.shape[0] or gx + size > screen.shape[1]:
                return
            crop = screen[gy:gy + size, gx:gx + size].copy()
            folder = os.path.join(self.root, "card")
            old = self._icon_files.get(target["name"])
            if old and os.path.exists(old):
                bak = os.path.join(folder, "_lowres")
                os.makedirs(bak, exist_ok=True)
                os.replace(old, os.path.join(bak, os.path.basename(old)))
            new = os.path.join(folder, target["name"] + ".png")
            cv2.imencode(".png", crop)[1].tofile(new)
            self._icon_files[target["name"]] = new
            target["icon"] = crop
            log.info("已用遊戲畫面更新「%s」的圖示（原本 %dpx 太模糊）", target["name"], icon.shape[0])
        except Exception as e:
            log.warning("更新圖示失敗：%s", e)

    def px(self, x, y):
        return x * self.d.width / 1080, y * self.d.height / 1920

    def save_near(self, screen, btn_y, target, score):
        """把「疑似但未達門檻」的那一列圖示和目標圖示並排存到 stuck_imgs\\near，方便確認是否漏領"""
        if self._near_saved >= 40:
            return
        try:
            s = self.d.width / 1080
            x1, oy1, x2, oy2 = self.ICON_AREA
            area = screen[max(0, int(btn_y + oy1 * s)):int(btn_y + oy2 * s), int(x1 * s):int(x2 * s)]
            h = area.shape[0]
            icon = cv2.resize(target["icon"], (h, h), interpolation=cv2.INTER_AREA)
            pair = np.hstack([area, np.full((h, 8, 3), 255, np.uint8), icon])
            d = os.path.join(self.stuck_dir, "near")
            os.makedirs(d, exist_ok=True)
            name = "%s_%.2f_%s.png" % (time.strftime("%H%M%S"), score, target["name"])
            cv2.imencode(".png", pair)[1].tofile(os.path.join(d, name))
            self._near_saved += 1
        except Exception as e:
            log.debug("save_near 失敗：%s", e)

    def is_red(self, screen, center, half=(60, 25)):
        x, y = self.px(*center)
        hx, hy = half[0] * self.d.width / 1080, half[1] * self.d.height / 1920
        roi = screen[int(y - hy):int(y + hy), int(x - hx):int(x + hx)]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (0, 120, 120), (8, 255, 255)) | cv2.inRange(hsv, (170, 120, 120), (180, 255, 255))
        green = cv2.inRange(hsv, (40, 100, 80), (85, 255, 255))
        return cv2.countNonZero(red) > cv2.countNonZero(green)

    def set_filter_spirit(self):
        """上方按鈕已寫著「精靈」就直接跳過；否則：打開篩選視窗 →「全部OFF」→ 點「精靈」→ OK"""
        if self.v.find(self.d.screenshot(), "gift_filter_spirit"):
            log.info("篩選已是「精靈」")
            return True
        log.info("設定篩選：全部OFF → 精靈")
        self.d.tap(*self.px(*self.FILTER_BTN))
        if not self.wait_for("gift_dialog", 6):
            log.error("篩選視窗沒有出現")
            self.save_stuck(self.d.screenshot(), "filter_dialog")
            return False
        time.sleep(0.5)
        # 1) 全部關閉：顯示「全部OFF」就按；顯示「全部ON」表示部分開啟，先全開再全關
        for _ in range(4):
            screen = self.d.screenshot()
            off = self.v.find(screen, "gift_all_off")
            if off:
                self.tap_at(off)
                time.sleep(0.8)
                if self.v.find(self.d.screenshot(), "gift_all_on"):
                    break
                continue
            on = self.v.find(screen, "gift_all_on")
            if on:
                self.tap_at(on)
                time.sleep(0.8)
                continue
            time.sleep(0.5)
        else:
            log.error("無法將篩選全部關閉")
            self.save_stuck(self.d.screenshot(), "filter_all_off")
            return False
        # 2) 開啟「精靈」
        pos = self.DIALOG_BTNS["精靈"]
        for _ in range(2):
            self.d.tap(*self.px(*pos), jitter=3)
            time.sleep(0.8)
            if self.is_red(self.d.screenshot(), pos):
                break
        else:
            log.error("「精靈」沒有被選取")
            self.save_stuck(self.d.screenshot(), "filter_spirit")
            return False
        # 3) OK
        if not self.wait_tap_any(["gift_dialog_ok"], 3):
            log.error("找不到篩選視窗的 OK")
            return False
        time.sleep(1.5)
        return True

    LIST_AREA = (520, 1500)            # 禮物清單區域（y，1080x1920），排除上方計時與下方「連線中」
    TEXT_X = (250, 730)                # 清單文字區（x），不含會閃爍的卡片圖示與按鈕
    BTN_MAX_Y = 1500                   # 只接受此高度以上的「領取」鈕（下方被頁碼列遮住）

    def _diff(self, a, b, y1, y2, x1=0, x2=1080):
        h, w = a.shape[:2]
        y1, y2 = int(y1 * h / 1920), int(y2 * h / 1920)
        x1, x2 = int(x1 * w / 1080), int(x2 * w / 1080)
        ra, rb = a[y1:y2, x1:x2], b[y1:y2, x1:x2]
        return cv2.norm(ra, rb, cv2.NORM_L1) / ra.size

    def wait_list_update(self, before, btn_y, timeout=None):
        """領取後等待：該列內容改變 → 清單畫面連續兩次相同（連線中結束）。
        回傳 True（已更新）／False（沒變化）／"full"（持有卡片數量已達上限）"""
        timeout = timeout or self.cfg.get("claim_timeout", 10)
        h = before.shape[0]
        ry1, ry2 = (btn_y - h * 0.06) * 1920 / h, (btn_y + h * 0.04) * 1920 / h
        end = time.time() + timeout
        changed, last = False, None
        while time.time() < end:
            time.sleep(0.5)
            cur = self.d.screenshot()
            if self.v.find(cur, "gift_full"):
                return "full"
            if not changed:
                # 該列變了，或整個清單有位移（相同的卡補上來時該列看起來一樣，但下方各列會上移）
                if (self._diff(before, cur, ry1, ry2) > 3 or
                        self._diff(before, cur, *self.LIST_AREA, *self.TEXT_X) > 1.5):
                    changed, last = True, cur
                continue
            if self._diff(last, cur, *self.LIST_AREA, *self.TEXT_X) < 1.5:
                time.sleep(0.3)
                return True
            last = cur
        return changed

    def sell_and_return(self, page):
        """背包滿：去喵蓮社賣光 → 回禮物盒 → 篩選精靈 → 回到原本的頁數"""
        log.info("背包已滿，前往喵蓮社販賣（目前在第 %d 頁）", page)
        sold = self.run_sell()
        if sold == 0:
            log.error("沒有賣出任何卡，無法騰出空間，停止領取")
            return False
        if not self.goto_gift_box():
            return False
        if not self.set_filter_spirit():
            return False
        self.goto_gift_page(page)
        log.info("回到禮物盒第 %d 頁，繼續領取", page)
        return True

    def goto_gift_box(self):
        """從喵蓮社／商店／任何有 menu 的畫面回到禮物盒"""
        for _ in range(25):
            if self.stop_requested:
                return False
            s = self.d.screenshot()
            if self.v.find(s, "gift_full"):
                self.tap_at(self.v.find(s, "gift_full_no"))
            elif self.v.find(s, "sell_ok"):
                self.tap_at(self.v.find(s, "sell_ok"))
            elif self.v.find(s, "gift_receive") or self.v.find(s, "gift_filter_spirit") \
                    or self.v.find(s, "gift_filter_all"):
                return True
            elif self.v.find(s, "menu_gift"):
                log.info("打開禮物盒")
                self.tap_at(self.v.find(s, "menu_gift"))
            elif self.v.find(s, "sell_back"):
                self.tap_at(self.v.find(s, "sell_back"))
            elif self.v.find(s, "sell_menu"):
                self.tap_at(self.v.find(s, "sell_menu"))
            time.sleep(1.5)
        log.error("回不到禮物盒")
        self.save_stuck(self.d.screenshot(), "goto_gift")
        return False

    PAGE_COUNTER = (540, 1580)          # 下方頁數「1/448」，點擊可開啟分頁移動
    DRUM_X = (410, 545, 680)            # 分頁移動滾輪：百位、十位、個位
    DRUM_UP_Y, DRUM_MID_Y, DRUM_DOWN_Y = 790, 890, 1005

    def read_page_number(self):
        """用 OCR 讀下方頁數「123/483」中的目前頁數，讀不到回傳 None"""
        try:
            from . import ocr
            s = self.d.screenshot()
            x1, y1 = self._px(380, 1545)
            x2, y2 = self._px(700, 1615)
            txt = "".join(i["text"] for i in ocr.read(s[int(y1):int(y2), int(x1):int(x2)]))
            # 斜線可能被讀成「//」「／」「|」等，連續多個也接受
            m = re.search(r"(\d+)\s*[/／\\|]+\s*(\d+)", txt)
            if not m:
                log.warning("頁數 OCR 讀到「%s」，看不出頁數", txt)
                return None
            cur, total = m.group(1), int(m.group(2))
            # 斜線有時被讀成「1」（211/456 → 2111/456）：超過總頁數就去掉最後一位
            while cur and int(cur) > total:
                cur = cur[:-1]
            if not cur or int(cur) < 1:
                log.warning("頁數 OCR 讀到「%s」，頁數不合理", txt)
                return None
            return int(cur)
        except Exception as e:
            log.error("頁數 OCR 失敗：%s: %s", type(e).__name__, e)
            return None

    def _px(self, x, y):
        return x * self.d.width / 1080, y * self.d.height / 1920

    def read_drum(self):
        """用 OCR 讀滾輪中間那排數字，讀不到回傳 None"""
        try:
            from . import ocr
            s = self.d.screenshot()
            x1, y1 = self._px(360, 845)
            x2, y2 = self._px(730, 935)
            txt = "".join(i["text"] for i in sorted(ocr.read(s[int(y1):int(y2), int(x1):int(x2)]),
                                                    key=lambda i: i["x"]))
            digits = "".join(ch for ch in txt if ch.isdigit())
            return digits if len(digits) == 3 else None
        except Exception:
            return None

    def set_drum(self, cur, target):
        for i in range(3):
            delta = (int(target[i]) - int(cur[i])) % 10
            if delta == 0:
                continue
            y, n = (self.DRUM_UP_Y, delta) if delta <= 5 else (self.DRUM_DOWN_Y, 10 - delta)
            for _ in range(n):
                self.d.tap(*self._px(self.DRUM_X[i], y), jitter=3)
                time.sleep(self.cfg.get("drum_delay", 0.5))

    def goto_gift_page(self, page):
        """用「分頁移動」滾輪直接跳到指定頁，跳完用 OCR 確認頁數，不對就重設滾輪；都失敗才逐頁翻"""
        first = self.v.find(self.d.screenshot(), "gift_first_page")
        if first:
            self.tap_at(first)
            self.sleep(self.cfg["page_delay"])
        if page <= 1:
            return
        if page <= 999:
            target, now = f"{page:03d}", 1
            for attempt in range(3):
                self.d.tap(*self._px(*self.PAGE_COUNTER), jitter=3)
                if not self.wait_for("page_dialog", 4):
                    break
                time.sleep(0.5)
                cur = self.read_drum() or f"{now:03d}"
                for _ in range(3):
                    self.set_drum(cur, target)
                    time.sleep(0.6)
                    seen = self.read_drum()
                    if seen == target:
                        break
                    if seen is None:
                        time.sleep(0.4)
                        seen = self.read_drum()
                        if seen is None or seen == target:
                            break
                    log.warning("滾輪顯示 %s，目標 %s，修正中", seen, target)
                    cur = seen
                self.wait_tap_any(["page_ok"], 3)
                self.sleep(self.cfg["page_delay"])
                actual = self.read_page_number()
                if actual is None or actual == page:
                    log.info("跳到第 %d 頁%s", page, "" if actual else "（無法讀頁數確認）")
                    return
                log.warning("目標第 %d 頁，實際到了第 %d 頁，重新設定（%d/3）", page, actual, attempt + 1)
                now = actual
            else:
                log.warning("滾輪跳頁 3 次都不對，改用逐頁翻")
            # 備援：從目前頁數逐頁按 ▶
            cur_page = self.read_page_number() or 1
            if cur_page > page:
                first = self.v.find(self.d.screenshot(), "gift_first_page")
                if first:
                    self.tap_at(first)
                    self.sleep(self.cfg["page_delay"])
                cur_page = 1
            remaining = page - cur_page
        else:
            remaining = page - 1
        for _ in range(remaining):
            if self.stop_requested:
                return
            nxt = self.v.find(self.d.screenshot(), "gift_next_page")
            if not nxt:
                break
            self.tap_at(nxt)
            time.sleep(self.cfg.get("page_jump_delay", 0.8))

    def wait_for(self, name, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            if self.v.find(self.d.screenshot(), name):
                return True
            time.sleep(0.3)
        return False

    def gift_list_at_bottom(self, screen):
        """禮物清單最下面那段（y 1300~1500）是不是只剩底圖：
        空白時色彩標準差約 15，有卡片列時 40 以上"""
        h, w = screen.shape[:2]
        y1, y2 = (int(v * h / 1920) for v in self.GIFT_BOTTOM_Y)
        x1, x2 = int(60 * w / 1080), int(1020 * w / 1080)
        box = screen[y1:y2, x1:x2].reshape(-1, 3)
        return (float(box.std(0).max()) < self.cfg.get("gift_bottom_std", 28)
                and float(box.mean()) > 15)     # 排除整片黑色（卡片列內部）

    GIFT_BOTTOM_Y = (1300, 1500)

    def scroll_list(self, before):
        """把清單往上拖約 2 列，終點停住再放開（避免慣性滑過頭）；有移動回傳 True，到底回傳 False"""
        cfg = self.cfg
        dist = cfg.get("scroll_px", 400)
        x = 540 * self.d.width / 1080
        y_hi = (1050 + dist / 2) * self.d.height / 1920
        y_lo = (1050 - dist / 2) * self.d.height / 1920
        if hasattr(self.d, "drag"):
            self.d.drag(x, y_hi, y_lo, cfg.get("scroll_ms", 800), cfg.get("scroll_hold_ms", 400))
        else:
            self.d.swipe(x, y_hi, x, y_lo, cfg.get("scroll_ms", 800))
        time.sleep(cfg.get("scroll_delay", 0.8))
        after = self.d.screenshot()
        if self._diff(before, after, *self.LIST_AREA, *self.TEXT_X) <= 2:
            return False                                   # 捲不動 = 到底
        # 註：measure_shift 在清單各列長得很像時會量錯（實測拖 320 卻顯示 730），只供參考、不據此修正
        return True

    def measure_shift(self, before, after):
        """量測清單實際往上移動的距離（1080x1920 像素）；超出可量測範圍回傳 None"""
        h = before.shape[0]
        k = 1920 / h
        a, b = before, after                    # 用彩色比對，避免顏色不同但灰階相似的列誤判
        x1, x2 = int(40 / k), int(730 / k)      # 含卡片圖示與卡名，避免相同說明文字誤判
        t1, t2 = int(560 / k), int(700 / k)
        tpl = b[t1:t2, x1:x2]
        # 捲動後畫面頂端那段，在捲動前應位於 560 + 位移 的位置（只在 545~1500 範圍內找）
        top, bottom = int(545 / k), int(1500 / k)
        res = cv2.matchTemplate(a[top:bottom, x1:x2], tpl, cv2.TM_CCOEFF_NORMED)
        _, sc, _, loc = cv2.minMaxLoc(res)
        if sc < 0.9:
            return None
        shift = int((loc[1] + top - t1) * k)
        return shift if shift <= (1500 - 700) else None

    def rank_of(self, screen, btn_y):
        x1, y1 = self.px(self.RANK_BOX[0], 0)
        x2, _ = self.px(self.RANK_BOX[2], 0)
        _, oy1 = self.px(0, self.RANK_BOX[1])
        _, oy2 = self.px(0, self.RANK_BOX[3])
        h, w = screen.shape[:2]
        region = (x1 / w, (btn_y + oy1) / h, x2 / w, (btn_y + oy2) / h)
        best, score = None, self.cfg["rank_threshold"]
        for r in self.ranks:
            m = self.v.find(screen, "rank/" + r, threshold=0.01, region=region)
            if m and m[2] >= score:
                best, score = r, m[2]
        return best

    def name_of(self, screen, btn_y, ocr):
        x1, oy1 = self.px(self.NAME_BOX[0], self.NAME_BOX[1])
        x2, oy2 = self.px(self.NAME_BOX[2], self.NAME_BOX[3])
        crop = screen[max(0, int(btn_y + oy1)):int(btn_y + oy2), int(x1):int(x2)]
        # 四周補黑邊：文字貼著邊緣時 OCR 容易漏字（實測「伊芙」「偵探」會被吃掉）
        crop = cv2.copyMakeBorder(crop, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        return "".join(i["text"] for i in sorted(ocr.read(crop), key=lambda i: i["x"]))

    def run_gift(self, targets):
        """targets = [{"rank": "S", "name": "竹筍精", "count": 0}, ...]；count 0 = 全部"""
        from . import ocr
        from .vision import find_all_in
        cfg = self.cfg
        rank_dir = os.path.join(self.root, "assets", "rank")
        self.ranks = sorted(os.path.splitext(f)[0] for f in os.listdir(rank_dir) if f.endswith(".png"))
        icons = self.load_card_icons()
        mode = cfg.get("gift_match", "icon+text")
        by_text = mode == "text"
        self._text_confirm = mode == "icon+text"
        if self._text_confirm:
            try:
                ocr.engine()
                log.info("辨識方式：圖示比對；分數接近門檻時再用 OCR 讀名稱確認")
            except Exception as e:
                log.warning("OCR 無法使用，只用圖示比對（%s）", e)
                self._text_confirm = False
        if by_text:
            try:
                ocr.engine()
                log.info("辨識方式：文字（OCR 讀卡片名稱 + 階級）")
            except Exception as e:
                log.error("%s", e)
                log.warning("OCR 無法使用，這次改用圖示比對")
                by_text = False
        for t in targets:
            t["got"] = 0
            t["icon"] = None
            # card\ 裡有這張卡的圖示 → 用圖示比對（最準，圖示已含階級）
            hits = [] if by_text else [n for n in icons if ocr.name_match(t["name"], n, 1.0)]
            if len(hits) == 1:
                t["icon"] = icons[hits[0]]
                t["name"] = hits[0]
                log.info("尋找：%s（圖示比對）／數量 %s", t["name"], t.get("count") or "全部")
                continue
            if len(hits) > 1:
                log.warning("「%s」符合多張圖示：%s，改用 OCR", t["name"], "、".join(hits))
            if t.get("rank"):
                t["rank"] = t["rank"].upper()
                if t["rank"] not in self.ranks:
                    log.error("沒有階級 %s 的圖片（assets\\rank\\%s.png），目前有：%s",
                              t["rank"], t["rank"], ", ".join(self.ranks))
                    log.error("請在禮物盒畫面執行 python tools\\capture_template.py rank/%s 框選那個字樣，"
                              "或把這張卡的圖示放進 card\\ 資料夾", t["rank"])
                    return
            log.info("尋找：階級 %s／名稱 %s（OCR）／數量 %s", t.get("rank") or "不限", t["name"], t.get("count") or "全部")

        if not self.set_filter_spirit():
            return
        page = 1
        if cfg.get("gift_start_from_first", True):
            first = self.v.find(self.d.screenshot(), "gift_first_page")
            if first:
                log.info("從第 1 頁開始領取")
                self.tap_at(first)
                self.sleep(1.5)
        else:
            cur = self.read_page_number()
            if cur:
                page = cur
                log.info("從目前頁數（第 %d 頁）開始領取", page)
            else:
                log.warning("無法讀取目前頁數（原因見上一行），從目前畫面開始領取；"
                            "背包滿販賣後將從第 1 頁重新找")

        def done(t):
            return t.get("count") and t["got"] >= t["count"]

        scrolls = 0
        page_stuck = 0
        last_hit = None
        unsure = same_streak = 0
        self._near_saved = 0
        while not all(done(t) for t in targets):
            if self.stop_requested:
                log.info("已停止")
                break
            screen = self.d.screenshot()
            claimed = False
            # 「持有卡片已達上限」視窗有時在清單更新完之後才跳出來，所以每次截圖都要檢查
            if self.v.find(screen, "gift_full"):
                if last_hit is not None:
                    last_hit["got"] = max(0, last_hit["got"] - 1)   # 上一張其實沒領到
                    last_hit = None
                log.warning("持有卡片數量已達上限（領取後才跳出的視窗），按「否」")
                self.wait_tap_any(["gift_full_no"], 3)
                time.sleep(1.0)
                if not cfg.get("auto_sell_when_full"):
                    log.info("未啟用「背包滿時自動販賣」，停止領取")
                    break
                if not self.sell_and_return(page):
                    break
                scrolls = 0
                continue
            last_hit = None
            limit = self.BTN_MAX_Y * screen.shape[0] / 1920
            buttons = [b for b in find_all_in(self.v, screen, "gift_receive") if b[1] < limit]
            for bx, by, _ in buttons:
                hit = None
                # 1) 圖示比對（記錄最接近的目標，方便除錯）
                best_sc, best_t = 0.0, None
                for t in targets:
                    if done(t) or t["icon"] is None:
                        continue
                    sc = self.icon_score(screen, by, t["icon"])
                    if sc > best_sc:
                        best_sc, best_t = sc, t
                # 取分數最高的目標，避免先比到的別張卡剛好過門檻就被誤領
                if best_t is not None and best_sc >= cfg["icon_threshold"]:
                    hit, label = best_t, f"{best_t['name']} {best_sc:.2f}"
                # 圖示分數差一點：用 OCR 讀名稱確認（避免門檻邊緣漏領，長得像的別張卡名稱不同不會誤領）
                if (hit is None and getattr(self, "_text_confirm", False) and best_t is not None
                        and best_sc >= cfg.get("text_confirm_min", 0.55)):
                    name = self.name_of(screen, by, ocr)
                    for t in targets:
                        if not done(t) and t["icon"] is not None and \
                                ocr.name_match(t["name"], name, cfg["name_match_ratio"]):
                            hit, label = t, f"{t['name']} {best_sc:.2f}+OCR"
                            break
                    else:
                        log.info("圖示疑似「%s」(%.2f)，但名稱讀到「%s」，不領", best_t["name"], best_sc, name)
                if hit is None and best_t is not None and best_sc >= cfg.get("near_miss", 0.62):
                    log.info("疑似「%s」但分數 %.2f 未達門檻 %.2f（第 %d 頁 y=%d）",
                             best_t["name"], best_sc, cfg["icon_threshold"], page, by)
                    self.save_near(screen, by, best_t, best_sc)
                # 2) 階級圖 + OCR 名稱
                if hit is None:
                    ocr_targets = [t for t in targets if not done(t) and t["icon"] is None]
                    if ocr_targets:
                        rank = self.rank_of(screen, by)
                        # 階級讀不到（None）時只靠名稱判斷；讀到了就必須相符
                        pending = [t for t in ocr_targets if not t.get("rank") or rank is None or t["rank"] == rank]
                        if pending:
                            name = self.name_of(screen, by, ocr)
                            if cfg.get("debug_ocr"):
                                log.info("第 %d 頁：階級 %s／名稱「%s」", page, rank, name)
                            for t in pending:
                                if ocr.name_match(t["name"], name, cfg["name_match_ratio"]):
                                    hit, label = t, f"{rank or ''} {name}"
                                    break
                if hit:
                    log.info("領取 %s（p%d）", label, page)
                    if hit.get("icon") is not None and best_t is hit:
                        self.upgrade_icon(screen, by, hit, best_sc)
                    self.d.tap(bx, by)
                    res = self.wait_list_update(screen, by)
                    if res == "full":
                        log.warning("持有卡片數量已達上限，按「否」")
                        self.wait_tap_any(["gift_full_no"], 3)
                        time.sleep(1.0)
                        if not cfg.get("auto_sell_when_full"):
                            log.info("未啟用「背包滿時自動販賣」，停止領取")
                            self.stop_requested = True
                            break
                        if not self.sell_and_return(page):
                            self.stop_requested = True
                            break
                        scrolls = 0
                        claimed = True       # 回到原頁後重新掃描
                        break
                    if not res:
                        # 相同的卡連續排在一起時，領完第一張後第二張補到同一位置，畫面看起來沒變。
                        # 重新截圖、重新比對後再點：若真的是同一張卡，本來就要領。
                        same_streak += 1
                        limit = cfg.get("same_retry", 8)
                        if same_streak > limit:
                            log.error("連續 %d 次點擊後畫面都沒變化，可能是點擊無效或連線問題，停止", same_streak)
                            self.save_stuck(self.d.screenshot(), "claim_no_change")
                            self.stop_requested = True
                            break
                        log.info("畫面看起來沒變（可能是相同的卡補上來），重新確認後繼續（%d/%d）", same_streak, limit)
                        unsure += 1
                        hit["got"] += 1
                        last_hit = hit
                        claimed = True
                        break
                    same_streak = 0
                    hit["got"] += 1
                    last_hit = hit
                    claimed = True
                    break
            if self.stop_requested:
                break
            if claimed:
                continue  # 清單已更新完成，重新掃描同一頁
            # 這一畫面沒有目標 → 往下捲動；捲不動（到底）才換頁
            if self.gift_list_at_bottom(screen):
                log.info("清單下方已經是空白，這頁看完了")
            elif scrolls < cfg.get("max_scrolls_per_page", 15) and self.scroll_list(screen):
                scrolls += 1
                continue
            nxt = self.v.find(screen, "gift_next_page")
            if not nxt:
                log.info("已到最後一頁（共掃描 %d 頁）", page)
                break
            self.tap_at(nxt)
            page += 1
            scrolls = 0
            log.info("── 換到第 %d 頁 ──", page)
            self.sleep(cfg["page_delay"])
            # 確認真的換頁了：頁數框和清單都跟換頁前一模一樣，代表遊戲沒有反應
            after = self.d.screenshot()
            if self.v.find(after, "gift_full"):
                page -= 1          # 被視窗擋住，沒有真的換頁；下一輪會處理背包滿
                continue
            if (self._diff(screen, after, 1545, 1615, 380, 700) < 1.0 and
                    self._diff(screen, after, *self.LIST_AREA, *self.TEXT_X) < 1.0):
                page_stuck += 1
                log.warning("按了下一頁但畫面沒有變化（%d/3）", page_stuck)
                if page_stuck >= 3:
                    page -= page_stuck
                    log.error("連續 3 次換頁都沒有反應，遊戲可能卡住或斷線，停止領取（實際停在第 %d 頁）", page)
                    self.save_stuck(after, "page_stuck")
                    break
            else:
                page_stuck = 0
        for t in targets:
            log.info("%s %s：領取 %d 張", t.get("rank") or "", t["name"], t["got"])
        total = sum(t["got"] for t in targets)
        log.info("════ 結束於禮物盒第 %d 頁（本次共領取 %d 張）════", page, total)
        if unsure:
            log.info("其中 %d 張是相同卡片接連出現、畫面無法確認的領取，張數可能有誤差", unsure)
        log.info("下次要從這裡繼續：停在禮物盒第 %d 頁，選「從目前頁數開始領取」", page)
        self.last_page = page

    # ------------------------------------------------------------ 測試：領取第 N 項
    def run_gift_index(self, n):
        """篩選精靈 → 回第 1 頁 → 只領取第 n 項（由上往下數），前後各存一張截圖"""
        from .vision import find_all_in
        if not self.set_filter_spirit():
            return
        first = self.v.find(self.d.screenshot(), "gift_first_page")
        if first:
            log.info("回到第 1 頁")
            self.tap_at(first)
            self.sleep(1.5)
        screen = self.d.screenshot()
        btns = find_all_in(self.v, screen, "gift_receive")
        log.info("本頁找到 %d 個「領取」鈕", len(btns))
        if len(btns) < n:
            log.error("本頁沒有第 %d 項", n)
            self.save_stuck(screen, "test_no_item")
            return
        bx, by, _ = btns[n - 1]
        self.ranks = sorted(os.path.splitext(f)[0] for f in
                            os.listdir(os.path.join(self.root, "assets", "rank")) if f.endswith(".png"))
        icons = self.load_card_icons()
        match = max(((name, self.icon_score(screen, by, ic)) for name, ic in icons.items()),
                    key=lambda x: x[1], default=(None, 0))
        log.info("第 %d 項：階級 %s；最像的圖示：%s（%.2f）", n, self.rank_of(screen, by) or "?", *match)
        self.save_stuck(screen, "test_before")
        # 依序嘗試各種點擊方式，直到畫面有變化（第 n 項被領走、清單往上補）
        modes = [self.d.tap_mode] + [m for m in self.d.TAP_MODES if m != self.d.tap_mode]
        h, w = screen.shape[:2]
        row = (slice(int(by - h * 0.06), int(by + h * 0.04)), slice(0, w))
        for mode in modes:
            self.d.tap_mode = mode
            log.info("點擊第 %d 項的「領取」(%d, %d)，方式：%s", n, bx, by, mode)
            self.d.tap(bx, by, jitter=3)
            res = self.wait_list_update(screen, by)
            if res == "full":
                log.warning("持有卡片數量已達上限，按「否」")
                self.wait_tap_any(["gift_full_no"], 3)
                return None
            if res:
                after = self.d.screenshot()
                self.save_stuck(after, "test_after")
                log.info("✔ 領取成功（點擊方式 %s 有效）", mode)
                return mode
            after = self.d.screenshot()
            log.warning("✘ %d 秒內畫面沒有變化，換下一種點擊方式", self.cfg.get("claim_timeout", 10))
        self.save_stuck(after, "test_after")
        log.error("三種點擊方式都沒有反應，請把模擬器設定中的「ADB 連線／root」相關選項打開後再試")
        return None

    # ============================================================
    # 自動販售：menu → 商店 → 喵蓮社 → 販售卡片 → 點卡 → 販賣 → 是 → OK
    # ============================================================
    SELL_XS = (138, 338, 538, 738, 938)     # 販售清單格子中心（1080x1920）
    SELL_YS = (887, 1087, 1287)
    SELL_HALF = 88

    def sell_slot_empty(self, screen):
        """販售清單最左上角那格是不是空的：空格是單色底（各色彩標準差約 5），有卡時約 70 以上"""
        sx, sy = screen.shape[1] / 1080, screen.shape[0] / 1920
        h = self.SELL_HALF
        x, y = self.SELL_XS[0], self.SELL_YS[0]
        box = screen[int((y - h) * sy):int((y + h) * sy), int((x - h) * sx):int((x + h) * sx)]
        return float(box.reshape(-1, 3).std(0).max()) < self.cfg.get("sell_empty_std", 25)

    SELL_COUNT_BOX = (495, 1465, 590, 1515)   # 販售清單下方頁數「0 / 0」文字位置（1080x1920）

    def sell_count_zero(self, screen):
        """清單下方的頁數是不是「0 / 0」（只有清單真的空了才會這樣；賣卡刷新中仍是 1/4 之類）"""
        if not hasattr(self, "_zero_ref"):
            path = os.path.join(self.root, "assets", "sell_empty_count.png")
            ref = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE) if os.path.exists(path) else None
            self._zero_ref = ref.astype(np.float32) if ref is not None else None
        if self._zero_ref is None:
            return None
        h, w = screen.shape[:2]
        x1, y1, x2, y2 = self.SELL_COUNT_BOX
        crop = screen[int(y1 * h / 1920):int(y2 * h / 1920), int(x1 * w / 1080):int(x2 * w / 1080)]
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if crop.shape != self._zero_ref.shape:
            crop = cv2.resize(crop, self._zero_ref.shape[::-1])
        a = crop.astype(np.float32) - crop.mean()
        b = self._zero_ref - self._zero_ref.mean()
        score = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))
        return score >= 0.85

    def wait_tap_any(self, names, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            s = self.d.screenshot()
            for n in names:
                p = self.v.find(s, n)
                if p:
                    self.tap_at(p)
                    return n
            time.sleep(0.4)
        return None

    def goto_sell_list(self):
        """從任何畫面走到喵蓮社的「販售卡片」分頁"""
        for _ in range(25):
            if self.stop_requested:
                return False
            s = self.d.screenshot()
            if self.v.find(s, "sell_ok"):
                self.tap_at(self.v.find(s, "sell_ok"))
            elif self.v.find(s, "sell_no"):
                self.tap_at(self.v.find(s, "sell_no"))
            elif self.v.find(s, "sell_back") and self.v.find(s, "sell_tab"):
                log.info("切換到「販售卡片」分頁")
                self.tap_at(self.v.find(s, "sell_tab"))
                time.sleep(2.0)
                return True
            elif self.v.find(s, "sell_nyan"):
                log.info("進入喵蓮社")
                self.tap_at(self.v.find(s, "sell_nyan"))
            elif self.v.find(s, "sell_shop"):
                log.info("進入商店")
                self.tap_at(self.v.find(s, "sell_shop"))
            elif self.v.find(s, "sell_menu"):
                log.info("打開 menu")
                self.tap_at(self.v.find(s, "sell_menu"))
            time.sleep(1.5)
        log.error("走不到販售畫面")
        self.save_stuck(self.d.screenshot(), "sell_nav")
        return False

    def run_sell(self, max_count=None):
        """固定點販售清單最左上角那張 → 販賣 → 是 → OK；後面的卡會自動補上，直到清單空了

        快速版：不再每一步固定等待，而是一直截圖，哪個按鈕一出現就馬上點。
        同一個按鈕點過後短時間內不重複點，避免畫面還沒反應時連點兩次。"""
        cfg = self.cfg
        max_count = max_count or cfg.get("max_sell", 999)
        poll = cfg.get("sell_poll", 0.05)            # 每次截圖之間的間隔（秒）
        retap = cfg.get("sell_retap", 0.5)           # 同一個按鈕最快多久可以再點一次
        empty_after = cfg.get("sell_empty_after", 3.0)  # 點卡片後幾秒都沒出現任何按鈕，就當作清單已清空
        log.info("開始販售（快速模式：按鈕一出現就點，直到清單清空）")
        if not self.goto_sell_list():
            return 0
        sx, sy = self.d.width / 1080, self.d.height / 1920
        first = (self.SELL_XS[0] * sx, self.SELL_YS[0] * sy)
        sold = 0
        last_tap = {}            # 按鈕名稱 → 上次點擊時間
        card_taps = 0            # 上次看到任何販售按鈕之後，點了幾次卡片
        first_card_tap = time.time()
        empty_since = None       # 第一次看到空白清單的時間
        stage_since = time.time()
        stage = None
        t0 = time.time()
        shots, shot_time = 0, 0.0
        seen = {}                # 本張卡各按鈕第一次出現的時間（統計用）
        steps = {"card→販賣": [], "販賣→是": [], "是→OK": [], "OK→下一張": []}
        tap = self.d.tap_async if hasattr(self.d, "tap_async") else self.d.tap

        def can_tap(name, gap=retap):
            return time.time() - last_tap.get(name, 0) >= gap

        while not self.stop_requested and sold < max_count:
            ts = time.time()
            s = self.d.screenshot()
            shots += 1
            shot_time += time.time() - ts
            hit = None
            for n in ("sell_ok", "sell_yes", "sell_btn"):
                p = self.v.find(s, n)
                if p:
                    hit = (n, p)
                    break
            now = time.time()
            if hit:
                n, p = hit
                card_taps = 0
                if n != stage:
                    stage, stage_since = n, now
                    prev = {"sell_btn": ("card", "card→販賣"), "sell_yes": ("sell_btn", "販賣→是"),
                            "sell_ok": ("sell_yes", "是→OK")}[n]
                    if prev[0] in last_tap:
                        steps[prev[1]].append(now - last_tap[prev[0]])
                elif n == "sell_yes" and now - stage_since > 6:
                    log.warning("確認視窗一直沒反應，按取消後重試")
                    self.wait_tap_any(["sell_cancel"], 2)
                    stage = None
                    continue
                elif n == "sell_ok" and now - stage_since > 10:
                    log.error("「販售成功」視窗關不掉，停止")
                    self.save_stuck(s, "sell_no_ok")
                    break
                if can_tap(n):
                    tap(p[0], p[1])
                    if n == "sell_ok" and last_tap.get("sell_ok", 0) < last_tap.get("sell_yes", 0):
                        sold += 1
                        log.info("✔ 販售成功（共 %d 張）", sold)
                    last_tap[n] = now
            else:
                stage = None
                # 沒有任何販售按鈕：清單空了就結束，否則點最左上角的卡
                if self.sell_slot_empty(s):
                    empty_since = empty_since or now
                    zero = self.sell_count_zero(s)
                    # 賣完一張後清單會短暫空白刷新：要同時看到頁數「0 / 0」才算真的空了。
                    # 萬一頁數比對不到（解析度不同等），空白超過 sell_empty_wait 秒也當作空了。
                    if (zero and now - empty_since >= 0.3) or \
                            now - empty_since >= cfg.get("sell_empty_wait", 6.0):
                        log.info("販售清單已經是空的")
                        break
                    time.sleep(poll)
                    continue
                empty_since = None
                if can_tap("card", retap):
                    if card_taps >= 3 and now - first_card_tap >= empty_after:
                        log.info("點最左上角沒有出現「販賣」鈕，販售清單已清空")
                        break
                    if card_taps == 0 and "sell_ok" in last_tap and sold:
                        steps["OK→下一張"].append(now - last_tap["sell_ok"])
                    tap(*first, jitter=4)
                    if card_taps == 0:
                        first_card_tap = now
                    last_tap["card"] = now
                    card_taps += 1
            time.sleep(poll)
        spent = time.time() - t0
        if hasattr(self.d, "close_shell"):
            self.d.close_shell()
        log.info("販售結束：共賣出 %d 張", sold)
        return sold
