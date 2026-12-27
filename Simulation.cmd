@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creez d'abord l'environnement Python 3.12 comme indique dans README.md
  exit /b 1
)
".venv\Scripts\python.exe" main.py --simulation %*
exit /b %errorlevel%
