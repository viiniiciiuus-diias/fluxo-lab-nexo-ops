@echo off
title Nexo Ops - Console de emergencia do portal

rem Criar o administrador, redefinir senha, desligar 2 etapas, desbloquear.
rem So funciona neste computador. A senha nao aparece ao digitar.

cd /d "%~dp0"
set PYTHONUTF8=1
"%~dp0venv\Scripts\python.exe" admin_local.py
