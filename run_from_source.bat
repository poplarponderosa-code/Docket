@echo off
rem Runs Docket straight from the Python files (installs PySide6 the first time).
setlocal
cd /d "%~dp0"
call "%~dp0find_python.bat" || goto :fail
"%PY%" -c "import PySide6" 2>nul || "%PY%" -m pip install -r requirements.txt || goto :fail
for %%P in ("%PY%") do set "PYW=%%~dpPpythonw.exe"
if not exist "%PYW%" set "PYW=%PY%"
start "" "%PYW%" run.py
exit /b 0

:fail
pause
exit /b 1
