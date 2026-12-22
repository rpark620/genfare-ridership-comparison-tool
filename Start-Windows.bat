@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    py -3.12 -m venv .venv || python -m venv .venv || goto error
)
if not exist .venv\ready (
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto error
    echo installed>.venv\ready
)
.venv\Scripts\python.exe -m streamlit run app.py --server.address=127.0.0.1 --browser.serverAddress=localhost --server.headless=false
if errorlevel 1 goto error
exit /b
:error
echo Check Python 3.12 and network access for first-time installation.
pause
