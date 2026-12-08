@echo off
setlocal
title MedCompanion 源码启动
cd /d "%~dp0"
echo [1/3] 检查依赖 ...
python -m pip install -q fastapi uvicorn
echo [2/3] 启动服务 127.0.0.1:8017 ...
start "" /b python -m uvicorn medsvc.app:app --host 127.0.0.1 --port 8017
ping -n 8 127.0.0.1 >nul
echo [3/3] 打开浏览器 ...
start "" http://127.0.0.1:8017/
echo 已启动；关闭本窗口不影响服务（需停止请结束 python 进程）。
ping -n 4 127.0.0.1 >nul
exit /b 0
