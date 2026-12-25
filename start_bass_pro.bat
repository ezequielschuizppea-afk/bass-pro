@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "frontend\dist\index.html" (
  pushd frontend || exit /b 1
  call npm.cmd run build
  if errorlevel 1 goto failed
  popd
)
set "PYTHON=D:\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
if /i "%~1"=="--no-browser" (
  "%PYTHON%" run.py
) else (
  "%PYTHON%" run.py --open
)
if errorlevel 1 goto failed
exit /b 0
:failed
echo Bass Pro could not start. Check the error above.
pause
exit /b 1
