@echo off
REM Intermediario Python del sensor IO-Link TN2531 (no cierres esta ventana).
REM Sin argumentos lee el TN2531 a traves de LR DEVICE (debe estar abierto).
REM Datos de prueba:   iniciar-puente-iolink.bat --fuente simulado
title Intermediario IO-Link TN2531 - no cierres esta ventana
cd /d "%~dp0"
set PY=py
where py >nul 2>nul
if errorlevel 1 set PY=python
where %PY% >nul 2>nul
if errorlevel 1 goto sinpython
if "%~1"=="" (%PY% puente_iolink.py --fuente lrdevice) else (%PY% puente_iolink.py %*)
pause
exit /b 0
:sinpython
echo No encontre Python. Instalalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH" al instalar.
pause
exit /b 1
