@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
if not exist "ejecucion\consola.py" goto ruta
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
title AscentLab - Volver a LOCAL
set "AL_PY="
if exist ".venv\Scripts\python.exe" set "AL_PY=.venv\Scripts\python.exe"
if defined AL_PY goto listo
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 set "AL_PY=py -3"
if defined AL_PY goto listo
python -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 set "AL_PY=python"
if defined AL_PY goto listo
echo Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/
goto fin
:listo
%AL_PY% -B -m ejecucion.consola --volver-a-local
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir este archivo.
:fin
echo.
pause
endlocal
