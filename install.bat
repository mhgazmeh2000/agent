@echo off
setlocal enabledelayedexpansion
title Codespace Agent Installer
cd /d "%~dp0"

set "HTTP_PORT=8000"
set "PROXY_PORT=8787"
set "INSTALL_DIR=%~dp0"
if "!INSTALL_DIR:~-1!"=="\" set "INSTALL_DIR=!INSTALL_DIR:~0,-1!"
set "HTML_FILE=codespace-agent.html"
set "SOCKS_HOST=127.0.0.1"
set "SOCKS_PORT=12334"

echo.
echo ======================================================
echo   Codespace Agent - Installer
echo ======================================================
echo.
echo   Working dir: !INSTALL_DIR!
echo.

where python >nul 2>&1
if !errorlevel! neq 0 (echo [ERR] Python not found & pause & exit /b 1)
echo [OK] Python found
echo.

echo 1) Quick Start (server + proxy)
echo 2) Files Only (copy files)
echo.
set /p "MODE=Choose [1 or 2]: "
if "!MODE!"=="1" (set "START_MODE=full") else (set "START_MODE=filesonly")
if not "!MODE!"=="1" if not "!MODE!"=="2" (echo Invalid & pause & exit /b 1)

if "!START_MODE!"=="full" (
    echo.
    set /p "USE_SOCKS=Use SOCKS5 proxy? [y/N]: "
    if /i "!USE_SOCKS!"=="y" (
        set "HAS_SOCKS=1"
        set /p "SOCKS_ADDR=SOCKS5 [127.0.0.1:12334]: "
        if "!SOCKS_ADDR!"=="" set "SOCKS_ADDR=127.0.0.1:12334"
        for /f "tokens=1,2 delims=:" %%a in ("!SOCKS_ADDR!") do (
            set "SOCKS_HOST=%%a"
            set "SOCKS_PORT=%%b"
        )
    )
    echo.
    set /p "CUSTOM_HTTP=HTTP port [8000]: "
    if not "!CUSTOM_HTTP!"=="" set "HTTP_PORT=!CUSTOM_HTTP!"
    set /p "CUSTOM_PROXY=CORS proxy port [8787]: "
    if not "!CUSTOM_PROXY!"=="" set "PROXY_PORT=!CUSTOM_PROXY!"
)

echo.
echo   All files will be set up here:
echo     !INSTALL_DIR!

echo.
echo === Summary ===
echo   Mode: !START_MODE!
if "!START_MODE!"=="full" (
    echo   HTTP: !HTTP_PORT!  Proxy: !PROXY_PORT!
    if "!HAS_SOCKS!"=="1" echo   SOCKS5: !SOCKS_HOST!:!SOCKS_PORT!
)
set /p "CONFIRM=Proceed? [Y/n]: "
if /i "!CONFIRM!"=="n" (echo Cancelled & pause & exit /b 0)

if not exist "!INSTALL_DIR!" mkdir "!INSTALL_DIR!"

echo.
echo --- Copying ---
copy /y "!INSTALL_DIR!\index.html" "!INSTALL_DIR!\!HTML_FILE!" >nul && echo [OK] index.html -^> !HTML_FILE!
if exist "!INSTALL_DIR!\proxy.py" (echo [OK] proxy.py already in place) else (echo [WARN] proxy.py missing)
if exist "!INSTALL_DIR!\server.py" (echo [OK] server.py already in place) else (echo [WARN] server.py missing)

(echo @echo off
echo title Codespace Agent
echo cd /d "%%~dp0"
echo echo Starting...
echo start "CORS Proxy" /MIN python proxy.py --port !PROXY_PORT! --socks-host !SOCKS_HOST! --socks-port !SOCKS_PORT!
echo start "CodeAgent" /MIN python server.py --port !HTTP_PORT!
echo timeout /t 2 /nobreak ^>nul
echo start http://localhost:!HTTP_PORT!/!HTML_FILE!
echo echo Running. Close the CORS Proxy + CodeAgent windows to stop.
echo pause
) > "!INSTALL_DIR!\start.bat"

(echo @echo off
echo taskkill /fi "WINDOWTITLE eq CORS Proxy" /f 2^>nul
echo taskkill /fi "WINDOWTITLE eq CodeAgent" /f 2^>nul
echo echo Stopped.
echo pause
) > "!INSTALL_DIR!\stop.bat"

echo [OK] start.bat + stop.bat

if "!HAS_SOCKS!"=="1" (python -m pip install pysocks --quiet 2>nul)
python -m pip install requests --quiet 2>nul

if "!START_MODE!"=="filesonly" goto done

echo.
echo === Starting ===
cd /d "!INSTALL_DIR!"

if exist "!INSTALL_DIR!\proxy.py" (
    echo [1/3] CORS Proxy :!PROXY_PORT! via SOCKS5 !SOCKS_HOST!:!SOCKS_PORT!
    start "CORS Proxy" /MIN python proxy.py --port !PROXY_PORT! --socks-host !SOCKS_HOST! --socks-port !SOCKS_PORT!
    timeout /t 2 /nobreak >nul
)

echo [2/3] Server :!HTTP_PORT!
start "CodeAgent" /MIN python server.py --port !HTTP_PORT!
timeout /t 2 /nobreak >nul

echo [3/3] Browser...
start http://localhost:!HTTP_PORT!/!HTML_FILE!

:done
echo.
echo ======================================================
echo   App: http://localhost:!HTTP_PORT!/!HTML_FILE!
echo   Stop: !INSTALL_DIR!\stop.bat
echo   Or close the CORS Proxy + CodeAgent windows
echo ======================================================
echo.
echo You can close this window now.
pause >nul
exit /b 0
