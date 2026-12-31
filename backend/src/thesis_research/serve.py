"""Run the local Gradio server without opening a browser (desktop launcher owns that)."""

import os
import sys
import threading
import webbrowser

import uvicorn

from .workspace import (
    create_app,
    new_auth_token,
    remove_launch_page,
    write_launch_page,
)

PORT = 7860
# Both are supplied by the desktop launcher through the environment only.
PROBE_ENV = "THESIS_RESEARCH_UI_PROBE"  # Bearer for the readiness probe; never printed
LAUNCH_DIR_ENV = "THESIS_RESEARCH_UI_LAUNCH_DIR"  # private directory for the launch page


def main(open_browser: bool = False) -> None:
    probe = os.environ.pop(PROBE_ENV, "")
    bootstrap = new_auth_token()
    # The single-use link goes into an owner-only file: not argv, not the terminal.
    page = write_launch_page(
        f"http://127.0.0.1:{PORT}/?token={bootstrap}",
        os.environ.pop(LAUNCH_DIR_ENV, "") or None,
    )

    def forget() -> None:
        remove_launch_page(page)

    try:
        app = create_app(
            token=bootstrap,
            port=PORT,
            bearer=probe if len(probe) >= 32 else None,
            on_redeem=forget,
        )
        print(f"Open this file in your browser (works once): {page}", file=sys.stderr)
        if open_browser:
            threading.Timer(1, webbrowser.open, args=(page.as_uri(),)).start()
        uvicorn.run(
            app, host="127.0.0.1", port=PORT, log_config=None, access_log=False
        )
    finally:
        forget()


if __name__ == "__main__":
    main()
