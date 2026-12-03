@echo off
setlocal
cd /d "%~dp0"
git submodule update --init --recursive || exit /b 1
where uv >nul 2>&1 || (echo Install uv first & exit /b 1)
uv run --project vendor\jarvis --with PySide6 --with numpy --with psutil --with python-dotenv python "%~dp0mark_jarvis.py"
