@echo off
setlocal enabledelayedexpansion
title Build EXE — Codespace Agent
cd /d "%~dp0"

echo ======================================================
echo   Codespace Agent — Build EXE
echo ======================================================
echo.

where python >nul 2>&1
if !errorlevel! neq 0 (echo [ERR] Python not found & pause & exit /b 1)

echo [1/3] Installing build tools...
python -m pip install pyinstaller requests pysocks --quiet 2>nul
echo [OK] Ready

echo [2/3] Building EXE...
pyinstaller --noconsole --onefile --name "CodespaceAgent" --add-data "index.html;." --exclude-module matplotlib --exclude-module numpy --exclude-module pandas --exclude-module PIL --exclude-module cv2 --exclude-module tkinter --exclude-module test --hidden-import requests --hidden-import socks --hidden-import json --hidden-import sqlite3 --hidden-import http.server --hidden-import urllib.parse --hidden-import ssl server.py

if !errorlevel! neq 0 (
    echo [WARN] Retrying with minimal deps...
    pip uninstall cryptography -y --quiet 2>nul
    pyinstaller --noconsole --onefile --name "CodespaceAgent" --add-data "index.html;." --exclude-module matplotlib --exclude-module numpy --exclude-module pandas --hidden-import requests --hidden-import json --hidden-import sqlite3 --hidden-import http.server --hidden-import urllib.parse --hidden-import ssl server.py
)

echo [3/3] Copying EXE...
copy /y "dist\CodespaceAgent.exe" "CodespaceAgent.exe" >nul 2>&1

if exist "CodespaceAgent.exe" (
    for %%A in ("CodespaceAgent.exe") do echo [OK] CodespaceAgent.exe — %%~zA bytes
    rmdir /s /q build 2>nul
    del /q CodespaceAgent.spec 2>nul
    echo ✅ DONE — Double-click CodespaceAgent.exe
) else (
    echo [ERR] EXE not found in dist\ folder
)
pause
