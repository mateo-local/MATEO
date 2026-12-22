@echo off
setlocal
cd /d "%~dp0"

REM ---------------------------------------------------------------- version
for /f "delims=" %%v in (VERSION) do set MATEO_VERSION=%%v
echo Version detectada: %MATEO_VERSION%
echo Recuerda que installer\MATEO.iss debe declarar la misma version.
echo.

REM --------------------------------------------------- revision de carpetas
REM Antes de compilar, avisamos si models\ o runtime\ tienen algo que no sea el
REM README de ejemplo: --add-data lo empaquetaria dentro del instalador sin
REM avisar y el paquete podria crecer varios GB.
call :check_clean models
call :check_clean runtime

if not exist ".venv\Scripts\python.exe" call instalar.bat

echo Instalando dependencias de desarrollo...
".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 (echo No se pudieron instalar las dependencias. & pause & exit /b 1)

echo.
echo Ejecutando las pruebas antes de empaquetar...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 (echo Hay pruebas que fallan: se cancela la compilacion. & pause & exit /b 1)

echo.
echo Compilando el ejecutable...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --windowed --name MATEO ^
  --collect-all PySide6 --collect-all cryptography ^
  --add-data "ui\web;ui\web" ^
  --add-data "assets;assets" ^
  --add-data "runtime;runtime" ^
  --add-data "models;models" ^
  --add-data "VERSION;." ^
  main.py
if errorlevel 1 (echo La compilacion fallo. & pause & exit /b 1)

echo.
echo Comprobando que el ejecutable arranca...
if exist "dist\MATEO\MATEO.exe" (
  "dist\MATEO\MATEO.exe" --version
  if errorlevel 1 (echo El ejecutable no responde a --version. & pause & exit /b 1)
)

echo.
echo Listo. El ejecutable esta en dist\MATEO
echo Siguiente paso: abre installer\MATEO.iss con Inno Setup y compila el instalador.
pause
exit /b 0

:check_clean
if not exist "%~1" exit /b 0
for /f "delims=" %%f in ('dir /b /a-d "%~1" 2^>nul ^| findstr /v /i "^README.txt$"') do (
  echo AVISO: %~1\%%f se empaquetara dentro del instalador.
)
for /d %%d in ("%~1\*") do echo AVISO: la subcarpeta %~1\%%d se empaquetara dentro del instalador.
exit /b 0
