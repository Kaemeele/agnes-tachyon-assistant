# Tachyon-Neko AI — Demo Web Interactiva (Portafolio)

Versión web pública y segura de mi asistente IA de escritorio, diseñada para demostración en portafolio con **React + Vite** y **Vercel Serverless Functions**, sin exponer código privado de Python, claves API ni assets con copyright.

## Arquitectura Híbrida del Proyecto

| Componente | Versión Desktop (Privada) | Demo Web Pública (`agnes-web-demo/`) |
| :--- | :--- | :--- |
| **Interfaz y Mascota** | PyQt6 transparente + spritesheets locales | React + Vite + mascota SVG/CSS original (`LabCatMascot`) |
| **Backend / IA** | Cliente Python local (`agnes_ai/brain.py`) | Proxy serverless en Vercel (`/api/chat`) con rate-limit por IP (10 req/min) |
| **Seguridad de Claves** | `.env` local | `process.env.OPENROUTER_API_KEY` solo en servidor |
| **Herramientas** | Archivos reales, PDFs/Office, comandos de proyecto | Sandbox seguro en navegador (`localStorage`, analizador de texto, enlaces de búsqueda) |
| **Síntesis de Voz** | `edge-tts` + `pygame-ce` | Web Speech API nativa (`window.speechSynthesis` en `es-MX` / `es-US` / `es-419`) |

## Despliegue Gratuito en Vercel

1. Sube la carpeta `agnes-web-demo/` a un repositorio de GitHub (el `.gitignore` bloquea `.env`, `node_modules/` y `dist/`).
2. Importa el repositorio en [Vercel](https://vercel.com/new) (Framework Preset: **Vite**).
3. En **Settings → Environment Variables**, agrega `OPENROUTER_API_KEY` con tu clave gratuita de OpenRouter.
4. Haz clic en **Deploy**.

## Desarrollo Local

```bash
npm install
npm run dev
```

*(Para probar `/api/chat` localmente junto con el frontend, puedes usar `npx vercel dev` con tu `.env.local`.)*
