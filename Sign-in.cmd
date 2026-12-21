@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Run Setup.cmd first.
  goto fail
)
"%PY%" -E -s -B -m naukri check
if errorlevel 1 goto fail
if /I "%~1"=="renew" goto login
if exist "private\session.json" goto preview
:login
"%PY%" -E -s -B -m naukri login
if errorlevel 1 goto fail
:preview
echo Checking matches. No upload or application will be made.
"%PY%" -E -s -B -m naukri preview
if errorlevel 1 goto fail
echo Review Reports\preview.html before you schedule any applications.
pause
exit /b 0
:fail
echo Stopped. Check the message above. If a saved login expired, run Renew-login.cmd.
pause
exit /b 1
