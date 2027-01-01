@echo off
rem Run every regression test in order and summarise the result.
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem Point the tests at a throwaway config directory.  They flip devices and
rem the taskbar strip on and off, and that must never touch the config the
rem user is actually running with.
set "PERIPHBATTERY_HOME=%TEMP%\PeriphBatteryTests"
if exist "%PERIPHBATTERY_HOME%" rmdir /s /q "%PERIPHBATTERY_HOME%"
mkdir "%PERIPHBATTERY_HOME%" >nul 2>&1

set PY=python
if not exist "%PY%" set PY=python

set FAILED=0
set PASSED=0

for %%t in (test_settings.py test_lock.py test_taskbar.py test_stress.py test_menu.py test_menu_real.py test_cache.py test_tray.py test_keyboard.py test_headset.py test_audit_fixes.py) do (
  echo.
  echo ================================================================
  echo   %%t
  echo ================================================================
  "%PY%" -u "%%t"
  if errorlevel 1 (
    set /a FAILED+=1
    echo   [FAILED] %%t
  ) else (
    set /a PASSED+=1
    echo   [OK] %%t
  )
)

echo.
echo ================================================================
echo   RESULT: passed !PASSED!  failed !FAILED!
echo ================================================================
if !FAILED! GTR 0 exit /b 1
exit /b 0
