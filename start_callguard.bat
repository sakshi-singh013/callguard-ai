@echo off
cd /d "%~dp0"
echo Starting CallGuard AI server...
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:8000"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
pause
