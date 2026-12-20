"""Local development server launcher for Flagged (`python run.py`)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def _venv_python() -> Path | None:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        candidate = ROOT / rel
        if candidate.is_file():
            return candidate
    return None


def main() -> None:
    venv_py = _venv_python()
    venv_root = (ROOT / ".venv").resolve()
    in_project_venv = os.path.normcase(str(Path(sys.prefix).resolve())) == os.path.normcase(str(venv_root))

    if venv_py is not None and not in_project_venv:
        try:
            raise SystemExit(subprocess.call([str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]]))
        except KeyboardInterrupt:
            raise SystemExit(0)

    import uvicorn
    from app.config import settings

    uvicorn.run(
        "app.main:app",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=settings.app_port,
        reload=True,
    )


if __name__ == "__main__":
    main()
