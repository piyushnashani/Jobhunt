@echo off
setlocal
cd /d "%~dp0"
py -m jobhunt_assistant.cli run %*
if errorlevel 1 (
  echo.
  echo JobHunt Assistant stopped with an error.
  pause
)
