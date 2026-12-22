@echo off
chcp 65001 >nul
setlocal

rem ---------------------------------------------------------------------
rem  Copia el plugin de MATEO a la carpeta de plugins de Roblox Studio.
rem  No necesita permisos de administrador: es la carpeta del usuario.
rem ---------------------------------------------------------------------

set "DESTINO=%LOCALAPPDATA%\Roblox\Plugins"

echo.
echo  MATEO para Roblox Studio
echo  ------------------------
echo.

if not exist "%DESTINO%" (
    echo  No existe la carpeta de plugins. La creo:
    echo  %DESTINO%
    mkdir "%DESTINO%" 2>nul
)

if not exist "%DESTINO%" (
    echo.
    echo  ERROR: no se pudo crear la carpeta.
    echo  Abre Roblox Studio una vez y vuelve a ejecutar esto.
    echo.
    pause
    exit /b 1
)

copy /Y "%~dp0MATEO.plugin.lua" "%DESTINO%\MATEO.plugin.lua" >nul

if errorlevel 1 (
    echo.
    echo  ERROR: no se pudo copiar el plugin.
    echo.
    pause
    exit /b 1
)

echo  Instalado en:
echo  %DESTINO%\MATEO.plugin.lua
echo.
echo  Ahora:
echo   1. Abre MATEO y activa Ajustes - API local - Publicar la API.
echo   2. Abre Roblox Studio.
echo   3. Game Settings - Security - Allow HTTP Requests.
echo   4. Pestana Plugins - boton MATEO.
echo.
pause
