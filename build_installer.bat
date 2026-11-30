@echo off
setlocal
cd /d "%~dp0"
rem Allow a custom compiler path via the ISCC environment variable.
if defined ISCC if exist "%ISCC%" goto found
set "ISCC="
for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
if defined ISCC goto found
for %%V in (7 6) do (
    for %%D in ("%ProgramFiles%" "%ProgramFiles(x86)%" "%LOCALAPPDATA%\Programs" "%LOCALAPPDATA%") do (
        if exist "%%~D\Inno Setup %%V\ISCC.exe" (
            set "ISCC=%%~D\Inno Setup %%V\ISCC.exe"
            goto found
        )
    )
)
echo Inno Setup 7 or 6 not found. Set ISCC to the full compiler path.
exit /b 1

:found
echo Using "%ISCC%"
set "OUTPUT=%LOCALAPPDATA%\ImperxViewerBuild"
set "APPDIR="
if exist "%OUTPUT%\build_ready.txt" set /p APPDIR=<"%OUTPUT%\build_ready.txt"
if not defined APPDIR (
    echo No successful executable build. Run python build_exe.py first.
    exit /b 1
)
if not exist "%APPDIR%\ImperxViewer.exe" (
    echo Executable missing. Run python build_exe.py first.
    exit /b 1
)
if not exist "%OUTPUT%\installer" mkdir "%OUTPUT%\installer"
"%ISCC%" "/DAppSource=%APPDIR%" "/O%OUTPUT%\installer" ImperxViewer.iss
if errorlevel 1 exit /b 1
echo Installer built: "%OUTPUT%\installer\ImperxViewer_Setup.exe"
