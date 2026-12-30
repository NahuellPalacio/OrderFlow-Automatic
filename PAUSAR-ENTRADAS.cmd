@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
if not exist "ejecucion\consola.py" goto ruta
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
title AscentLab - Pausar entradas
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
echo PAUSAR ENTRADAS: impide nuevas aperturas. Mantiene vigilancia y protecciones.
%AL_PY% -B -m ejecucion.consola --pausar
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir este archivo.
:fin
echo.
pause
endlocal
