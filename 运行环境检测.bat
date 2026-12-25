@echo off
setlocal
chcp 65001 >nul
"%~dp0bin\Haas.exe" --check
set "rc=%errorlevel%"
if not "%rc%"=="0" echo 检测失败，请确认已完整解压至可写目录，并安装 .NET Framework 4.8。
pause
exit /b %rc%
