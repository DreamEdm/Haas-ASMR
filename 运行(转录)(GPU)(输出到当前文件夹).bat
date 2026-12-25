@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
rem Formats: srt, vtt, lrc, txt. Examples: srt or srt,vtt or srt,vtt,lrc
rem Leave empty to use config.json
set "HAAS_FORMATS=vtt"
set "HAAS_SELF=%~f0"
set "CMDCMDLINE="
setlocal EnableDelayedExpansion
set "HAAS_RAW=!cmdcmdline!"
setlocal DisableDelayedExpansion
if defined HAAS_FORMATS goto selected_formats
"%~dp0bin\Haas.exe" --drop --auto --central
goto done
:selected_formats
"%~dp0bin\Haas.exe" --drop --auto --central --formats "%HAAS_FORMATS%"
:done
set "rc=%errorlevel%"
pause
exit /b %rc%

