@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "PY_DIR=%CD%\.python"
set "PY_EXE=%PY_DIR%\python.exe"
set "INSTALLER=%TEMP%\python-3.12.8-amd64.exe"
set "PY_URL=https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe"

if not exist "%PY_EXE%" (
  echo [INFO] Python not found locally. Downloading portable local install...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -Uri '%PY_URL%' -OutFile '%INSTALLER%'"
  if errorlevel 1 goto :fail_download

  echo [INFO] Installing Python to %PY_DIR% ...
  "%INSTALLER%" /quiet InstallAllUsers=0 TargetDir="%PY_DIR%" Include_pip=1 Include_test=0 Include_launcher=0 AssociateFiles=0 Shortcuts=0 PrependPath=0
  if errorlevel 1 goto :fail_install
)

if not exist "%PY_EXE%" (
  echo [ERROR] Local Python install was not found after installation.
  goto :fail
)

echo [INFO] Local Python ready: %PY_EXE%
call "%~dp0build.bat"
exit /b %errorlevel%

:fail_download
echo.
echo [ERROR] Failed to download Python installer.
echo Check your internet connection or download Python manually.
goto :fail

:fail_install
echo.
echo [ERROR] Failed to install local Python.
echo You can install Python manually and then run build.bat.
goto :fail

:fail
pause
exit /b 1
