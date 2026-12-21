@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if errorlevel 1 goto fallback
py -3 -E -s -B -m naukri.demo
if errorlevel 1 goto fail
goto done
:fallback
python -E -s -B -m naukri.demo
if errorlevel 1 goto fail
:done
start "" "%CD%\demo-reports\daily.html"
exit /b 0
:fail
echo The offline demo requires Python 3.11 or newer.
pause
exit /b 1
