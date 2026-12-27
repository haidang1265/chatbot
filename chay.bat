@echo off
rem Double-click to run the chatbot (the server restarts itself if it stops). It asks for the log password, then opens the browser.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0chay_may_chu.ps1"
pause
