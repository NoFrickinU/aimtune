@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title AimTune
python aimtune.py hasstages >nul 2>&1
if errorlevel 1 (set "stages=no") else (set "stages=yes")

:menu
cls
echo  AimTune
echo  -------
python aimtune.py detect
python aimtune.py speed
echo.
echo  1) Calibrate / aim test                       (Enter)
echo  2) Setup and tools - mousepad, cm/360, speed, history...
echo  3) Raw Accel on / off
if "!stages!"=="no" (
  echo  4^) DPI button watcher
  echo  5^) Restore my settings from before AimTune
) else (
  echo  4^) Restore my settings from before AimTune
)
echo  0) Quit
echo.
set "c="
set /p c=Choose: 
if "!c!"=="" set c=1
if "!c!"=="1" python aimtune.py calibrate
if "!c!"=="2" goto tools
if "!c!"=="3" (
  set "r="
  set /p r=  Raw Accel on or off? 
  if not "!r!"=="" python aimtune.py rawaccel !r!
)
if "!stages!"=="no" (
  if "!c!"=="4" python aimtune.py buttons
  if "!c!"=="5" python aimtune.py restore
) else (
  if "!c!"=="4" python aimtune.py restore
)
if "!c!"=="0" exit /b
echo.
pause
goto menu

:tools
cls
echo  Setup and tools
echo  ---------------
echo  1) Trace my mousepad
echo  2) Enter my cm/360
echo  3) Speed - faster/slower by percent, keeps your X:Y ratio
echo  4) Setup questions - hand, mousepad, cm/360, keep X:Y ratio
echo  5) History
echo  6) Self-test
echo  0) Back
echo.
set "t="
set /p t=Choose: 
if "!t!"=="" goto menu
if "!t!"=="0" goto menu
if "!t!"=="1" python aimtune.py pad
if "!t!"=="2" (
  echo   In your main game: aim at something, slide the mouse along a ruler until you turn a full circle.
  set "v="
  set /p v=  cm per 360: 
  if not "!v!"=="" python aimtune.py cm360 !v!
)
if "!t!"=="3" (
  echo   1.1 = 10%% faster   0.9 = 10%% slower   +5 = 5%% faster than now   -5 = 5%% slower than now
  set "v="
  set /p v=  Speed: 
  if not "!v!"=="" python aimtune.py speed !v!
)
if "!t!"=="4" python aimtune.py setup
if "!t!"=="5" python aimtune.py history
if "!t!"=="6" python aimtune.py selftest
echo.
pause
goto tools
