@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
if not exist "panel\monitor.py" goto ruta
title AscentLab - Panel local de solo lectura
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PANEL_PY=.venv-panel\Scripts\python.exe"
if exist "%PANEL_PY%" goto comprobar
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 set "BASE_PY=py -3"
if defined BASE_PY goto preguntar
python -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 set "BASE_PY=python"
if defined BASE_PY goto preguntar
echo Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/
echo Despues volve a abrir ABRIR-PANEL.cmd.
goto fin
:preguntar
echo.
echo PRIMERA VEZ. El panel usa FastAPI y Uvicorn en una carpeta propia, .venv-panel.
echo No toca el entorno del piloto. Hace falta internet solo para esta instalacion.
set "RESP="
set /p "RESP=Para preparar el panel escribi SI > "
if /i not "%RESP%"=="SI" goto cancelado
if exist "%PANEL_PY%" goto instalar
%BASE_PY% -m venv .venv-panel
if errorlevel 1 goto fallo
:instalar
"%PANEL_PY%" -m pip --isolated install --disable-pip-version-check --only-binary=:all: -r panel\requirements.txt
if errorlevel 1 goto fallo
set "INSTALADO=1"
:comprobar
"%PANEL_PY%" -c "import fastapi, uvicorn" >nul 2>&1
if not errorlevel 1 goto abrir
if defined INSTALADO goto fallo
set "BASE_PY=reparar"
goto preguntar
:abrir
"%PANEL_PY%" -B panel\monitor.py --abrir %*
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir ABRIR-PANEL.cmd.
goto fin
:cancelado
echo Cancelado. No se instalo nada.
goto fin
:fallo
echo No se pudo preparar el panel. Revisa Python, internet y permisos de la carpeta.
echo El piloto no depende del panel y sigue funcionando.
:fin
echo.
pause
endlocal
