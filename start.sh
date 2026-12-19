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
# Utenti: ./start.sh            → si apre sull'ultimo utente usato; il selettore in cima alla pagina cambia utente (un utente = una cartella in profili/)
#         ./start.sh anna  → si apre direttamente su quell'utente
PORT=8501
if [ -n "$1" ] && [ "${1#-}" = "$1" ]; then
  PROFILE="$1"; shift
  if [ ! -d "profili/$PROFILE" ]; then
    echo "Utente «$PROFILE» non trovato. Crealo con:  .venv/bin/python tools/new_profile.py $PROFILE <file.xls>"
    exit 1
  fi
  export STOCKCORR_HOME="$PWD/profili/$PROFILE"
fi
# se la porta è occupata (es. un'istanza già aperta) si usa la prima libera successiva
while lsof -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 && [ "$PORT" -lt 8520 ]; do PORT=$((PORT + 1)); done
echo "StockCorr si apre nel browser su http://localhost:$PORT  (Ctrl+C per chiudere)"
exec .venv/bin/python -m streamlit run app.py --server.port "$PORT" "$@"
