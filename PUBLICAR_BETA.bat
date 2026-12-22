@echo off
setlocal EnableExtensions
cd /d "%~dp0"

for /f "delims=" %%v in (VERSION) do set MATEO_VERSION=%%v
set RELEASE_DIR=release
set PORTABLE=%RELEASE_DIR%\MATEO-%MATEO_VERSION%-beta-portable.zip

if not defined MATEO_VERSION (
  echo No se pudo leer VERSION.
  pause
  exit /b 1
)

echo ================================================
echo   MATEO %MATEO_VERSION% - PUBLICAR BETA
echo ================================================
echo.
echo Este proceso ejecutara las pruebas y creara un ZIP portable.
echo.

call build_windows.bat
if errorlevel 1 (
  echo.
  echo ERROR: la compilacion no termino correctamente.
  pause
  exit /b 1
)

if not exist "dist\MATEO\MATEO.exe" (
  echo.
  echo ERROR: no se encontro dist\MATEO\MATEO.exe
  pause
  exit /b 1
)

if exist "%RELEASE_DIR%" rmdir /s /q "%RELEASE_DIR%"
mkdir "%RELEASE_DIR%"

echo.
echo Creando paquete portable...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\MATEO\*' -DestinationPath '%PORTABLE%' -Force"
if errorlevel 1 (
  echo ERROR: no se pudo crear el ZIP portable.
  pause
  exit /b 1
)

certutil -hashfile "%PORTABLE%" SHA256 > "%PORTABLE%.sha256"
copy /y "BETA_README.md" "%RELEASE_DIR%\BETA_README.md" >nul
copy /y "CHANGELOG.md" "%RELEASE_DIR%\CHANGELOG.md" >nul

echo.
echo ================================================
echo   BETA LISTA
 echo ================================================
echo.
echo Archivo: %PORTABLE%
echo Hash:    %PORTABLE%.sha256
echo.
echo Comparte esos dos archivos con tus testers.
echo.
start "" "%RELEASE_DIR%"
pause
exit /b 0
