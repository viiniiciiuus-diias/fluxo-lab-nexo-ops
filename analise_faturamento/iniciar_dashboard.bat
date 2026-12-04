@echo off
title Nexo Ops - Abrir painel de faturamento

rem Desde 11/11 os paineis rodam escondidos pelo Portal Nexo Ops (sem janela preta),
rem com login, perfis e HTTPS. Este atalho so garante que o portal esta ligado
rem e abre o endereco no navegador. O portal liga sozinho quando o Windows entra.
rem Parar tudo: portal\parar_portal.pyw     Ver erros: portal\logs\

start "" "%~dp0..\portal\venv\Scripts\pythonw.exe" "%~dp0..\portal\iniciar_portal.pyw"
start "" "https://localhost/faturamento/"
