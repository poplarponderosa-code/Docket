@echo off
rem Builds dist\Docket\Docket.exe (a folder you can keep anywhere, e.g. in Documents).
setlocal
cd /d "%~dp0"
call "%~dp0find_python.bat" || goto :fail
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt pyinstaller || goto :fail
"%PY%" -m PyInstaller --noconfirm --clean --windowed --name Docket --icon assets\docket.ico run.py || goto :fail
echo.
echo Done. Run dist\Docket\Docket.exe
pause
exit /b 0

:fail
echo.
echo Something went wrong; see the messages above.
pause
exit /b 1
