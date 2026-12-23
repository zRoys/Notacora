@echo off
rem Descarga los modelos y deja Notacora funcionando. Se puede repetir: no vuelve a bajar lo que ya esta.
chcp 65001 >nul
title Notacora - preparando
cd /d "%~dp0"
"%~dp0python\python.exe" -m escriba setup -y
if errorlevel 1 (
  echo.
  echo No se pudo terminar. Comprueba tu conexion y abre "Configurar Notacora" en el menu Inicio.
  pause
)
