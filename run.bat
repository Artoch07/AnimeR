@echo off
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv || goto :err
  .venv\Scripts\pip install -r requirements.txt || goto :err
)
start "" .venv\Scripts\pythonw.exe app.py
exit /b
:err
echo Error instalando. Comprueba que Python esta instalado.
pause
