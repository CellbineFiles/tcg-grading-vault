@echo off
cd /d "%~dp0"
if exist ".venv\pyvenv.cfg" (
    if exist ".venv\Scripts\pythonw.exe" (
        start "" ".venv\Scripts\pythonw.exe" run.py
        exit /b 0
    )
    if exist ".venv\Scripts\python.exe" (
        ".venv\Scripts\python.exe" run.py
        exit /b 0
    )
)
where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw run.py
    exit /b 0
)
python run.py
pause
