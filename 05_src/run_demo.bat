@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   Anxin Medicine List - Polypharmacy Agent
echo   安心药单 - 多重用药审查 Agent (演示版)
echo ============================================
echo.
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python。
  echo 请安装 Python 3.10 以上版本，安装时勾选 "Add Python to PATH"，
  echo 安装后重开一个命令行窗口再运行本脚本。
  pause
  exit /b 1
)

python -c "import fastapi, uvicorn" 2>nul
if errorlevel 1 (
  echo [1/2] 首次运行，正在安装依赖 fastapi / uvicorn ...
  python -m pip install fastapi uvicorn
  python -c "import fastapi, uvicorn" 2>nul
  if errorlevel 1 (
    echo.
    echo [错误] 依赖安装失败，通常是网络问题。
    echo 请手动执行： python -m pip install fastapi uvicorn -i https://pypi.tuna.tsinghua.edu.cn/simple
    pause
    exit /b 1
  )
)

echo [2/2] 启动服务
echo       本机访问： http://127.0.0.1:8017
echo       手机/同网设备： http://本机IP:8017 （在本窗口外另开命令行执行 ipconfig 看 IPv4 地址）
echo       关闭本窗口即停止服务。
echo.
start "" http://127.0.0.1:8017
python -m uvicorn medsvc.app:app --host 0.0.0.0 --port 8017
echo.
echo 服务已停止。若端口 8017 被占用，请改用：
echo   python -m uvicorn medsvc.app:app --port 8020
pause
