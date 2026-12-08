# Agnes Tachyon AI — Desktop Pet (Versión Privada)

Asistente de escritorio con PyQt6, spritesheets nativos (`Release/`), lectura de documentos (`.pdf`, `.docx`, `.xlsx`, `.csv`, código), herramientas locales en Windows y voz en español (`edge-tts` / RVC opcional).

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
   ```

4. **Ejecutar:**
   - Desde terminal:
     ```powershell
     python main.py
     ```
   - O sin ventana de consola haciendo doble clic en **`Iniciar_Agnes.vbs`** (puedes crear un acceso directo en el Escritorio ejecutando **`Crear_Acceso_Directo.bat`**).
