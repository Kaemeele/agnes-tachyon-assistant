# Agnes Tachyon AI — Desktop Pet (Versión Privada)

Asistente de escritorio v2.0 con PyQt6, spritesheets nativos (`Release/`), visión de pantalla (`mss` + Gemini multimodal), RAG local SQLite FTS5, escucha continua con VAD + wake word **"Agnes"** (Groq Whisper `whisper-large-v3-turbo`), globo de diálogo interactivo estilo manga al pasar el mouse, atajo global Push-to-Talk (`Ctrl+Shift+Space`) y toggle de micrófono (`F8` / `/mic_on` / `/mic_off` en Telegram), lectura universal (`.pdf`, `.docx`, `.xlsx`, `.csv`, código), revisor Git, automatización GUI segura y voz en español (`edge-tts` / RVC opcional).

## Instalación en otro PC (Windows 11)

1. **Clonar el repositorio privado y crear entorno virtual (`venv`):**
   ```powershell
   git clone https://github.com/Kaemeele/agnes-tachyon-assistant.git
   cd agnes-tachyon-assistant
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. **Instalar dependencias:**
   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. **Configurar variables de entorno (`.env`):**
   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```
   Completa en `.env` tus claves privadas (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` opcional, `TELEGRAM_BOT_TOKEN` y `TELEGRAM_ALLOWED_USER_ID`).
   *(Nota: Si usarás este PC como único puente de Telegram activo al mismo tiempo, recuerda usar un bot distinto o no tener dos PCs haciendo polling con el mismo `TELEGRAM_BOT_TOKEN` simultáneamente para evitar `Conflict: getUpdates`.)*

4. **Probar ejecución en tu sesión gráfica (`WinSta0\Default`):**
   - Desde terminal (para ver logs en vivo):
     ```powershell
     python main.py
     ```
   - O en segundo plano sin consola haciendo doble clic en **`Iniciar_Agnes.vbs`** (detecta automáticamente `.venv\Scripts\pythonw.exe` si existe).

5. **Configurar inicio automático con Windows 11 (`shell:startup`):**
   Ejecuta en PowerShell dentro de la carpeta del repositorio:
   ```powershell
   $startup = [Environment]::GetFolderPath('Startup')
   $wsh = New-Object -ComObject WScript.Shell
   $sc = $wsh.CreateShortcut((Join-Path $startup 'AgnesTachyon.lnk'))
   $sc.TargetPath = (Resolve-Path '.\Iniciar_Agnes.vbs').Path
   $sc.WorkingDirectory = (Get-Location).Path
   $sc.Description = 'Inicio automatico de Agnes Tachyon Assistant'
   $sc.Save()
   ```
   *(También puedes abrir la carpeta ejecutando `Win + R` → `shell:startup`.)*

## Atajos globales y comandos rápidos

| Atajo / Comando | Acción |
| --- | --- |
| **`F7`** (o *"Agnes, analiza esta ventana"*) | Captura y analiza únicamente la ventana principal (activa o mayor área visible) |
| **`F8`** / Clic en globo manga / `/mic_on`, `/mic_off` | Enciende o silencia el micrófono abierto con escucha continua (VAD + wake word `"Agnes"`) |
| **`F9`** | Copiloto Táctico de Juegos por Turnos (`GameCopilot`) |
| **`F10`** | Observador de Acción en Tiempo Real (`ActionObserver`) |
| **`Ctrl + Shift + Space`** | Push-to-Talk manual (`PTT_HOTKEY`) |
