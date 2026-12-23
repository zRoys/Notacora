@echo off
rem Descarga los modelos y deja Escriba funcionando. Se puede repetir: no vuelve a bajar lo que ya esta.
chcp 65001 >nul
title Escriba - preparando
cd /d "%~dp0"
"%~dp0python\python.exe" -m escriba setup -y
if errorlevel 1 (
  echo.
  echo No se pudo terminar. Comprueba tu conexion y abre "Configurar Escriba" en el menu Inicio.
  pause
)
