@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto fail
if not exist "sessions\Voyager-exercice\session.json" (
    "%PY%" -m tools.voyager
    if errorlevel 1 goto fail
)
"%PY%" main.py --atelier "sessions\Voyager-exercice" %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Voir le guide dans docs\work\GUIDE_TEST.md
pause
exit /b 1
