@echo off
setlocal
cd /d "%~dp0"
set "FARMRECORD_PYTHON=%~dp0.venv_qt\Scripts\python.exe"
if exist "%FARMRECORD_PYTHON%" goto ready
set "FARMRECORD_PYTHON=%~dp0..\.venv_qt\Scripts\python.exe"
if exist "%FARMRECORD_PYTHON%" goto ready
echo Please run setup_qt.bat first.
pause
exit /b 1
:ready
if not "%~1"=="" goto custom
if not exist "%~dp0..\data_qt\demo\farm.db" (
    echo Original database not found. Run run_qt.bat --db "FULL_PATH_TO_DATABASE".
    pause
    exit /b 1
)
"%FARMRECORD_PYTHON%" main_qt.py --db "%~dp0..\data_qt\demo\farm.db"
goto result
:custom
"%FARMRECORD_PYTHON%" main_qt.py %*
:result
if errorlevel 1 (
    echo FarmRecord Qt stopped. See the message above.
    pause
    exit /b 1
)
exit /b 0
