@echo off
REM Intermediario Python del sensor IO-Link TN2531 (no cierres esta ventana).
REM Sin argumentos usa datos simulados. Para el sensor real con maestro Ethernet:
REM   iniciar-puente-iolink.bat --fuente iotcore --ip 192.168.0.250 --puerto 1
title Intermediario IO-Link TN2531 - no cierres esta ventana
cd /d "%~dp0"
set PY=py
where py >nul 2>nul
if errorlevel 1 set PY=python
where %PY% >nul 2>nul
if errorlevel 1 goto sinpython
if "%~1"=="" (%PY% puente_iolink.py --fuente simulado) else (%PY% puente_iolink.py %*)
pause
exit /b 0
:sinpython
echo No encontre Python. Instalalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH" al instalar.
pause
exit /b 1
