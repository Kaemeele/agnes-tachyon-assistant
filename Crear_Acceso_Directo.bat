@echo off
setlocal
set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"

set "PYTHONW_PATH=%BASE_DIR%\.venv\Scripts\pythonw.exe"
if not exist "%PYTHONW_PATH%" (
    for /f "delims=" %%i in ('where pythonw 2^>nul') do (
        set "PYTHONW_PATH=%%i"
        goto :found_pythonw
    )
    set "PYTHONW_PATH=pythonw.exe"
)
:found_pythonw

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $lnk = $ws.CreateShortcut((Join-Path $desk 'Agnes Tachyon AI.lnk')); $lnk.TargetPath = '%PYTHONW_PATH%'; $lnk.Arguments = '-m agnes_ai.main'; $lnk.WorkingDirectory = '%BASE_DIR%'; $lnk.IconLocation = '%BASE_DIR%\Release\ico.ico'; $lnk.Description = 'Agnes Tachyon AI Desktop Pet'; $lnk.Save()"

echo Acceso directo "Agnes Tachyon AI" creado en tu Escritorio!
echo.
set /p "ELEVATE=Deseas registrar tarea programada con privilegios elevados (sin UAC repetitivo)? [s/N]: "
if /i "%ELEVATE%"=="s" (
    schtasks /create /tn "AgnesTachyonAssistant" /tr "\"%PYTHONW_PATH%\" \"%BASE_DIR%\main.py\"" /sc ONLOGON /rl HIGHEST /f
    if %errorlevel%==0 (
        echo Tarea programada "AgnesTachyonAssistant" registrada con privilegios elevados.
    ) else (
        echo No se pudo registrar la tarea. Ejecuta este script como Administrador.
    )
)
pause
