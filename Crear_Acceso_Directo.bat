@echo off
setlocal
set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $lnk = $ws.CreateShortcut((Join-Path $desk 'Agnes Tachyon AI.lnk')); $lnk.TargetPath = 'pythonw.exe'; $lnk.Arguments = '-m agnes_ai.main'; $lnk.WorkingDirectory = '%BASE_DIR%'; $lnk.IconLocation = '%BASE_DIR%\Release\ico.ico'; $lnk.Description = 'Agnes Tachyon AI Desktop Pet'; $lnk.Save()"

echo Acceso directo "Agnes Tachyon AI" creado en tu Escritorio!
pause
