@echo off
title Nexo Ops - demonstracao
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Criando o ambiente Python - so na primeira vez...
  python -m venv .venv || goto erro
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto erro
)
.venv\Scripts\python.exe iniciar_demo.py %*
goto fim
:erro
echo Falhou. Precisa do Python 3.14 instalado: python.org
pause
:fim
