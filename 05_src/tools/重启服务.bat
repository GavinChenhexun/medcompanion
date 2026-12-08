@echo off
chcp 936 >nul 2>&1
setlocal
title MedCompanion 重启服务
cd /d "%~dp0"

set "HERE=%~dp0"
set "EXE="
if exist "%HERE%MedCompanion.exe" set "EXE=%HERE%MedCompanion.exe"
if not defined EXE if exist "%LOCALAPPDATA%\Programs\MedCompanion\MedCompanion.exe" set "EXE=%LOCALAPPDATA%\Programs\MedCompanion\MedCompanion.exe"
if not defined EXE if exist "C:\MedCompanion\MedCompanion.exe" set "EXE=C:\MedCompanion\MedCompanion.exe"

echo ==================================================
echo   MedCompanion 重启服务
echo ==================================================
echo.

if not defined EXE goto NOEXE

echo [1/4] 结束后端进程 MedCompanionBackend.exe ...
taskkill /IM MedCompanionBackend.exe /T /F >nul 2>&1
if errorlevel 1 (echo        - 没有在跑的后端进程) else (echo        - 已结束)

echo [2/4] 结束旧窗口 MedCompanion.exe ...
taskkill /IM MedCompanion.exe /T /F >nul 2>&1
if errorlevel 1 (echo        - 没有在跑的窗口进程) else (echo        - 已结束)

echo [3/4] 清理残留 pid 文件，等待端口释放 ...
if exist "%TEMP%\MedCompanion-backend.pid" del /f /q "%TEMP%\MedCompanion-backend.pid" >nul 2>&1
rem 用 ping 当 sleep：timeout /t 在 stdin 被重定向时会报"不支持输入重新定向"
ping -n 4 127.0.0.1 >nul 2>&1

echo [4/4] 重新启动 ...
echo        程序：%EXE%
start "" "%EXE%"
echo.
echo 已发起启动。首次约 3~10 秒出窗口。
echo 若 30 秒后仍无窗口：双击 诊断.bat，把诊断报告.txt 发回。
echo.
ping -n 6 127.0.0.1 >nul 2>&1
exit /b 0

:NOEXE
echo [FAIL] 没找到 MedCompanion.exe。
echo.
echo 本脚本要和 MedCompanion.exe 放在同一个文件夹里；
echo 如果是刚解压的新包，先双击「一键安装并启动.bat」。
echo 当前目录：%HERE%
echo.
pause
exit /b 1
