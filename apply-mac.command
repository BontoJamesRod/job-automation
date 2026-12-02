#!/bin/bash
# Job Autopilot - double-click to find jobs and auto-apply (Mac). On Linux: ./apply-mac.command
# First run installs everything, then opens profile.yaml for you to fill in.
cd "$(dirname "$0")" || exit 1

pause_then_exit() { read -r -p "Press Enter to close." _; exit "$1"; }
fail() { echo; echo "Something went wrong. Copy the message above and send it to me."; pause_then_exit 1; }

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python is not installed. Get it from https://www.python.org/downloads/ then open this file again."
  pause_then_exit 1
fi

if [ ! -f .venv/installed.ok ]; then
  echo "First-time setup - installing, this takes a few minutes..."
  python3 -m venv .venv || fail
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q -e ".[apply,ai]" || fail
  .venv/bin/python -m playwright install chromium || fail
  touch .venv/installed.ok
fi

if [ ! -f profile.yaml ]; then
  cp profile.example.yaml profile.yaml
  echo
  echo "Fill in your details in profile.yaml - it is opening now - and save it."
  echo "Put your resume in this folder named resume.pdf, then open this file again."
  open -e profile.yaml 2>/dev/null || "${EDITOR:-nano}" profile.yaml
  pause_then_exit 0
fi
if [ ! -f resume.pdf ]; then
  echo "Put your resume in this folder named resume.pdf, then open this file again."
  pause_then_exit 0
fi

.venv/bin/jobpilot run --no-notify || fail
.venv/bin/jobpilot apply --auto-submit "$@"
echo
pause_then_exit 0
