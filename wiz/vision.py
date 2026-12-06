"""模板比對（取代 BBchannel 內的 airtest Template）

assets/ 下的圖片以「基準寬度」base_width 截取；執行時依實際解析度縮放，
所以不同模擬器解析度（只要比例相同）都能共用一套模板。
"""
import os

import cv2
import numpy as np


class Vision:
    def __init__(self, asset_dir, base_width=720, threshold=0.85):
        self.asset_dir = asset_dir
        self.base_width = base_width
        self.threshold = threshold
        self._cache = {}
        self._scaled = {}

    def _load(self, name):
        if name not in self._cache:
            path = os.path.join(self.asset_dir, name if name.endswith(".png") else name + ".png")
            if not os.path.exists(path):
                self._cache[name] = None
            else:
                # cv2.imread 不支援中文路徑，改用 imdecode
                self._cache[name] = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        return self._cache[name]

    def has(self, name):
        return self._load(name) is not None

    def _template(self, name, screen_w):
        key = (name, screen_w)
        if key not in self._scaled:
            tpl = self._load(name)
            if tpl is None:
                self._scaled[key] = None
            else:
                s = screen_w / self.base_width
                if abs(s - 1) > 0.01:
                    tpl = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                self._scaled[key] = tpl
        return self._scaled[key]

    def find(self, screen, name, threshold=None, region=None):
        """回傳 (中心x, 中心y, 分數)，找不到回傳 None。region = (x1,y1,x2,y2) 比例座標"""
        tpl = self._template(name, screen.shape[1])
        if tpl is None:
            return None
        ox = oy = 0
        img = screen
        if region:
            h, w = screen.shape[:2]
            x1, y1, x2, y2 = int(region[0] * w), int(region[1] * h), int(region[2] * w), int(region[3] * h)
            img = screen[y1:y2, x1:x2]
            ox, oy = x1, y1
        if img.shape[0] < tpl.shape[0] or img.shape[1] < tpl.shape[1]:
            return None
        res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score >= (threshold or self.threshold):
            th, tw = tpl.shape[:2]
            return (ox + loc[0] + tw // 2, oy + loc[1] + th // 2, score)
        return None

    def find_any(self, screen, names, threshold=None):
        for n in names:
            r = self.find(screen, n, threshold)
            if r:
                return n, r
        return None, None


# ---------- 屬性顏色判斷（答案面板的火／水／雷） ----------
DEFAULT_HSV = {
    "火": [[0, 120, 120], [10, 255, 255]],
    "火2": [[170, 120, 120], [180, 255, 255]],
    "水": [[95, 120, 120], [125, 255, 255]],
    "雷": [[20, 120, 120], [35, 255, 255]],
}


def classify_element(panel_bgr, hsv_ranges=None, min_ratio=0.08):
    """依 HSV 色彩比例判斷答案面板屬性，回傳 '火' / '水' / '雷' / None"""
    hsv_ranges = hsv_ranges or DEFAULT_HSV
    hsv = cv2.cvtColor(panel_bgr, cv2.COLOR_BGR2HSV)
    total = hsv.shape[0] * hsv.shape[1]
    scores = {}
    for key, (lo, hi) in hsv_ranges.items():
        elem = key.rstrip("0123456789")
        cnt = cv2.countNonZero(cv2.inRange(hsv, np.array(lo), np.array(hi)))
        scores[elem] = scores.get(elem, 0) + cnt / total
    best = max(scores, key=scores.get)
    return best if scores[best] >= min_ratio else None


def crop_ratio(img, box):
    h, w = img.shape[:2]
    return img[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]


def find_all_in(vision, screen, name, threshold=None, min_dist=20):
    """找出畫面上所有符合模板的位置，回傳 [(x, y, score), ...]（由上到下）"""
    tpl = vision._template(name, screen.shape[1])
    if tpl is None:
        return []
    res = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
    th = threshold or vision.threshold
    ys, xs = np.where(res >= th)
    order = np.argsort(-res[ys, xs])
    picked = []
    h, w = tpl.shape[:2]
    for i in order:
        x, y = int(xs[i]) + w // 2, int(ys[i]) + h // 2
        if all(abs(x - px) > min_dist or abs(y - py) > min_dist for px, py, _ in picked):
            picked.append((x, y, float(res[ys[i], xs[i]])))
    return sorted(picked, key=lambda p: p[1])
