@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "DIST_EXE=dist\FlameStoryRadioEditor.exe"
set "VENV_DIR=.venv"
set "PY_CMD="

call :find_python
if not defined PY_CMD (
  echo [ERROR] Python 3 not found.
  echo.
  echo Use one of these options:
  echo   1. Run build_portable.bat ^(downloads a local copy of Python automatically^)
  echo   2. Install Python manually, then run this file again
  echo.
  pause
  exit /b 1
)

echo [INFO] Using Python: %PY_CMD%

if not exist "%VENV_DIR%\Scripts\python.exe" (
  echo [INFO] Creating virtual environment...
  call %PY_CMD% -m venv "%VENV_DIR%"
  if errorlevel 1 goto :fail
)

call "%VENV_DIR%\Scripts\activate.bat"
if errorlevel 1 goto :fail

echo [INFO] Upgrading pip...
python -m pip install --upgrade pip
if errorlevel 1 goto :fail

echo [INFO] Installing dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [INFO] Building EXE...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FlameStoryRadioEditor src\main.py
if errorlevel 1 goto :fail

if not exist "%DIST_EXE%" (
  echo [ERROR] Build finished without expected output: %DIST_EXE%
  goto :fail
)

echo.
echo [OK] EXE is ready: %DIST_EXE%
pause
exit /b 0

:find_python
if exist ".python\python.exe" (
  set "PY_CMD=.python\python.exe"
  goto :eof
)
for %%P in (py.exe py python.exe python) do (
  where %%P >nul 2>nul
  if not errorlevel 1 (
    if /I "%%P"=="py.exe" (
      set "PY_CMD=py -3"
    ) else if /I "%%P"=="py" (
      set "PY_CMD=py -3"
    ) else (
      set "PY_CMD=%%P"
    )
    goto :eof
  )
)
goto :eof

:fail
echo.
echo [ERROR] Build failed.
echo Check messages above.
pause
exit /b 1
