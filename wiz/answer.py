"""答題模組：OCR 讀題 + 題庫比對 + 自動學習

OCR 為選用功能（需 pip install rapidocr_onnxruntime）。
未安裝 OCR 時，腳本只會依屬性優先順序選面板（等同猜題）。
"""
import difflib
import json
import os
import re
import threading

_ocr = None
_ocr_lock = threading.Lock()


def get_ocr():
    global _ocr
    if _ocr is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = RapidOCR()
        except Exception:
            _ocr = False
    return _ocr or None


def ocr_text(img):
    ocr = get_ocr()
    if not ocr:
        return ""
    with _ocr_lock:
        result, _ = ocr(img)
    if not result:
        return ""
    # 依 y 再 x 排序後串接
    result.sort(key=lambda r: (round(r[0][0][1] / 20), r[0][0][0]))
    return "".join(r[1] for r in result)


def normalize(s):
    return re.sub(r"[\s、。，,.!?！？「」『』（）()・…:：]", "", s or "")


class QuestionBank:
    def __init__(self, path, match_ratio=0.8):
        self.path = path
        self.match_ratio = match_ratio
        self.data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        self._keys = list(self.data.keys())

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def lookup(self, question):
        """回傳 (答案字串, 相似度)；題庫格式 {"題目": "答案"}"""
        q = normalize(question)
        if not q:
            return None, 0
        if q in self.data:
            return self.data[q], 1.0
        best = difflib.get_close_matches(q, self._keys, n=1, cutoff=self.match_ratio)
        if best:
            return self.data[best[0]], difflib.SequenceMatcher(None, q, best[0]).ratio()
        return None, 0

    def learn(self, question, answer):
        q, a = normalize(question), normalize(answer)
        if q and a and self.data.get(q) != a:
            if q not in self.data:
                self._keys.append(q)
            self.data[q] = a
            self.save()


def pick_answer(bank_answer, options):
    """在 4 個選項文字中找出最接近題庫答案者，回傳 index 或 None"""
    if not bank_answer:
        return None
    a = normalize(bank_answer)
    best_i, best_r = None, 0.0
    for i, opt in enumerate(options):
        r = difflib.SequenceMatcher(None, a, normalize(opt)).ratio()
        if r > best_r:
            best_i, best_r = i, r
    return best_i if best_r >= 0.6 else None
