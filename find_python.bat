@echo off
rem Finds a Python that really runs and puts its full path in PY. The other .bat files call this.
rem "python" on its own can open Windows' Microsoft Store shortcut even when Python is installed,
rem so it's only tried last.
set "PY="
for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%P"
if defined PY if exist "%PY%" goto :found
set "PY=%LocalAppData%\Python\bin\python.exe"
if exist "%PY%" goto :found
set "PY="
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%P"
if defined PY if exist "%PY%" goto :found
set "PY="
echo Couldn't find Python. Install it from https://www.python.org/downloads/windows/
echo then run this file again.
exit /b 1

:found
echo Using %PY%
exit /b 0
