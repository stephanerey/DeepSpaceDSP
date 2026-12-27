@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto fail
echo Voyager 1 - Daniel Estevez - ATA 4g - 14 novembre 2020
echo Les extraits locaux deja prepares seront reutilises.
echo 1. Import court de 10 secondes   - 76,8 Mo si absent
echo 2. Exercice de 5 minutes        - 2,304 Go si absent
echo Q. Quitter sans telechargement
choice /C 12Q /N /M "Choisissez 1, 2 ou Q : "
if errorlevel 3 exit /b 0
if not errorlevel 1 exit /b 0
if errorlevel 2 (set "D=300") else (set "D=10")
if not defined D exit /b 0
set "DIR=sessions\Voyager-4g-%D%s"
if not exist "%DIR%\session.json" (
    "%PY%" -u -m tools.voyager --zenodo %D%
    if errorlevel 1 goto fail
)
if not exist "%DIR%-RHCP\session.json" goto fail
"%PY%" main.py --atelier "%DIR%"
if errorlevel 1 goto fail
exit /b 0
:fail
echo Import ou ouverture impossible. Voir docs\work\VOYAGER.md
pause
exit /b 1
