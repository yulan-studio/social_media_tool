"""Set up or launch the Windows companion without PowerShell scripts."""

import argparse
import ctypes
import json
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / "video-web-settings.json"
PYTHON = ROOT / ".video-venv" / "Scripts" / "python.exe"


def documents():
    # Resolve the Windows Documents known folder, including OneDrive redirects.
    identifier = (ctypes.c_ubyte * 16).from_buffer_copy(
        UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le
    )
    address = ctypes.c_void_p()
    result = ctypes.windll.shell32.SHGetKnownFolderPath(
        ctypes.byref(identifier), 0, None, ctypes.byref(address)
    )
    if result != 0:
        return Path.home() / "Documents"
    try:
        return Path(ctypes.wstring_at(address))
    finally:
        ctypes.windll.ole32.CoTaskMemFree(address)


def setup():
    if not shutil.which("uv"):
        raise ValueError("请先安装 uv，再打开新的命令窗口。")
    defaults = read_settings() if SETTINGS.is_file() else {}
    default_site = defaults.get("origin", "")
    raw = input(f"网站来源，例如 https://edit.example.com [{default_site}]：").strip()
    site = urlsplit(raw or default_site)
    local_preview = (site.scheme, site.netloc) == ("http", "127.0.0.1:8000")
    if (not site.hostname or site.username or site.password or site.query or site.fragment
            or site.path not in ("", "/") or (site.scheme != "https" and not local_preview)):
        raise ValueError("请输入网站来源，例如 https://edit.example.com。")
    port = site.port
    host = f"[{site.hostname}]" if ":" in site.hostname else site.hostname
    origin = f"{site.scheme}://{host}"
    if port is not None and (site.scheme, port) != ("https", 443):
        origin += f":{port}"
    default_folder = defaults.get("output") or documents() / "ClassLift Edits"
    folder = Path(input(f"输出文件夹 [{default_folder}]：").strip().strip('"') or default_folder)
    if not folder.is_absolute():
        raise ValueError("请输入 Windows 文件夹的完整路径。")
    folder.mkdir(parents=True, exist_ok=True)
    if not PYTHON.is_file():
        subprocess.run(["uv", "venv", ".video-venv", "--python", "3.12",
                        "--no-python-downloads"], cwd=ROOT, check=True)
    subprocess.run(["uv", "pip", "install", "--link-mode", "copy", "--python",
                    str(PYTHON), "faster-whisper==1.2.1"], cwd=ROOT, check=True)
    subprocess.run([str(PYTHON), "-c",
                    "from faster_whisper.utils import download_model; "
                    "download_model('base', cache_dir='.video-models')"], cwd=ROOT, check=True)
    SETTINGS.write_text(json.dumps({"origin": origin, "output": str(folder)},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("设置完成。请运行 start-video-web.cmd。")


def read_settings():
    return json.loads(SETTINGS.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description="设置或启动 ClassLift 本机剪辑服务")
    parser.add_argument("action", choices=("setup", "start"))
    action = parser.parse_args().action
    for command in ("ffmpeg", "ffprobe"):
        if not shutil.which(command):
            raise ValueError("请安装 FFmpeg（包含 ffprobe），再打开新的命令窗口。")
    if action == "setup":
        setup()
        return 0
    if not SETTINGS.is_file() or not PYTHON.is_file():
        raise ValueError("请先运行 setup-video-web.cmd。")
    config = read_settings()
    return subprocess.call([str(PYTHON), str(ROOT / "video_web_service.py"),
                            "--origin", config["origin"], "--output", config["output"]], cwd=ROOT)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, KeyError, EOFError, subprocess.CalledProcessError) as error:
        print(f"操作失败：{error}", file=sys.stderr)
        sys.exit(1)
