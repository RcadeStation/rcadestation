@echo off
del /q C:\rcade-test\out\done 2>nul
schtasks /create /tn rcade-test /tr "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File C:\rcade-test\run.ps1" /sc once /st 00:00 /f /it >nul
schtasks /run /tn rcade-test >nul
