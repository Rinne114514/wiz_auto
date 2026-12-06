"""把電腦版連同 Python 打包成免安裝版壓縮檔。

用法：在 wiz_auto 資料夾雙擊「打包免安裝版.cmd」
會用你電腦上目前的 Python（需為 python.org 安裝版），複製一份精簡過的 Python，
裝入需要的套件，再壓縮成 dist\\黑貓維茲禮物盒助手_電腦版_免安裝_v1.2.zip
"""
import fnmatch
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
NAME = "黑貓維茲禮物盒助手_電腦版"
SRC_ZIP = os.path.join(DIST, NAME + "_v1.2.zip")
OUT_ZIP = os.path.join(DIST, NAME + "_免安裝_v1.2.zip")
WORK = os.path.join(DIST, "_portable_build")
PKG = os.path.join(WORK, NAME)
PYDIR = os.path.join(PKG, "python")

# 不需要的 Python 部分（相對於 Python 安裝資料夾）
SKIP_TOP = {"doc", "tools", "include", "libs", "scripts", "share"}
SKIP_LIB = {"test", "site-packages", "idlelib", "ensurepip_tests", "lib2to3"}
SKIP_ANY = ["__pycache__", "*.pyc", "*.pdb", "tests", "test", "unittest_tests"]


def step(msg):
    print("\n=== " + msg + " ===", flush=True)


def fail(msg):
    print("\n[失敗] " + msg)
    sys.exit(1)


def ignore(dirpath, names):
    rel = os.path.relpath(dirpath, sys.base_prefix).replace("\\", "/").lower()
    out = set()
    for n in names:
        low = n.lower()
        if rel == "." and low in SKIP_TOP:
            out.add(n)
        elif rel == "lib" and low in SKIP_LIB:
            out.add(n)
        elif any(fnmatch.fnmatch(low, p) for p in SKIP_ANY) and not rel.startswith("lib/ensurepip"):
            out.add(n)
    return out


def find_conda(base):
    """base 是 conda 安裝（有 conda-meta）時回傳 conda 執行檔路徑"""
    if not os.path.isdir(os.path.join(base, "conda-meta")):
        return None
    root = base
    # 若目前是某個 conda 環境（envs\xxx），往上找主安裝
    if os.path.basename(os.path.dirname(base)).lower() == "envs":
        root = os.path.dirname(os.path.dirname(base))
    for c in (os.path.join(root, "Scripts", "conda.exe"), os.path.join(root, "condabin", "conda.bat"),
              os.path.join(root, "Library", "bin", "conda.bat")):
        if os.path.exists(c):
            return c
    found = shutil.which("conda")
    if found:
        return found
    fail("偵測到 conda 版 Python，但找不到 conda 指令")


def clean_conda_env_list():
    """從 conda 的環境清單（~/.conda/environments.txt）移除打包用的暫存環境。
    之前失敗留下的中文路徑會讓 conda 每次讀清單都出現 UnicodeDecodeError"""
    path = os.path.join(os.path.expanduser("~"), ".conda", "environments.txt")
    try:
        with open(path, "rb") as f:
            lines = f.read().splitlines()
    except OSError:
        return
    keep = [ln for ln in lines if b"_portable_build" not in ln and b"_pyenv_tmp" not in ln]
    if len(keep) != len(lines):
        with open(path, "wb") as f:
            f.write(b"".join(ln + b"\r\n" for ln in keep))
        print("已清理 conda 環境清單裡的打包暫存路徑", flush=True)


def run(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    print(">", " ".join(args), flush=True)
    return subprocess.run(args, env=env).returncode


LAUNCHERS = {
    "禮物盒介面.cmd": r'''@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "%~dp0python\pythonw.exe" (
    echo [錯誤] 找不到 python 資料夾，請把壓縮檔「整個」解壓縮後再執行
    pause
    exit /b
)
start "" "%~dp0python\pythonw.exe" -s -E gift_gui.py
''',
    "禮物盒介面（顯示訊息視窗）.cmd": r'''@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0python\python.exe" -s -E gift_gui.py
pause
''',
    "修復OCR套件.cmd": r'''@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%~dp0python\python.exe"
echo ===== 檢查 OCR 套件 =====
"%PY%" -s -E -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR(); print('OCR 正常')"
if not errorlevel 1 goto ok
echo.
echo ===== 重新安裝 OCR 套件（需要網路）=====
"%PY%" -s -E -m pip install --force-reinstall --no-warn-script-location rapidocr_onnxruntime onnxruntime
"%PY%" -s -E -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR(); print('OCR 正常')"
if not errorlevel 1 goto ok
echo.
echo [失敗] 若訊息提到 DLL，請安裝 Microsoft Visual C++ 可轉散發套件（x64）：
echo https://aka.ms/vs/17/release/vc_redist.x64.exe
pause
exit /b
:ok
echo 完成
pause
''',
}

README_ADD = """

免安裝版說明
------------
這個版本已內附 Python 與所有套件（python 資料夾），不需要另外安裝 Python，也不需要網路。
- 請把壓縮檔「整個」解壓縮後再執行，不要直接在壓縮檔裡雙擊
- 介面打不開時，執行「禮物盒介面（顯示訊息視窗）.cmd」可以看到錯誤訊息
- 若出現 DLL 相關錯誤，請安裝 Microsoft Visual C++ 可轉散發套件（x64）：
  https://aka.ms/vs/17/release/vc_redist.x64.exe
"""


def main():
    base = sys.base_prefix
    step("使用的 Python：%s（%s）" % (base, sys.version.split()[0]))
    if "windowsapps" in base.lower():
        fail("這是 Microsoft Store 版 Python，無法複製。請到 python.org 下載安裝版後再執行")
    if not os.path.exists(os.path.join(base, "python.exe")):
        fail("在 %s 找不到 python.exe" % base)
    if not os.path.exists(SRC_ZIP):
        fail("找不到 %s" % SRC_ZIP)

    step("解壓縮程式本體")
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    with zipfile.ZipFile(SRC_ZIP) as z:
        z.extractall(WORK)
    if not os.path.isdir(PKG):
        fail("壓縮檔內容不符合預期")

    conda = find_conda(base)
    if conda:
        # Anaconda／Miniconda：整個安裝資料夾有好幾 GB（含所有環境與套件快取），不能直接複製，
        # 改用 conda 建一個只有 Python + tkinter 的乾淨環境
        step("偵測到 Anaconda／Miniconda，建立精簡的 Python 環境（需要網路，約 2～5 分鐘）")
        # conda 遇到含中文的路徑會出現 UnicodeDecodeError（cp950），所以先在純英文路徑建環境再搬過來
        clean_conda_env_list()
        tmp_env = os.path.join(DIST, "_pyenv_tmp")
        shutil.rmtree(tmp_env, ignore_errors=True)
        if run(conda, "create", "-y", "-p", tmp_env, "-c", "conda-forge", "--override-channels",
               "python=3.12", "tk", "pip"):
            fail("conda 建立環境失敗")
        step("把 Python 環境搬進程式資料夾")
        shutil.move(tmp_env, PYDIR)
        clean_conda_env_list()
        py = os.path.join(PYDIR, "python.exe")
    else:
        step("複製 Python（略過說明文件、測試等）")
        shutil.copytree(base, PYDIR, ignore=ignore)
        os.makedirs(os.path.join(PYDIR, "Lib", "site-packages"), exist_ok=True)
        py = os.path.join(PYDIR, "python.exe")

        step("安裝 pip")
        if run(py, "-s", "-E", "-m", "ensurepip", "--default-pip"):
            fail("ensurepip 失敗")

    step("安裝套件（需要網路，約 1～3 分鐘）")
    req = os.path.join(PKG, "requirements.txt")
    if run(py, "-s", "-E", "-m", "pip", "install", "--no-warn-script-location",
           "--disable-pip-version-check", "-r", req):
        fail("套件安裝失敗")

    step("檢查套件")
    if run(py, "-s", "-E", "-c",
           "import cv2, numpy, tkinter; tkinter.Tcl(); from rapidocr_onnxruntime import RapidOCR; RapidOCR(); print('套件全部正常')"):
        fail("套件檢查失敗")

    step("整理檔案")
    for d, dirs, _files in os.walk(PYDIR):
        for x in list(dirs):
            if x == "__pycache__":
                shutil.rmtree(os.path.join(d, x), ignore_errors=True)
                dirs.remove(x)
    if not conda:
        shutil.rmtree(os.path.join(PYDIR, "Scripts"), ignore_errors=True)
    shutil.rmtree(os.path.join(PYDIR, "pkgs"), ignore_errors=True)
    for old in ("禮物盒.cmd",):
        if os.path.exists(os.path.join(PKG, old)):
            os.remove(os.path.join(PKG, old))
    for name, text in LAUNCHERS.items():
        with open(os.path.join(PKG, name), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    readme = os.path.join(PKG, "使用說明.txt")
    with open(readme, encoding="utf-8-sig") as f:
        s = f.read()
    s = s.replace("2. Python 3.8 以上：https://www.python.org/downloads/\n   安裝時務必勾選「Add python.exe to PATH」\n",
                  "2. 不需要安裝 Python（已內附）\n")
    s = s.replace("   第一次執行會自動安裝需要的套件（需要網路，約 1～3 分鐘）\n", "")
    with open(readme, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(s.replace("\r\n", "\n") + README_ADD)

    step("壓縮成 %s" % os.path.basename(OUT_ZIP))
    if os.path.exists(OUT_ZIP):
        os.remove(OUT_ZIP)
    n = 0
    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for d, _dirs, files in os.walk(PKG):
            for f in files:
                p = os.path.join(d, f)
                z.write(p, os.path.relpath(p, WORK))
                n += 1
    shutil.rmtree(WORK, ignore_errors=True)
    print("\n完成：%s\n共 %d 個檔案，%.1f MB" % (OUT_ZIP, n, os.path.getsize(OUT_ZIP) / 1048576))


if __name__ == "__main__":
    main()
