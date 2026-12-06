"""點擊診斷 2：測試不同的 adb 送指令方式、藍疊 HD-Adb，以及藍疊視窗資訊
點擊只會發生在「禮物一覽」標題列（安全位置）。結果存在 diagnose2.txt
"""
import ctypes
import glob
import os
import subprocess
import sys
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from main import load_config, resolve_adb  # noqa: E402
from wiz.adb import CREATE_NO_WINDOW  # noqa: E402

X, Y = 540, 300
lines = []


def rec(title, text):
    lines.append(f"===== {title}\n{text}\n")
    print(f"[{title}] {text[:300]}")


def run(adb, serial, *args, timeout=15):
    try:
        r = subprocess.run([adb, "-s", serial] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return f"[{r.returncode}] " + (r.stdout + r.stderr).decode("utf-8", "ignore").strip()[:500]
    except subprocess.TimeoutExpired:
        return "(逾時)"
    except OSError as e:
        return f"(無法執行 {e})"


def adb_tests(adb, serial, tag):
    rec(f"{tag} adb version", subprocess.run([adb, "version"], stdout=subprocess.PIPE,
                                               creationflags=CREATE_NO_WINDOW).stdout.decode("utf-8", "ignore")[:200])
    rec(f"{tag} shell echo", run(adb, serial, "shell", "echo", "hello"))
    rec(f"{tag} shell id", run(adb, serial, "shell", "id"))
    rec(f"{tag} which input", run(adb, serial, "shell", "ls -l /system/bin/input /system/bin/wm"))
    rec(f"{tag} shell input tap", run(adb, serial, "shell", "input", "tap", str(X), str(Y)))
    rec(f"{tag} shell 'input tap'(單一字串)", run(adb, serial, "shell", f"input tap {X} {Y}"))
    rec(f"{tag} exec-out input tap", run(adb, serial, "exec-out", "input", "tap", str(X), str(Y)))
    rec(f"{tag} shell sh -c", run(adb, serial, "shell", f"sh -c 'input tap {X} {Y}'"))
    rec(f"{tag} cmd input", run(adb, serial, "shell", f"cmd input tap {X} {Y}"))
    rec(f"{tag} wm size", run(adb, serial, "shell", "wm size"))


def windows():
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    found = []
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def text(h):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(h, buf, 256)
        return buf.value

    def cls(h):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, buf, 256)
        return buf.value

    def rect(h):
        r = wintypes.RECT()
        user32.GetClientRect(h, ctypes.byref(r))
        return f"{r.right - r.left}x{r.bottom - r.top}"

    def on_top(h, _):
        t = text(h)
        if user32.IsWindowVisible(h) and t and ("BlueStacks" in t or "藍疊" in t or "蓝叠" in t
                                                or "App Player" in t or "雷電" in t or "LDPlayer" in t):
            kids = []

            def on_child(c, _):
                kids.append(f"    child hwnd={c} class={cls(c)} title={text(c)!r} size={rect(c)} "
                            f"visible={bool(user32.IsWindowVisible(c))}")
                return True
            user32.EnumChildWindows(h, EnumProc(on_child), 0)
            found.append(f"hwnd={h} class={cls(h)} title={t!r} size={rect(h)}\n" + "\n".join(kids))
        return True
    user32.EnumWindows(EnumProc(on_top), 0)
    rec("模擬器視窗", "\n".join(found) or "(找不到)")


def main():
    cfg = load_config()
    serial = cfg["serial"]
    adb = resolve_adb(cfg["adb_path"])
    rec("裝置", serial)
    adb_tests(adb, serial, "本工具 adb")

    hd = []
    for base in (r"C:\Program Files", r"C:\Program Files (x86)", r"D:\Program Files", r"D:\BlueStacks", r"C:\ProgramData"):
        hd += glob.glob(os.path.join(base, "BlueStacks*", "HD-Adb.exe"))
    rec("找到的 HD-Adb", "\n".join(hd) or "(找不到)")
    for h in hd[:1]:
        adb_tests(h, serial, "HD-Adb")
        # 換回本工具的 adb server，避免影響之後的連線
        subprocess.run([h, "kill-server"], creationflags=CREATE_NO_WINDOW)
        subprocess.run([adb, "connect", serial], stdout=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)

    windows()
    with open(os.path.join(ROOT, "diagnose2.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("\n診斷完成：diagnose2.txt")


if __name__ == "__main__":
    main()
