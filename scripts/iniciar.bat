@echo off
rem Sem-Rastro no Windows: de dois cliques neste arquivo ou rode "scripts\iniciar.bat [--leve]".
rem Chama o iniciar.ps1 sem mudar a politica de execucao do sistema.
setlocal
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar.ps1" %*
set CODIGO=%ERRORLEVEL%
if not "%CODIGO%"=="0" (
    echo.
    echo O Sem-Rastro terminou com erro %CODIGO%. Veja as mensagens acima.
    pause
)
exit /b %CODIGO%
