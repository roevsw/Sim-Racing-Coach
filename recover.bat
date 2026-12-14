@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto noenv
if "%~1"=="" goto usage
".venv\Scripts\python.exe" -m ingest.recover "%~1"
if errorlevel 1 goto failed
echo.
pause
exit /b 0
:failed
echo.
echo [Sim Coach] Recovery could not finish. The text above says why.
pause
exit /b 1
:usage
echo Usage: drag a session folder onto this file, or run
echo        recover.bat sessions\^<session folder^>
echo.
pause
exit /b 2
:noenv
echo [Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.
echo.
pause
exit /b 1
