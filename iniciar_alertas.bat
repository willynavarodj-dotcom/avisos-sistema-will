@echo off
title Avisos Sistema Will
cd /d "%~dp0"
echo Avisos de Sistema Will (oro, NASDAQ, Dow). Deja esta ventana abierta durante la sesion.
echo Para detenerlos, cierra la ventana.
echo.
py alertas.py
pause
