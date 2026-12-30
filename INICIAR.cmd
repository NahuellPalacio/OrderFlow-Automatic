@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto conpy
python -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto normal
echo Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/
echo Despues volve a abrir INICIAR.cmd.
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir INICIAR.cmd.
goto fin
:conpy
py -3 -B iniciar.py
goto fin
:normal
python -B iniciar.py
:fin
echo.
pause
endlocal
