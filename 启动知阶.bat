@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
title ZhiStep
pushd "%~dp0" || goto :badfolder
if not exist "scripts\setup.py" goto :incomplete
if not exist "requirements.lock" goto :incomplete
if not exist "run.py" goto :incomplete
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
set "PYTHONHOME="
set "PYTHONPATH="
echo [知阶] 正在检查 Python 环境，首次启动需要联网，请保留这个窗口。
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
    if not errorlevel 1 goto :local
)
if exist ".venv-zhistep-312\Scripts\python.exe" (
    ".venv-zhistep-312\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
    if not errorlevel 1 goto :fallback
)
where.exe pymanager.exe >nul 2>&1
if not errorlevel 1 goto :manager
py.exe -3.12 -V >nul 2>&1
if not errorlevel 1 goto :py
python.exe -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto :python
echo 没有找到 Python 3.12 或安装管理器。请先安装官方 Python 安装管理器，再重新双击本文件。
echo https://www.python.org/downloads/windows/
start "" "https://www.python.org/downloads/windows/"
goto :failed

:manager
echo 通过 Python 安装管理器启动 3.12，缺少该版本时会尝试自动安装。
pymanager.exe exec -V:3.12 -c "import sys; sys.exit(sys.version_info[:2] != (3,12))"
if not errorlevel 1 goto :managed
echo 正在请求安装 Python 3.12，请按安装管理器提示操作。
pymanager.exe install 3.12
if errorlevel 1 goto :failed
:managed
pymanager.exe exec -V:3.12 "scripts\setup.py" --launch
goto :done
:local
".venv\Scripts\python.exe" "scripts\setup.py" --launch
goto :done
:fallback
".venv-zhistep-312\Scripts\python.exe" "scripts\setup.py" --launch
goto :done
:py
py.exe -3.12 "scripts\setup.py" --launch
goto :done
:python
python.exe "scripts\setup.py" --launch
:done
if errorlevel 1 goto :failed
popd
exit /b 0

:incomplete
echo 请先完整解压 ZIP，再从含 run.py 和 scripts 的文件夹中双击启动知阶。
:failed
popd
echo 启动未完成。请保留上面的错误信息，检查网络后重试。
pause
exit /b 1
:badfolder
echo Please extract the entire ZIP to a writable folder first.
pause
exit /b 1
