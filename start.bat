@echo off
rem Avvio di StockCorr su Windows. Al primo avvio crea l'ambiente (.venv) e installa le dipendenze.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>nul
if errorlevel 1 (
  echo Serve Python 3.10 o superiore: https://www.python.org/downloads/  ^(spunta "Add Python to PATH"^)
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Primo avvio: creo l'ambiente in .venv ^(ci vuole qualche minuto^)...
  %PY% -m venv .venv
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip
  .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
)
set STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
echo StockCorr si apre nel browser su http://localhost:8501  ^(Ctrl+C per chiudere^)
.venv\Scripts\python.exe -m streamlit run app.py %*
