# Agnes Tachyon AI — Desktop Pet (Versión Privada)

Asistente de escritorio v2.0 con PyQt6, spritesheets nativos (`Release/`), visión de pantalla (`mss` + Gemini multimodal), RAG local SQLite FTS5, atajo global Push-to-Talk (`Ctrl+Shift+Space`), lectura universal (`.pdf`, `.docx`, `.xlsx`, `.csv`, código), revisor Git, automatización GUI segura y voz en español (`edge-tts` / RVC opcional).

## Sincronización rápida en otro PC (Laptop / Torre)

1. **Clonar el repositorio privado:**
   ```powershell
   git clone <URL_DE_TU_REPO_PRIVADO>
   cd IA
   ```

2. **Instalar dependencias:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Configurar variables de entorno:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Abre `.env` y pega tu `OPENROUTER_API_KEY` (opcionalmente `GEMINI_API_KEY` o `FISH_AUDIO_API_KEY`).  
   Para activar conversión de timbre RVC en tu PC de escritorio, configura:
   ```env
   VOICE_MODE=rvc
   RVC_MODEL_PATH=C:\ruta\a\tu_modelo_agnes.pth
   PTT_HOTKEY=ctrl+shift+space
   POMODORO_MINUTES=90
   TELEGRAM_BOT_TOKEN=
   TELEGRAM_ALLOWED_USER_ID=
   ENABLE_MULTI_MODEL_DEBATE=true
   ```
   *(Opcional para controlar a Agnes desde el celular por Telegram: crea un bot con `@BotFather` para obtener `TELEGRAM_BOT_TOKEN` y consulta tu ID numérico en `@userinfobot` para `TELEGRAM_ALLOWED_USER_ID`. Solo ese usuario podrá interactuar con tu PC; usa `/pantalla` para ver tu pantalla o `/voz` para recibir notas de voz.)*

4. **Ejecutar:**
   - Desde terminal:
     ```powershell
     python main.py
     ```
   - O sin ventana de consola haciendo doble clic en **`Iniciar_Agnes.vbs`** (puedes crear un acceso directo en el Escritorio ejecutando **`Crear_Acceso_Directo.bat`**).
