@echo off
rem Multi-round acceptance: run verify.py N times with a fixed interval.
rem Usage: loop_verify.bat [rounds] [interval_seconds]
setlocal
cd /d "%~dp0"
set ROUNDS=%1
if "%ROUNDS%"=="" set ROUNDS=20
set INTERVAL=%2
if "%INTERVAL%"=="" set INTERVAL=900

set PY=python
if not exist "%PY%" set PY=python

for /L %%i in (1,1,%ROUNDS%) do (
  echo ==== round %%i / %ROUNDS% at %DATE% %TIME% ====
  "%PY%" -u verify.py
  if %%i LSS %ROUNDS% timeout /t %INTERVAL% /nobreak >nul
)
echo ==== loop finished at %DATE% %TIME% ====
