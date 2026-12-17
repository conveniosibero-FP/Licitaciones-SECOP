@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Preparando el aplicativo por primera vez...
  py -m venv .venv || goto error
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto error
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto error
exit /b
:error
echo.
echo No se pudo iniciar. Revisa el mensaje de arriba.
pause
