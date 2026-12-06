"""點擊診斷 3：找出能在 MSI App Player / 藍疊上生效的點擊方式

測試動作（無害）：點「精靈」篩選鈕 → 截圖確認篩選視窗有出現 → 點「返回」關閉。
依序測試：
  A. 藍疊 HD-Adb（先 connect）送 input tap
  B. 直接對模擬器視窗送滑鼠訊息（PostMessage，背景點擊）
  C. 真實滑鼠點擊（SendInput，會短暫移動你的滑鼠）
結果存在 diagnose3.txt
"""
import ctypes
import glob
import os
import subprocess
import sys
import time
from ctypes import wintypes

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import CREATE_NO_WINDOW  # noqa: E402
from wiz.vision import Vision  # noqa: E402

FILTER = (762, 447)     # 上方篩選鈕（精靈）
BACK = (695, 1375)      # 篩選視窗的「返回」
lines = []
cfg = load_config()
SERIAL = cfg["serial"]
OUR_ADB = resolve_adb(cfg["adb_path"])
V = Vision(os.path.join(ROOT, "assets"), cfg["base_width"], cfg["match_threshold"])


def rec(title, text):
    lines.append(f"===== {title}\n{text}\n")
    print(f"[{title}] {str(text)[:400]}")


def sh(adb, *args, binary=False, timeout=15):
    try:
        r = subprocess.run([adb] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, creationflags=CREATE_NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError) as e:
        return b"" if binary else f"({e})"
    return r.stdout if binary else f"[{r.returncode}] " + (r.stdout + r.stderr).decode("utf-8", "ignore").strip()[:300]


def screenshot(adb=None):
    for a in ([adb] if adb else []) + [OUR_ADB]:
        raw = sh(a, "-s", SERIAL, "exec-out", "screencap", "-p", binary=True)
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
        if img is not None:
            return img
    return None


def dialog_open(adb=None):
    time.sleep(1.5)
    img = screenshot(adb)
    if img is None:
        return None
    return V.find(img, "gift_dialog") is not None


# ---------------------------------------------------------------- A. HD-Adb
def test_hdadb():
    hd = []
    for base in (r"C:\Program Files", r"C:\Program Files (x86)", r"D:\Program Files"):
        hd += glob.glob(os.path.join(base, "BlueStacks*", "HD-Adb.exe"))
    if not hd:
        rec("A. HD-Adb", "找不到")
        return False
    adb = hd[0]
    rec("A. HD-Adb connect", sh(adb, "connect", SERIAL))
    rec("A. HD-Adb devices", sh(adb, "devices"))
    rec("A. HD-Adb shell echo", sh(adb, "-s", SERIAL, "shell", "echo", "hello"))
    rec("A. HD-Adb input tap", sh(adb, "-s", SERIAL, "shell", "input", "tap", *map(str, FILTER)))
    ok = dialog_open(adb)
    rec("A. 篩選視窗出現？", ok)
    if ok:
        sh(adb, "-s", SERIAL, "shell", "input", "tap", *map(str, BACK))
    sh(adb, "kill-server")
    sh(OUR_ADB, "connect", SERIAL)
    return bool(ok)


# ---------------------------------------------------------------- 視窗
user32 = ctypes.windll.user32 if os.name == "nt" else None
kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)


def wtext(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, b, 256)
    return b.value


def wclass(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, b, 256)
    return b.value


def wsize(h):
    r = wintypes.RECT()
    user32.GetClientRect(h, ctypes.byref(r))
    return r.right, r.bottom


def proc_name(h):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    hp = kernel32.OpenProcess(0x1000, False, pid.value)
    if not hp:
        return ""
    b = ctypes.create_unicode_buffer(512)
    n = wintypes.DWORD(512)
    kernel32.QueryFullProcessImageNameW(hp, 0, b, ctypes.byref(n))
    kernel32.CloseHandle(hp)
    return os.path.basename(b.value)


def find_player_windows():
    tops = []

    def on_top(h, _):
        if user32.IsWindowVisible(h) and proc_name(h).lower() in ("hd-player.exe", "bluestacks.exe"):
            tops.append(h)
        return True
    user32.EnumWindows(EnumProc(on_top), 0)
    result = []
    for t in tops:
        kids = []
        user32.EnumChildWindows(t, EnumProc(lambda c, _: kids.append(c) or True), 0)
        result.append((t, kids))
    return result


def client_point(h, x, y):
    """把 1080x1920 座標換算到視窗客戶區（等比例置中）"""
    w, hh = wsize(h)
    s = min(w / 1080, hh / 1920)
    ox, oy = (w - 1080 * s) / 2, (hh - 1920 * s) / 2
    return int(ox + x * s), int(oy + y * s)


def post_click(h, x, y):
    cx, cy = client_point(h, x, y)
    lp = (cy << 16) | (cx & 0xFFFF)
    user32.PostMessageW(h, 0x0200, 0, lp)        # WM_MOUSEMOVE
    user32.PostMessageW(h, 0x0201, 1, lp)        # WM_LBUTTONDOWN
    time.sleep(0.08)
    user32.PostMessageW(h, 0x0202, 0, lp)        # WM_LBUTTONUP


def real_click(h, x, y):
    cx, cy = client_point(h, x, y)
    pt = wintypes.POINT(cx, cy)
    user32.ClientToScreen(h, ctypes.byref(pt))
    old = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetForegroundWindow(user32.GetAncestor(h, 2))
    time.sleep(0.2)
    user32.SetCursorPos(pt.x, pt.y)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.08)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.1)
    user32.SetCursorPos(old.x, old.y)


def test_windows():
    if not user32:
        return
    wins = find_player_windows()
    desc = []
    for t, kids in wins:
        desc.append(f"TOP hwnd={t} class={wclass(t)} title={wtext(t)!r} client={wsize(t)}")
        for c in kids:
            desc.append(f"   child hwnd={c} class={wclass(c)} title={wtext(c)!r} client={wsize(c)} "
                        f"visible={bool(user32.IsWindowVisible(c))}")
    rec("模擬器視窗（HD-Player.exe）", "\n".join(desc) or "(找不到)")
    if not wins:
        return
    candidates = []
    for t, kids in wins:
        candidates += [c for c in kids if user32.IsWindowVisible(c)] + [t]
    # B. 背景點擊
    for h in candidates:
        post_click(h, *FILTER)
        ok = dialog_open()
        rec(f"B. PostMessage hwnd={h} class={wclass(h)} 篩選視窗出現？", ok)
        if ok:
            post_click(h, *BACK)
            time.sleep(1)
            rec("B. 結果", f"有效：hwnd={h} class={wclass(h)} title={wtext(h)!r}")
            return
    # C. 真實滑鼠
    for h in candidates:
        real_click(h, *FILTER)
        ok = dialog_open()
        rec(f"C. 真實滑鼠 hwnd={h} class={wclass(h)} 篩選視窗出現？", ok)
        if ok:
            real_click(h, *BACK)
            time.sleep(1)
            rec("C. 結果", f"有效：hwnd={h} class={wclass(h)} title={wtext(h)!r}")
            return


def main():
    rec("裝置", SERIAL)
    img = screenshot()
    rec("截圖可用？", img is not None)
    if img is not None and not V.find(img, "gift_filter_spirit") and not V.find(img, "gift_filter_all"):
        rec("警告", "目前不在禮物一覽畫面，篩選鈕測試可能不準")
    if not test_hdadb():
        test_windows()
    with open(os.path.join(ROOT, "diagnose3.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("\n診斷完成：diagnose3.txt")


if __name__ == "__main__":
    main()
