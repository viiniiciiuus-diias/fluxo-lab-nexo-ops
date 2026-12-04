@echo off
title Nexo Ops - Renomeador de Notas (C:\TEMP)

cd /d "%~dp0"

venv\Scripts\python.exe renomear_notas.py

exit