@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".python\python.exe" (
  echo [ERROR] Local Python not found.
  echo Run build_portable.bat first or install Python manually.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Virtual environment not found.
  echo Run build_portable.bat first.
  pause
  exit /b 1
)

call ".venv\Scripts\activate.bat"
python src\main.py
pause
