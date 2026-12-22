@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python en el PATH.
  echo Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/
  echo y marca la casilla "Add python.exe to PATH" durante la instalacion.
  pause
  exit /b 1
)

echo Creando el entorno virtual .venv ...
python -m venv .venv
if errorlevel 1 (echo No se pudo crear el entorno virtual. & pause & exit /b 1)

echo Actualizando pip...
".venv\Scripts\python.exe" -m pip install --upgrade pip

echo Instalando dependencias...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (echo Fallo la instalacion de dependencias. & pause & exit /b 1)

echo.
echo Comprobando que todo carga correctamente...
".venv\Scripts\python.exe" main.py --selftest

echo.
echo Listo. Abre MATEO con ejecutar.bat
pause
