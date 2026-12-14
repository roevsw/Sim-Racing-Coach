@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto noenv
if "%~1"=="" goto usage
echo [Sim Coach] replaying %~1 at 4x - the browser opens; Ctrl+C here stops it.
".venv\Scripts\python.exe" -m core.serve --replay "%~1" --speed 4
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo [Sim Coach] The replay stopped with an error. The text above says why.
pause
exit /b 1
:usage
echo Usage: drag a session folder onto this file to replay it at 4x
echo        replay.bat sessions\^<session folder^>
echo.
pause
exit /b 2
:noenv
echo [Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.
echo.
pause
exit /b 1
