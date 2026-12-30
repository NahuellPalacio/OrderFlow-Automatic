@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto ruta
if not exist "ejecucion\consola.py" goto ruta
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
title AscentLab - Prueba de integracion de Sandbox
if exist ".venv\Scripts\python.exe" goto listo
echo La prueba de Sandbox usa el entorno .venv del piloto (websockets 16.0).
echo Abri INICIAR.cmd y elegi 1 una vez para prepararlo. Despues volve a abrir este archivo.
goto fin
:listo
echo PRUEBA DE SANDBOX. Deshabilitada por defecto: se activa en ejecucion.json.
echo Abre UNA posicion de prueba protegida en la cuenta de sandbox elegida y la cierra.
echo Pide la clave fp_test_ con entrada oculta y una confirmacion escrita antes de enviar.
echo.
".venv\Scripts\python.exe" -B -m ejecucion.prueba_sandbox
goto fin
:ruta
echo Extrae todo el ZIP a una carpeta local y volve a abrir este archivo.
:fin
echo.
pause
endlocal
