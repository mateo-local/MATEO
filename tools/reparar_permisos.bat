@echo off
REM ---------------------------------------------------------------------------
REM Repara la etiqueta de integridad de la carpeta de MATEO.
REM
REM Sintoma: al abrir MATEO sale
REM   sqlite3.OperationalError: unable to open database file
REM o el mensaje "La carpeta de datos existe, pero este proceso no puede
REM escribir en ella", aunque %LOCALAPPDATA%\MATEO exista.
REM
REM Causa: la carpeta se creó dentro de una ubicación marcada como "integridad
REM baja" (sandbox, entorno de pruebas, algunas herramientas de descarga). Los
REM .exe creados ahí heredan esa etiqueta y Windows les prohíbe escribir en
REM %LOCALAPPDATA%. Este script devuelve la carpeta y todo su contenido a
REM integridad Media. No borra ni mueve ningún archivo.
REM ---------------------------------------------------------------------------
setlocal
set "RAIZ=%~dp0.."

echo Carpeta: %RAIZ%
echo.

icacls "%RAIZ%" /setintegritylevel (OI)(CI)M /T /C /Q >nul 2>&1
if errorlevel 1 (
  echo No se pudo cambiar la etiqueta.
  echo Abre una consola como administrador y ejecuta:
  echo   icacls "%RAIZ%" /setintegritylevel "(OI)(CI)M" /T
  pause
  exit /b 1
)

echo Etiqueta corregida. Ya puedes abrir ejecutar.bat.
pause
exit /b 0
