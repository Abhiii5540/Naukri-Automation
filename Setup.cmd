@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if errorlevel 1 goto fallback
py -3 -m venv .venv
if errorlevel 1 goto fail
goto install
:fallback
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.11 or later from python.org, then reopen Setup.cmd.
  goto fail
)
python -m venv .venv
if errorlevel 1 goto fail
:install
set "PY=.venv\Scripts\python.exe"
"%PY%" -E -s -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
"%PY%" -E -s -B -m naukri.setup %*
if errorlevel 1 goto fail
pause
exit /b 0
:fail
echo Setup did not finish. No scheduled task was created.
pause
exit /b 1
