@echo off
title Nexo Ops - Importacao XML (manual)

rem Importacao incremental dos XMLs (TEMP BKP + data\) para o banco do dashboard.
rem Pode rodar quantas vezes quiser: so o que e novo e lido.
rem Para testar sem gravar nada:  atualizar_importacao.bat --simular

cd /d "%~dp0"
set PYTHONUTF8=1

"%~dp0venv\Scripts\python.exe" -m scripts.importar_incremental --origem manual %*

pause
