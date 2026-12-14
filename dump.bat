@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto noenv
set "OUT=%~1"
if "%OUT%"=="" set "OUT=shm_dump_ams2.bin"
".venv\Scripts\python.exe" -m ingest.dump_shm "%OUT%" --seconds 5
if errorlevel 1 goto failed
echo.
pause
exit /b 0
:failed
echo.
echo [Sim Coach] The capture failed. The text above says why.
pause
exit /b 1
:noenv
echo [Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.
echo.
pause
exit /b 1
