@echo off
rem Opens the backend and the web app in two windows. Close both windows to stop the site.
cd /d "%~dp0"
start "Route Optimizer - backend" cmd /k ".venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000"
cd web
start "Route Optimizer - web app" cmd /k "npm run dev"
echo Open http://localhost:5173 in your browser.
