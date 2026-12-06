"""OCR：讀取畫面文字並依列分組（禮物盒用）"""
import difflib
import re

_engine = None


def engine():
    global _engine
    if _engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as e:          # 不只 ImportError：onnxruntime 的 DLL 載入失敗也會在這裡
            import sys
            raise RuntimeError(
                f"OCR 套件無法載入（{type(e).__name__}: {e}）。\n"
                f"目前使用的 Python：{sys.executable}\n"
                "請執行資料夾裡的「修復OCR套件.cmd」")
        _engine = RapidOCR()
    return _engine


def read(img):
    """回傳 [{'text', 'x', 'y', 'x1', 'x2', 'h'}, ...]"""
    result, _ = engine()(img)
    out = []
    for box, text, _score in result or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append({"text": text, "x": sum(xs) / 4, "y": sum(ys) / 4,
                    "x1": min(xs), "x2": max(xs), "h": max(ys) - min(ys)})
    return out


def group_rows(items, tol):
    """依 y 座標把文字分成一列一列"""
    rows = []
    for it in sorted(items, key=lambda i: i["y"]):
        if rows and abs(rows[-1][-1]["y"] - it["y"]) <= tol:
            rows[-1].append(it)
        else:
            rows.append([it])
    return [sorted(r, key=lambda i: i["x"]) for r in rows]


def norm(s):
    return re.sub(r"[\s・·、，,。.「」『』【】\[\]()（）]", "", s or "")


def name_match(target, text, ratio=0.8):
    """名稱比對：完全包含，或以等長視窗做模糊比對（容許 OCR 錯一兩個字）"""
    t, s = norm(target), norm(text)
    if not t:
        return True
    if t in s:
        return True
    n = len(t)
    for i in range(max(1, len(s) - n + 1)):
        if difflib.SequenceMatcher(None, t, s[i:i + n]).ratio() >= ratio:
            return True
    return False


def rank_match(rank, text):
    """階級比對：S 不會誤中 SS / S+，SS+ 只中 SS+"""
    if not rank:
        return True
    r = re.escape(rank.upper())
    return re.search(rf"(?<![A-Z+]){r}(?![A-Z+])", text.upper().replace("＋", "+")) is not None
