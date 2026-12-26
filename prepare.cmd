@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHON=python"
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PYTHON=%LocalAppData%\Programs\Python\Python312\python.exe"
"%PYTHON%" -I -B -u tools\prepare.py %*
exit /b %errorlevel%
