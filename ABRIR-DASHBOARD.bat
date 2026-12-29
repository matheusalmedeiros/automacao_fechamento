@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Falta o ambiente. Rode: powershell -File "%~dp0..\..\setup-venvs.ps1"
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m streamlit run dashboard.py
pause
