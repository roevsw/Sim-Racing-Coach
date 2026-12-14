@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Sim Coach - install the dashboards

echo.
echo   Sim Coach overlays - install
echo   ============================
echo.
echo   SimHub reads its dashboards from a folder of its own, one folder per dashboard:
echo     DashTemplates, a folder named after each dashboard, holding its .djson file, that
echo     file's .metadata and its two pictures.
echo   Dash Studio has no import for a .djson file, so this copies the shipped files to the
echo   place SimHub looks in. Close SimHub first: it reads that folder when it starts.
echo.

rem --- 1. SimHub itself. The same variable the build uses; DashTemplates sits next to SimHubWPF.exe.
if "%SIMHUB_INSTALL_PATH%"=="" goto nosimhub
if not exist "%SIMHUB_INSTALL_PATH%\SimHubWPF.exe" goto noexe
set "TEMPLATES=%SIMHUB_INSTALL_PATH%\DashTemplates"
if not exist "%TEMPLATES%" goto notemplates
echo   SimHub:      %SIMHUB_INSTALL_PATH%
echo   Dashboards:  %TEMPLATES%
echo.
echo   These will be copied:
for %%D in ("%~dp0overlay\*.djson") do (
  echo     %%~nD
)
echo.
set /p "ANSWER=Copy them now? [y/N] "
if /i not "%ANSWER%"=="y" goto cancelled
echo.

rem --- 2. every shipped dashboard goes into its own folder, with the metadata SimHub lists it by and
rem        the pictures it shows in the list. The folder is the file name without .djson: that is the
rem        rule SimHub's own dashboards follow in the same folder.
set "COUNT=0"
for %%D in ("%~dp0overlay\*.djson") do (
  call :one "%%~dpnxD"
  if errorlevel 1 goto copyfail
  set /a COUNT+=1 >nul
)
echo.
echo   Copied %COUNT% dashboard(s). Start SimHub and open Dash Studio: each one is
echo   listed by the name in its metadata, in its own folder, with its own picture.
goto done

:one
set "SOURCE=%~1"
set "NAME=%~n1"
set "FOLDER=%TEMPLATES%\%NAME%"
if not exist "%FOLDER%" mkdir "%FOLDER%"
if errorlevel 1 exit /b 1
copy /y "%SOURCE%" "%FOLDER%" >nul
if errorlevel 1 exit /b 1
if exist "%SOURCE%.metadata" copy /y "%SOURCE%.metadata" "%FOLDER%" >nul
if errorlevel 1 exit /b 1
if exist "%SOURCE%.png" copy /y "%SOURCE%.png" "%FOLDER%" >nul
if errorlevel 1 exit /b 1
if exist "%SOURCE%.00.png" copy /y "%SOURCE%.00.png" "%FOLDER%" >nul
if errorlevel 1 exit /b 1
echo   %NAME%
exit /b 0

:nosimhub
echo   SIMHUB_INSTALL_PATH is not set, so the SimHub folder is not known.
echo   Start SimHub once, or set it:
echo     setx SIMHUB_INSTALL_PATH "C:\Program Files (x86)\SimHub"
pause
exit /b 1

:noexe
echo   SimHubWPF.exe was not found in "%SIMHUB_INSTALL_PATH%".
echo   Is that the folder SimHub is installed in?
pause
exit /b 1

:notemplates
echo   There is no DashTemplates folder in "%SIMHUB_INSTALL_PATH%".
echo   Start SimHub once, open Dash Studio, then try again.
pause
exit /b 1

:copyfail
echo.
echo   Copy failed - usually administrator rights on Program Files.
echo   Copy the files in "%~dp0overlay" into their own folders under
echo     "%TEMPLATES%"
echo   by hand, as administrator, giving each file the name it has here.
pause
exit /b 1

:cancelled
echo.
echo   Nothing was copied.
pause
exit /b 0

:done
echo.
pause
exit /b 0
