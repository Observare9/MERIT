@echo off
setlocal
cd /d "%~dp0"
set "CSC=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:winexe /optimize+ /win32icon:web\merit.ico /reference:Microsoft.CSharp.dll /reference:System.Windows.Forms.dll /out:MERIT.exe MeritWindow.cs
if errorlevel 1 goto failed
start "" /wait MERIT.exe --install-only
if not "%errorlevel%"=="0" goto failed
start "" MERIT.exe
exit /b 0
:failed
echo Could not build MERIT or add its desktop shortcut. Check Python and Desktop permissions.
pause
exit /b 1
