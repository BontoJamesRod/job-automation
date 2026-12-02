@echo off
rem Job Autopilot - double-click to find jobs and auto-apply (Windows).
rem First run installs everything, then opens profile.yaml for you to fill in.
setlocal
cd /d "%~dp0"
title Job Autopilot

set "PY=py"
where py >nul 2>nul || set "PY=python"
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from https://www.python.org/downloads/
  echo During setup tick "Add python.exe to PATH", then double-click this file again.
  pause
  exit /b 1
)

if not exist ".venv\installed.ok" (
  echo First-time setup - installing, this takes a few minutes...
  %PY% -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -e ".[apply,ai]" || goto :fail
  ".venv\Scripts\python.exe" -m playwright install chromium || goto :fail
  echo ok> ".venv\installed.ok"
)

if not exist "profile.yaml" (
  copy /y "profile.example.yaml" "profile.yaml" >nul
  echo.
  echo Fill in your details in profile.yaml - it is opening now - and save it.
  echo Put your resume in this folder named resume.pdf, then double-click this file again.
  start "" notepad "profile.yaml"
  pause
  exit /b 0
)
if not exist "resume.pdf" (
  echo Put your resume in this folder named resume.pdf, then double-click this file again.
  pause
  exit /b 0
)

".venv\Scripts\jobpilot.exe" run --no-notify || goto :fail
".venv\Scripts\jobpilot.exe" apply --auto-submit %*
echo.
pause
exit /b 0

:fail
echo.
echo Something went wrong. Copy the message above and send it to me.
pause
exit /b 1
