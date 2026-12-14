@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Sim Coach - SimHub plugin build
echo.
echo   Sim Coach SimHub plugins - build
echo   ================================
echo.

rem --- 1. the .NET Framework 4.8 reference assemblies. Without them MSBuild stops with MSB3644,
rem        which is exactly what this rig saw before the Developer Pack was installed.
set "REF48=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.8"
if not exist "%REF48%" goto noref48
if not exist "%REF48%\PresentationFramework.dll" echo   Note: no WPF reference assemblies in "%REF48%"; the overlay page will not build.
if not exist "%REF48%\System.Web.Extensions.dll" echo   Note: no System.Web.Extensions.dll in "%REF48%"; the overlay cannot read Sim Coach's answer.

rem --- 2. SimHub itself: the compile needs its DLLs, and the install path tells us where they are.
if "%SIMHUB_INSTALL_PATH%"=="" goto nosimhub
if not exist "%SIMHUB_INSTALL_PATH%\SimHub.Plugins.dll" goto nodll
echo   SimHub:  %SIMHUB_INSTALL_PATH%

rem --- 3. MSBuild: the documented path first, then vswhere for any other install.
set "MSBUILD=%ProgramFiles(x86)%\Microsoft Visual Studio\2019\Community\MSBuild\Current\Bin\MSBuild.exe"
if exist "%MSBUILD%" goto havemsbuild
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto nomsbuild
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.Component.MSBuild -find MSBuild\**\Bin\MSBuild.exe`) do set "MSBUILD=%%i"
if not exist "%MSBUILD%" goto nomsbuild
:havemsbuild
echo   MSBuild: %MSBUILD%
echo.

rem --- 4. build both plugins. The bridge records the drive and is built exactly as before; the
rem        overlay adds the Sim Coach page in SimHub's left menu and the values an overlay binds to.
rem        /p:PostBuildEvent= is deliberate: SimHub's own sample XCOPYs the DLL into the program
rem        folder, and a plugin must not install itself behind the driver's back.
for %%P in (SimCoachBridge.csproj SimCoachOverlay.csproj) do (
  echo   Building %%P
  "%MSBUILD%" "%%P" /p:Configuration=Release /p:PostBuildEvent= /v:minimal /nologo
  if errorlevel 1 goto buildfail
  if not exist "%~dp0bin\Release\%%~nP.dll" goto buildfail
  echo   Built: %~dp0bin\Release\%%~nP.dll
)

echo.
echo   Built both:
echo     %~dp0bin\Release\SimCoachBridge.dll    records the drive
echo     %~dp0bin\Release\SimCoachOverlay.dll   the Sim Coach page and the overlay values
echo.
echo   To install them by hand:
echo     1. close SimHub completely
echo     2. copy both DLLs into "%SIMHUB_INSTALL_PATH%"
echo     3. start SimHub, click "Add/remove features" and switch on
echo        "Sim Coach bridge" and "Sim Coach overlay"
echo     4. start Sim Coach FIRST, then SimHub, then the game
echo.
set /p "ANSWER=Copy both now? SimHub must be closed. [y/N] "
if /i not "%ANSWER%"=="y" goto done
if exist "%SIMHUB_INSTALL_PATH%\SimCoachBridge.dll" echo   Replacing the two DLLs that are already there.
copy /y "%~dp0bin\Release\SimCoachBridge.dll" "%SIMHUB_INSTALL_PATH%" >nul
if errorlevel 1 goto copyfail
copy /y "%~dp0bin\Release\SimCoachOverlay.dll" "%SIMHUB_INSTALL_PATH%" >nul
if errorlevel 1 goto copyfail
echo   Copied both. Start SimHub and switch the two plugins on.
goto done

:noref48
echo   The .NET Framework 4.8 target pack is missing.
echo   MSBuild would stop with: MSB3644, reference assemblies for v4.8 not found.
echo.
echo   Install it with one of:
echo     winget install Microsoft.DotNet.Framework.DeveloperPack_4
echo     https://dotnet.microsoft.com/download/dotnet-framework/net48
echo   Then run build.bat again.
pause
exit /b 1

:nosimhub
echo   SIMHUB_INSTALL_PATH is not set. Start SimHub once, or set it:
echo     setx SIMHUB_INSTALL_PATH "C:\Program Files (x86)\SimHub"
pause
exit /b 1

:nodll
echo   SimHub.Plugins.dll was not found in "%SIMHUB_INSTALL_PATH%".
echo   Is that the folder with SimHubWPF.exe in it?
pause
exit /b 1

:nomsbuild
echo   MSBuild was not found. Install Visual Studio with "Desktop development with .NET",
echo   or run this from a Developer Command Prompt where "msbuild" is on the path.
pause
exit /b 1

:buildfail
echo.
echo   Build failed. The MSBuild output above is the reason; if it mentions MSB3644, install
echo   the .NET Framework 4.8 Developer Pack: winget install Microsoft.DotNet.Framework.DeveloperPack_4
pause
exit /b 1

:copyfail
echo   Copy failed - usually administrator rights on Program Files.
echo   Copy "%~dp0bin\Release\SimCoachBridge.dll" and "%~dp0bin\Release\SimCoachOverlay.dll"
echo   into "%SIMHUB_INSTALL_PATH%" by hand, as administrator.
pause
exit /b 1

:done
echo.
pause
exit /b 0
