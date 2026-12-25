@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================
echo   小区综合管理系统 (Community Manager) 本地启动器
echo ========================================================

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未检测到 Python，请先安装 Python 3.10+ (https://www.python.org)
  pause
  exit /b 1
)

if not exist ".venv" (
  echo [1/3] 首次运行，正在创建独立虚拟环境 .venv ...
  python -m venv .venv
)

echo [2/3] 检查并安装依赖包...
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt

echo [3/3] 启动服务，浏览器将自动打开 http://127.0.0.1:8000 ...
python run.py
pause
