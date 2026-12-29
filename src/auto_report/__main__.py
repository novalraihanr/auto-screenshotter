"""CLI entrypoint to launch the Auto Report Screenshotter Web UI."""

from __future__ import annotations

import uvicorn


def main() -> None:
    uvicorn.run("auto_report.web.app:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    main()
