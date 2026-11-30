@echo off
cd /d "%~dp0"
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo Inno Setup 6 not found. Install it from https://jrsoftware.org/isdl.php
    exit /b 1
)
if not exist "dist\ImperxViewer\ImperxViewer.exe" (
    echo Run build_exe.bat first.
    exit /b 1
)
"%ISCC%" ImperxViewer.iss
if errorlevel 1 exit /b 1
echo Installer built: installer\ImperxViewer_Setup.exe
