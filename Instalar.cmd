@echo off
rem Instalador de MD-Time para Windows: se abre con doble clic. Solo ASCII.
rem Usa Bypass solo para este proceso; no cambia la politica de ejecucion del equipo.
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\Instalar.ps1"
set CODIGO=%ERRORLEVEL%
if not "%CODIGO%"=="0" (
  echo.
  echo MD-Time no se pudo preparar. Lee el mensaje de arriba.
  pause
)
endlocal & exit /b %CODIGO%
