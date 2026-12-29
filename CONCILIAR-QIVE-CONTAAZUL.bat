@echo off
rem Arraste o relatorio do Qive e o extrato do Conta Azul (juntos) sobre este arquivo.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Falta o ambiente. Rode: powershell -File "%~dp0..\..\setup-venvs.ps1"
  pause
  exit /b 1
)
if "%~2"=="" (
  echo Uso: arraste os DOIS arquivos ^(Qive + Conta Azul^) sobre este .bat
  echo  ou: CONCILIAR-QIVE-CONTAAZUL.bat "arquivo_qive.xlsx" "extrato_conta_azul.xls"
  pause
  exit /b 1
)
".venv\Scripts\python.exe" conciliar_qive_contaazul.py "%~1" "%~2"
pause
