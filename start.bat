@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Sim Coach
set "RUN="
rem no parentheses in this expression: it is expanded inside a parenthesised block
set "CHECK=import sys;sys.exit(sys.version_info[0]*100+sys.version_info[1]!=312 or sys.maxsize<2**31)"

rem 0) an environment built by an earlier run, but only if it still runs 64-bit Python 3.12
if exist ".venv\Scripts\python.exe" call :venv
if not defined RUN call :findpython
if not defined RUN goto nopython

if not exist ".venv\Scripts\python.exe" (
    echo [Sim Coach] First run: creating the Python environment. This takes a few minutes.
    %RUN% -m venv .venv
    if errorlevel 1 goto venvfail
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
    if errorlevel 1 goto venvfail
)
set RUN=".venv\Scripts\python.exe"

rem LOCAL FIX L88: the exact versions the app was tested with, each file checked against its checksum
if not exist "requirements.lock" goto nolock
%RUN% -m pip install --disable-pip-version-check --quiet --require-hashes -r requirements.lock
if errorlevel 1 goto pipfail

%RUN% -m core.serve %*
if not errorlevel 1 exit /b 0
echo.
echo [Sim Coach] The app stopped with an error. Copy the text above when reporting it.
pause
exit /b 1

:venv
".venv\Scripts\python.exe" -c "%CHECK%" >nul 2>nul
if not errorlevel 1 (
    set RUN=".venv\Scripts\python.exe"
    goto :eof
)
echo [Sim Coach] The .venv folder cannot be used - wrong Python version, a 32-bit build,
echo              or Python has been moved. Rebuilding it.
rmdir /s /q .venv
goto :eof

:findpython
rem 1) the py launcher
call :which py
if defined W call :probe "%W%" -3.12
if not defined RUN if defined W call :probe "%W%" -3
rem 2) python on PATH, never the Microsoft Store placeholder
call :which python
if defined W call :probe "%W%"
if not defined RUN call :which python3
if defined W call :probe "%W%"
rem 3) the usual install locations
if not defined RUN if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" call :probe "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined RUN if exist "%ProgramFiles%\Python312\python.exe" call :probe "%ProgramFiles%\Python312\python.exe"
if not defined RUN if exist "C:\Python312\python.exe" call :probe "C:\Python312\python.exe"
goto :eof

:probe
%* -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set RUN=%*
goto :eof

:which
rem the first result of `where %1` that is not the Microsoft Store placeholder
set "W="
for /f "delims=" %%p in ('where %~1 2^>nul') do (
    echo "%%p" | findstr /i /c:"WindowsApps" >nul
    if errorlevel 1 if not defined W set "W=%%p"
)
goto :eof

:nopython
echo.
echo   Sim Coach needs a 64-bit Python 3.12 and could not find one.
echo.
echo   If a Microsoft Store window opened, that was the "python" placeholder,
echo   which is not Python. Install 3.12 from
echo     https://www.python.org/downloads/windows/
echo   choose the 64-bit installer, tick "Add python.exe to PATH", then run start.bat again.
echo.
pause
exit /b 1

:venvfail
echo [Sim Coach] Could not create the .venv folder. Is the project folder writable?
pause
exit /b 1

:nolock
echo [Sim Coach] requirements.lock is missing from this folder, so nothing was installed.
echo              It lists the exact package versions and their checksums; get it with the app.
pause
exit /b 1

:pipfail
echo [Sim Coach] Installing the requirements failed.
echo              Check the internet connection and run start.bat again.
echo              If pip said THESE PACKAGES DO NOT MATCH THE HASHES, a downloaded file was not the
echo              one the app was tested with, and pip refused it: nothing was installed.
echo              If you installed Python yourself, make sure it is the 64-bit build:
echo              numpy has no 32-bit Windows wheel.
pause
exit /b 1
