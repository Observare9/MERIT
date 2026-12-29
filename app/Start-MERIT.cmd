@echo off
setlocal
cd /d "%~dp0"
title MERIT - Local Journal
echo MERIT will open in your browser. Keep this window open while using it.
echo No administrator rights are required. Press Ctrl+C to stop.
python -E -s -B workspace_app.py --open --example --claude --ollama
if errorlevel 1 pause
