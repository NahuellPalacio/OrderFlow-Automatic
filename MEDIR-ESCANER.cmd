@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
if not exist "medir_latencia.py" goto ruta
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
echo Medicion simulada del escaner. Sin red, sin credenciales y sin consultas a Codex.
echo Tarda alrededor de un minuto.
echo.
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto conpy
python -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto normal
echo Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir MEDIR-ESCANER.cmd.
goto fin
:conpy
py -3 -B medir_latencia.py %*
goto fin
:normal
python -B medir_latencia.py %*
:fin
echo.
pause
endlocal
