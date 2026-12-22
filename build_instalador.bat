@echo off
REM MATEO — construye el instalador normal de Windows (MATEO-Setup-<version>.exe)
REM Doble clic y listo. No necesitas saber nada de Python.
REM
REM Requisitos (una sola vez):
REM   1. Python 3.11 o superior instalado desde https://www.python.org/downloads/windows/
REM      con la casilla "Add python.exe to PATH" marcada.
REM   2. Inno Setup 6 o 7 instalado desde https://jrsoftware.org/isdl.php
REM      (durante su instalacion puedes marcar que anada ISCC al PATH; si no,
REM      este script lo busca en sus carpetas habituales).
REM
REM Lo que hace, en orden:
REM   1. Crea el entorno virtual e instala las dependencias (si falta).
REM   2. Corre la suite de pruebas: si algo falla, se cancela todo.
REM   3. Empaqueta la app con PyInstaller (MATEO.spec): el .exe ya NO incluye
REM      el codigo fuente legible; queda compilado dentro del ejecutable.
REM   4. Compila el instalador con Inno Setup (installer\MATEO.iss).
REM
REM El instalador queda en: installer\Output\MATEO-Setup-<version>.exe
REM
REM NOTA HONESTA: el .exe compilado dificulta muchisimo la copia casual
REM (ya no hay .py a la vista), pero el bytecode de Python se puede
REM descompilar con esfuerzo y herramientas. No es 100 % a prueba de robo:
REM ningun programa distribuido como .exe lo es sin proteccion adicional.
setlocal
cd /d "%~dp0"

for /f "delims=" %%v in (VERSION) do set MATEO_VERSION=%%v
echo MATEO %MATEO_VERSION% — construyendo el instalador...
echo.

REM --------------------------------------------------- revision de carpetas
REM Antes de compilar, avisamos si models\ o runtime\ tienen algo que no sea el
REM README de ejemplo: --add-data lo empaquetaria dentro del instalador sin
REM avisar y el paquete podria crecer varios GB.
call :check_clean models
call :check_clean runtime

if not exist ".venv\Scripts\python.exe" call instalar.bat
if not exist ".venv\Scripts\python.exe" (
  echo No se pudo crear el entorno virtual. Revisa instalar.bat
  pause
  exit /b 1
)

echo Instalando dependencias de desarrollo...
".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 (echo No se pudieron instalar las dependencias. & pause & exit /b 1)

echo.
echo Ejecutando las pruebas antes de empaquetar...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 (echo Hay pruebas que fallan: se cancela la compilacion. & pause & exit /b 1)

echo.
echo Empaquetando la aplicacion con PyInstaller...
if exist "MATEO.spec" (
  ".venv\Scripts\pyinstaller.exe" --noconfirm --clean MATEO.spec
) else (
  ".venv\Scripts\pyinstaller.exe" --noconfirm --clean --windowed --name MATEO ^
    --icon "installer\MATEO.ico" ^
    --collect-all PySide6 ^
    --add-data "ui\web;ui\web" ^
    --add-data "assets;assets" ^
    --add-data "runtime;runtime" ^
    --add-data "models;models" ^
    --add-data "VERSION;." ^
    main.py
)
if errorlevel 1 (echo La compilacion fallo. & pause & exit /b 1)

echo.
echo Comprobando que el ejecutable arranca...
if not exist "dist\MATEO\MATEO.exe" (
  echo No se genero dist\MATEO\MATEO.exe
  pause
  exit /b 1
)
"dist\MATEO\MATEO.exe" --version
if errorlevel 1 (echo El ejecutable no responde a --version. & pause & exit /b 1)
REM NOTA: con console=False (MATEO.spec) el .exe corre en modo ventana y
REM sys.stdout es None, asi que --version no imprime nada y su exit code
REM solo prueba que arranca, NO que sea la version correcta. Por eso la
REM version se comprueba leyendo el archivo VERSION empaquetado dentro
REM de dist\MATEO\_internal\VERSION y comparandolo con VERSION.
echo.
echo Comprobando que el ejecutable empaquetado es la version %MATEO_VERSION%...
if not exist "dist\MATEO\_internal\VERSION" (
  echo No se genero dist\MATEO\_internal\VERSION: el paquete esta incompleto.
  pause
  exit /b 1
)
set "VERSION_EMPAQUETADA="
for /f "delims=" %%v in (dist\MATEO\_internal\VERSION) do set "VERSION_EMPAQUETADA=%%v"
if not "%VERSION_EMPAQUETADA%"=="%MATEO_VERSION%" (
  echo La version empaquetada "%VERSION_EMPAQUETADA%" no coincide con VERSION "%MATEO_VERSION%".
  echo El paquete no corresponde a esta version: se cancela antes de compilar el instalador.
  pause
  exit /b 1
)
echo Version empaquetada correcta: %VERSION_EMPAQUETADA%

echo.
echo Buscando el compilador de Inno Setup (ISCC)...
set "ISCC="
where iscc >nul 2>nul
if not errorlevel 1 set "ISCC=iscc"
if not defined ISCC if exist "C:\Program Files\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo No se encontro ISCC.exe. Instala Inno Setup 6 o 7 desde
  echo https://jrsoftware.org/isdl.php y vuelve a ejecutar este script.
  pause
  exit /b 1
)

echo Compilando el instalador con Inno Setup...
"%ISCC%" "installer\MATEO.iss"
if errorlevel 1 (echo La compilacion del instalador fallo. & pause & exit /b 1)

echo.
echo Listo. El instalador esta en:
echo   installer\Output\MATEO-Setup-%MATEO_VERSION%.exe
echo.
echo Ese archivo es el que se comparte: doble clic, instalar, icono en el
echo escritorio y en el menu Inicio. Sin codigo fuente a la vista.
pause
exit /b 0

:check_clean
if not exist "%~1" exit /b 0
for /f "delims=" %%f in ('dir /b /a-d "%~1" 2^>nul ^| findstr /v /i "^README.txt$"') do (
  echo AVISO: %~1\%%f se empaquetara dentro del instalador.
)
for /d %%d in ("%~1\*") do echo AVISO: la subcarpeta %~1\%%d se empaquetara dentro del instalador.
exit /b 0
