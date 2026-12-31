"""Double-click entry point for the user's local research UI."""

from __future__ import annotations

import ctypes
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path


URL = "http://127.0.0.1:7860/"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PAGE_TITLE = "博士论文agent"


def server_state(probe: str = "") -> str:
    # The probe secret only unlocks this one readiness path, nothing else.
    request = urllib.request.Request(
        URL + "workspace/ready" if probe else URL,
        headers={"Authorization": "Bearer " + probe} if probe else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            if probe:
                ready = response.status == 200 and response.headers.get(
                    "X-Thesis-Research-UI"
                )
                return "ours" if ready else "occupied"
            page = response.read(120_000).decode("utf-8", errors="replace")
            return (
                "ours" if response.status == 200 and PAGE_TITLE in page else "occupied"
            )
    except urllib.error.HTTPError as error:
        # Our server answers 401 with this marker when no access token is sent.
        locked = error.code == 401 and error.headers.get("X-Thesis-Research-UI")
        return "ours" if locked else "occupied"
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return "down"


def alert(message: str) -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, message, PAGE_TITLE, 0x10)
    else:
        print(message, file=sys.stderr)


def main() -> int:
    state = server_state()
    if state == "occupied":
        alert("本机 7860 端口已被其他服务占用。请关闭占用该端口的程序后重试。")
        return 1
    if state == "ours":
        # Already running: its single-use link is spent and this launcher holds none
        # of its secrets, so it cannot mint a new one.
        alert(
            "研究系统已在运行。若浏览器提示需要访问链接，请先结束正在运行的研究系统"
            "（python -m thesis_research.serve），再重新双击启动以获得新的一次性入口。"
        )
        webbrowser.open(URL, new=2)
        return 0
    if state == "down":
        # The probe secret goes to the child by environment only. The child writes
        # its single-use link into an owner-only file in this private directory, so
        # the browser is given a file path and no secret ever appears in argv.
        probe = secrets.token_urlsafe(32)
        launch_dir = Path(tempfile.mkdtemp(prefix="thesis-research-ui-"))  # 0700
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "thesis_research.serve"],
                cwd=PROJECT_ROOT,
                env={
                    **os.environ,
                    "THESIS_RESEARCH_UI_PROBE": probe,
                    "THESIS_RESEARCH_UI_LAUNCH_DIR": str(launch_dir),
                },
                creationflags=subprocess.CREATE_NO_WINDOW
                if sys.platform == "win32"
                else 0,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError:
            alert(
                "无法启动研究系统。请检查 Python 虚拟环境是否仍在 D:\\RAGDev\\docling-py312。"
            )
            return 1
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = server_state(probe)
            if state == "ours":
                break
            if state == "occupied" or process.poll() is not None:
                alert(
                    "研究系统启动失败，或 7860 端口已被占用。请查看项目 README 中的命令行启动方法。"
                )
                return 1
            time.sleep(0.5)
        else:
            alert("研究系统启动超时。请查看项目 README 中的命令行启动方法。")
            return 1
    webbrowser.open((launch_dir / "open.html").as_uri(), new=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
