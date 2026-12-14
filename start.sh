#!/usr/bin/env bash
# Avvio di StockCorr su macOS e Linux. Al primo avvio crea l'ambiente (.venv) e installa le dipendenze.
set -e
cd "$(dirname "$0")"

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Serve Python 3.10 o superiore. Scaricalo da https://www.python.org/downloads/ e rilancia questo script."
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Primo avvio: creo l'ambiente in .venv (ci vuole qualche minuto)..."
  "$PY" -m venv .venv
fi
# reinstalla solo se requirements.txt è cambiato
STAMP=".venv/.requirements.stamp"
SUM=$(cksum < requirements.txt)
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$SUM" ]; then
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
  echo "$SUM" > "$STAMP"
fi

export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
echo "StockCorr si apre nel browser su http://localhost:8501  (Ctrl+C per chiudere)"
exec .venv/bin/python -m streamlit run app.py "$@"
