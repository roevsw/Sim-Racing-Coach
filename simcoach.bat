@echo off
rem Sim Coach's launcher for a command prompt. `start.bat` is fine at a normal prompt; it was
rem reported as "not recognized" once, and the v0.1.29 rig check traced that to the shell's
rem NoDefaultCurrentDirectoryInExePath=1, not to cmd's built-in START (B1 correction). This
rem name works in both cases; double-clicking start.bat stays the documented first-run path.
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0start.bat" %*
exit /b %errorlevel%
