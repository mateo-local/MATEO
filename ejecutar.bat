@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" call instalar.bat
if not exist ".venv\Scripts\python.exe" exit /b 1

".venv\Scripts\python.exe" -m py_compile main.py
if errorlevel 1 (
  echo Hay un error de sintaxis en main.py.
  pause
  exit /b 1
)

rem Sin consola: pythonw.exe no abre ventana de cmd, así que al arrancar
rem MATEO solo aparece su ventana. Si falla al arrancar, el fallo queda
rem en el registro de fallos; para el informe técnico:
rem   ".venv\Scripts\python.exe" main.py --diagnostico
start "" ".venv\Scripts\pythonw.exe" main.py
