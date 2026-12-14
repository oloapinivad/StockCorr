"""Crea dist/StockCorr-<data>.zip da dare a chiunque: solo il codice, mai i dati personali.

    python tools/make_package.py

Funziona per elenco bianco: entra solo ciò che è scritto qui sotto, quindi config.yaml, portfolio.yaml, cronologia,
cache, esg.yaml e .venv non possono finire nel pacchetto per errore.
"""
from __future__ import annotations

import datetime as dt
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["app.py", "README.md", "LICENSE", "AUDIT.md", "CLAUDE.md", "config.example.yaml", "esg.example.yaml", "requirements.txt",
         "requirements-dev.txt", "pyproject.toml", "start.sh", "start.command", "start.bat", "Dockerfile",
         ".dockerignore", ".gitignore", ".streamlit/config.toml"]
DIRS = ["corrtool", "ui", "tests", "tools"]
EXEC = {"start.sh", "start.command"}


def main() -> Path:
    out = ROOT / "dist" / f"StockCorr-{dt.date.today():%Y%m%d}.zip"
    out.parent.mkdir(exist_ok=True)
    names = [f for f in FILES if (ROOT / f).exists()]
    for d in DIRS:
        names += [str(p.relative_to(ROOT)) for p in sorted((ROOT / d).rglob("*"))
                  if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            info = zipfile.ZipInfo.from_file(ROOT / n, f"StockCorr/{n}")
            info.compress_type = zipfile.ZIP_DEFLATED
            if n in EXEC:
                info.external_attr = 0o755 << 16
            z.writestr(info, (ROOT / n).read_bytes())
    print(f"{out}  ({len(names)} file)")
    return out


if __name__ == "__main__":
    main()
