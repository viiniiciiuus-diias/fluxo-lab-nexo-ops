@echo off
title Nexo Ops - Robo de Pedidos (Protheus)

cd /d "%~dp0"

rem Robo que baixa os PDFs dos pedidos da "Fila de pedidos" (a cada 30 min, das 7h as 19h).
rem 17/11: o jeito normal e o botao "Ligar o robo" da pagina Fila de pedidos.
rem Sem argumentos, este .bat liga o robo SEM janela (pythonw) e fecha na hora:
rem   so o Chrome do robo aparece. Faca o login e deixe em Pedidos de Venda, pesquisa por Numero.
rem   Para parar: botao "Desligar o robo" na Fila de pedidos.
rem Com argumentos roda com janela, para ver o que acontece (teste):
rem   iniciar_robo_pedidos.bat --simular

if "%~1"=="" (
    start "" "%~dp0venv\Scripts\pythonw.exe" -m scripts.robo_pedidos
    exit /b
)

"%~dp0venv\Scripts\python.exe" -m scripts.robo_pedidos %*

pause
