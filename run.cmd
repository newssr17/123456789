@echo off
REM 一键运行（Windows）：依次尝试 python / py -3，都没有就报错退出。
REM 交叉平台请直接用：python src/build_outputs.py
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PYTHONPATH=%CD%\.pylib"
set "PYTHONIOENCODING=utf-8"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
    where py >nul 2>nul && set "PY=py -3"
)

if not defined PY (
    echo [run] 没找到 python，请先安装 Python 3.10+ 并加入 PATH。
    exit /b 1
)

if not exist ".pylib" (
    echo [run] 首次运行，把依赖装到 .pylib ...
    %PY% tools\vendor_deps.py
    if errorlevel 1 (
        echo [run] 依赖安装失败。也可以改用：%PY% -m pip install -r requirements.txt
        exit /b 1
    )
)

%PY% src\build_outputs.py %*
if errorlevel 1 (
    echo.
    echo [run] 失败，退出码 %errorlevel%
    exit /b %errorlevel%
)

echo.
echo [run] 完成。产物在 output\
endlocal
