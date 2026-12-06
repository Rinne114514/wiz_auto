"""ADB 裝置控制（沿用 BBchannel 的 adb 與 MuMu 連線方式）"""
import os
import random
import subprocess
import time

import cv2
import numpy as np

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class DeviceNotFound(RuntimeError):
    def __init__(self, serial, devices):
        super().__init__(f"找不到裝置 {serial}")
        self.devices = devices


def list_devices(adb_path):
    """回傳 adb devices 中狀態為 device 的序號清單"""
    out = subprocess.run([adb_path, "devices"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         timeout=15, creationflags=CREATE_NO_WINDOW).stdout.decode("utf-8", "ignore")
    return [l.split()[0] for l in out.splitlines()[1:] if len(l.split()) >= 2 and l.split()[1] == "device"]


class AdbDevice:
    TAP_MODES = ("swipe", "tap", "touchscreen")
    GOOD_ADB = {}          # 裝置序號 → 測試成功的 adb 路徑（同一次執行內共用）

    def __init__(self, adb_path, serial, package=None, tap_mode="swipe", tap_ms=120, alt_adbs=None,
                 allow_fallback=False):
        self.adb = adb_path
        self.allow_fallback = allow_fallback
        self.alt_adbs = [a for a in (alt_adbs or []) if a != adb_path]
        self.tap_mode = tap_mode
        self.tap_ms = tap_ms
        self.serial = serial
        self.package = package
        self.width = None
        self.height = None
        self.on_frame = None   # 每次截圖後呼叫 on_frame(img)，給介面預覽用

    # ---------- 基礎 ----------
    def _run(self, *args, timeout=20, binary=False):
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return r.stdout if binary else r.stdout.decode("utf-8", "ignore")

    def _probe(self):
        """測試這個 adb 能否在此裝置正常執行指令"""
        try:
            out = self._run("shell", "echo", "wiz_ok", timeout=8)
            return "wiz_ok" in out
        except subprocess.TimeoutExpired:
            return False

    def _attach(self):
        if ":" in (self.serial or ""):
            try:
                subprocess.run([self.adb, "connect", self.serial], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=15, creationflags=CREATE_NO_WINDOW)
            except subprocess.TimeoutExpired:
                pass
        return list_devices(self.adb)

    def connect(self):
        good = AdbDevice.GOOD_ADB.get(self.serial)
        if good and good != self.adb:
            self.alt_adbs = [self.adb] + [a for a in self.alt_adbs if a != good]
            self.adb = good
        devices = self._attach()
        if self.serial not in devices:
            raise DeviceNotFound(self.serial, devices)
        if not self._probe():
            ok = False
            if self.allow_fallback:
                # 換其他 adb（注意：不同版本的 adb 會互相關閉對方的連線服務，預設不啟用）
                first = self.adb
                for alt in self.alt_adbs:
                    self.adb = alt
                    try:
                        if self.serial in self._attach() and self._probe():
                            ok = True
                            break
                    except Exception:
                        continue
                if not ok:
                    self.adb = first
            if not ok:
                raise RuntimeError(f"裝置 {self.serial} 清單上看得到，但沒有回應指令。"
                                   "請確認這台模擬器已完全開機，並在模擬器設定中開啟 ADB（Android 調試橋）")
        AdbDevice.GOOD_ADB[self.serial] = self.adb
        # 關閉可能殘留的「指標位置／觸控顯示」；失敗不影響連線
        try:
            self._run("shell", "settings put system pointer_location 0; settings put system show_touches 0",
                      timeout=5)
        except Exception:
            pass
        img = self.screenshot()
        self.height, self.width = img.shape[:2]
        return self.width, self.height

    # ---------- 截圖 ----------
    raw_ok = None   # 原始格式截圖是否可用（None = 還沒測試）

    def _screenshot_raw(self):
        """不壓縮 PNG 的原始截圖，比 screencap -p 快很多；格式不對就回傳 None"""
        raw = self._run("exec-out", "screencap", binary=True)
        if not raw or len(raw) < 16:
            return None
        w = int.from_bytes(raw[0:4], "little")
        h = int.from_bytes(raw[4:8], "little")
        if w <= 0 or h <= 0 or w > 8000 or h > 8000:
            return None
        body = w * h * 4
        header = len(raw) - body
        if header not in (12, 16):
            return None
        fmt = int.from_bytes(raw[8:12], "little")
        if fmt not in (1, 2, 5):          # 1 RGBA、2 RGBX、5 BGRA，其他格式改用 PNG
            return None
        arr = np.frombuffer(raw, np.uint8, count=body, offset=header).reshape(h, w, 4)
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR if fmt == 5 else cv2.COLOR_RGBA2BGR)

    def screenshot(self):
        for _ in range(3):
            img = None
            if self.raw_ok is not False:
                try:
                    img = self._screenshot_raw()
                except Exception:
                    img = None
                if self.raw_ok is None:
                    self.raw_ok = img is not None
            if img is None:
                raw = self._run("exec-out", "screencap", "-p", binary=True)
                if raw:
                    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                if self.on_frame:
                    try:
                        self.on_frame(img)
                    except Exception:
                        pass
                return img
            time.sleep(0.5)
        raise RuntimeError("截圖失敗，請確認模擬器是否開啟 ADB")

    # ---------- 操作 ----------
    _shell = None   # 常駐的 adb shell，用來送出不等待結果的點擊

    def tap_cmd(self, x, y):
        mode = self.tap_mode
        if mode == "tap":
            return f"input tap {x} {y}"
        if mode == "touchscreen":
            return f"input touchscreen swipe {x} {y} {x} {y} {self.tap_ms}"
        return f"input swipe {x} {y} {x} {y} {self.tap_ms + random.randint(0, 40)}"

    def tap_async(self, x, y, jitter=6):
        """送出點擊後立刻返回，不等模擬器執行完（透過常駐 adb shell，省掉每次啟動 adb 的時間）"""
        x = int(x + random.randint(-jitter, jitter))
        y = int(y + random.randint(-jitter, jitter))
        try:
            if self._shell is None or self._shell.poll() is not None:
                cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + ["shell"]
                self._shell = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            self._shell.stdin.write((self.tap_cmd(x, y) + "\n").encode())
            self._shell.stdin.flush()
        except Exception:
            self._shell = None
            self.tap(x, y, jitter=0)

    def close_shell(self):
        if self._shell is not None:
            try:
                self._shell.stdin.write(b"exit\n")
                self._shell.stdin.flush()
                self._shell.wait(timeout=3)
            except Exception:
                try:
                    self._shell.kill()
                except Exception:
                    pass
            self._shell = None

    def tap(self, x, y, jitter=6):
        x = int(x + random.randint(-jitter, jitter))
        y = int(y + random.randint(-jitter, jitter))
        mode = self.tap_mode
        if mode == "tap":
            self._run("shell", "input", "tap", str(x), str(y))
        elif mode == "touchscreen":
            self._run("shell", "input", "touchscreen", "swipe", str(x), str(y), str(x), str(y),
                      str(self.tap_ms))
        else:  # swipe：原地按住一小段時間，藍疊等模擬器較能接收
            ms = self.tap_ms + random.randint(0, 40)
            self._run("shell", "input", "swipe", str(x), str(y), str(x), str(y), str(ms))

    def tap_ratio(self, rx, ry, jitter=6):
        self.tap(rx * self.width, ry * self.height, jitter)

    def swipe(self, x1, y1, x2, y2, ms=300):
        self._run("shell", "input", "swipe", *map(lambda v: str(int(v)), (x1, y1, x2, y2)), str(ms))

    def drag(self, x, y1, y2, ms=800, hold_ms=400):
        """拖曳後在終點停住再放開（放開時速度為 0，清單不會因慣性繼續滑）"""
        x, y1, y2 = int(x), int(y1), int(y2)
        cmd = (f"input swipe {x} {y1} {x} {y2} {int(ms)}; "
               f"input swipe {x} {y2} {x} {y2} {int(hold_ms)}")
        self._run("shell", cmd, timeout=30)

    def back(self):
        self._run("shell", "input", "keyevent", "4")

    def restart_app(self):
        if not self.package:
            return
        self._run("shell", "am", "force-stop", self.package)
        time.sleep(2)
        self._run("shell", "monkey", "-p", self.package, "-c",
                  "android.intent.category.LAUNCHER", "1")


# ---------------------------------------------------------------- 搜尋模擬器
def _bluestacks_conf_ports():
    """從藍疊／MSI App Player 的 bluestacks.conf 讀出各實例的 ADB 連接埠"""
    import glob
    import re
    ports = {}
    for base in (os.environ.get("ProgramData", r"C:\ProgramData"), r"C:\ProgramData"):
        for conf in glob.glob(os.path.join(base, "BlueStacks*", "bluestacks.conf")):
            try:
                with open(conf, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        m = re.match(r'bst\.instance\.([^.]+)\.status\.adb_port="?(\d+)', line.strip())
                        if m:
                            ports[int(m.group(2))] = f"藍疊 {m.group(1)}"
            except OSError:
                pass
    return ports


def _emulator_ports():
    ports = {}
    for i in range(8):
        ports[16384 + 32 * i] = f"MuMu12 #{i}"
    ports[7555] = "MuMu6"
    for p in range(5555, 5601):                     # 雷電／藍疊／MSI App Player 常用範圍（含 5556）
        ports.setdefault(p, "雷電/藍疊")
    ports[62001] = "夜神 #0"
    for i in range(8):
        ports[62025 + i] = f"夜神 #{i + 1}"
    for i in range(6):
        ports[21503 + 10 * i] = f"逍遙 #{i}"
    ports.update(_bluestacks_conf_ports())         # 藍疊設定檔裡的實際連接埠優先
    return ports


def _port_open(port, timeout=0.15):
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", port)) == 0


def scan_devices(adb_path):
    """掃描本機模擬器並回傳 [(serial, 說明), ...]"""
    from concurrent.futures import ThreadPoolExecutor
    ports = _emulator_ports()
    with ThreadPoolExecutor(16) as ex:
        opened = [p for p, ok in zip(ports, ex.map(_port_open, ports)) if ok]
    for p in opened:
        try:
            subprocess.run([adb_path, "connect", f"127.0.0.1:{p}"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=5, creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            pass
    out = subprocess.run([adb_path, "devices", "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         timeout=10, creationflags=CREATE_NO_WINDOW).stdout.decode("utf-8", "ignore")
    found = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2 or parts[1] != "device":
            continue
        serial = parts[0]
        model = next((x.split(":", 1)[1] for x in parts if x.startswith("model:")), "")
        label = ""
        if serial.startswith("127.0.0.1:"):
            label = ports.get(int(serial.split(":")[1]), "")
        elif serial.startswith("emulator-"):
            label = "雷電/藍疊"
        found.append((serial, " ".join(x for x in (label, model) if x)))
    return found
