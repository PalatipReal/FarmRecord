@echo off
cd /d "%~dp0"
if exist ".venv_qt\Scripts\python.exe" goto install
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv .venv_qt
) else (
    python -m venv .venv_qt
)
if errorlevel 1 goto failed
:install
".venv_qt\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 goto failed
".venv_qt\Scripts\python.exe" -m pip install -r requirements-qt.txt
if errorlevel 1 goto failed
echo Ready. Open run_qt.bat to start FarmRecord Qt.
pause
exit /b 0
:failed
echo Setup failed. Check Python and your internet connection.
pause
exit /b 1
