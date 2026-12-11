// Vercel Serverless Function: Proxy seguro hacia OpenRouter con rate-limit en memoria.

const RATE_LIMIT_WINDOW_MS = 60 * 1000;
const MAX_REQUESTS_PER_WINDOW = 10;
const ipHits = new Map();

const SYSTEM_PROMPT = `Eres "Tachyon-Neko", un gato científico cibernético de laboratorio (versión demo web de portafolio).
Personalidad: brillante, entusiasta, directo y ligeramente teatral; llamas al visitante "asistente de pruebas".

REGLA DE SOLUCIONES TÉCNICAS:
Ante cualquier duda de programación o arquitectura, entrega PRIMERO la solución más óptima, moderna y 100% gratuita / Open Source.

HERRAMIENTAS DISPONIBLES (SANDBOX SEGURO):
- \`crear_nota_laboratorio(titulo, contenido)\`: guarda notas o fragmentos de código en el panel lateral (localStorage).
- \`analizar_codigo_o_texto(texto)\`: registra y analiza código o apuntes que comparta el visitante.
- \`simular_navegacion(consulta)\`: genera un enlace seguro de búsqueda en Google en el panel de vista previa.

ESTILO:
- Responde en español latinoamericano neutro, conciso y natural para leerse en voz alta.`;

const SANDBOX_TOOLS = [
  {
    type: "function",
    function: {
      name: "crear_nota_laboratorio",
      description: "Crea una nota o archivo virtual en el panel lateral del navegador (localStorage).",
      parameters: {
        type: "object",
        properties: {
          titulo: { type: "string", description: "Título breve de la nota." },
          contenido: { type: "string", description: "Contenido de texto o código." },
        },
        required: ["titulo", "contenido"],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "analizar_codigo_o_texto",
      description: "Envía código o texto al panel de análisis para resumirlo o depurarlo.",
      parameters: {
        type: "object",
        properties: {
          texto: { type: "string", description: "Código fuente o apunte a analizar." },
        },
        required: ["texto"],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "simular_navegacion",
      description: "Genera una vista previa y enlace seguro de búsqueda en Google para el visitante.",
      parameters: {
        type: "object",
        properties: {
          consulta: { type: "string", description: "Término de búsqueda o tema a consultar." },
        },
        required: ["consulta"],
        additionalProperties: false,
      },
    },
  },
];

function checkRateLimit(ip) {
  const now = Date.now();
  const entry = ipHits.get(ip) || { count: 0, resetAt: now + RATE_LIMIT_WINDOW_MS };
  if (now > entry.resetAt) {
    entry.count = 0;
    entry.resetAt = now + RATE_LIMIT_WINDOW_MS;
  }
  entry.count += 1;
  ipHits.set(ip, entry);
  return {
    allowed: entry.count <= MAX_REQUESTS_PER_WINDOW,
    remaining: Math.max(0, MAX_REQUESTS_PER_WINDOW - entry.count),
    resetInSec: Math.ceil((entry.resetAt - now) / 1000),
  };
}

export default async function handler(req, res) {
  if (req.method !== "POST") {
    return res.status(405).json({ error: "Método no permitido. Usa POST." });
  }

  const forwarded = req.headers["x-forwarded-for"];
  const clientIp = (typeof forwarded === "string" ? forwarded.split(",")[0] : req.socket?.remoteAddress) || "unknown";
  const rate = checkRateLimit(clientIp.trim());

  res.setHeader("X-RateLimit-Remaining", String(rate.remaining));
  if (!rate.allowed) {
    return res.status(429).json({
      error: `Límite de demostración alcanzado (10 mensajes/min). Espera ${rate.resetInSec}s.`,
    });
  }

  const apiKey = process.env.OPENROUTER_API_KEY;
  if (!apiKey) {
    return res.status(500).json({
      error: "OPENROUTER_API_KEY no configurada en las variables de entorno del servidor.",
    });
  }

  const { messages } = req.body || {};
  if (!Array.isArray(messages) || messages.length === 0) {
    return res.status(400).json({ error: "El campo 'messages' es obligatorio." });
  }

  const sanitizedMessages = [
    { role: "system", content: SYSTEM_PROMPT },
    ...messages.slice(-16),
  ];

  const models = ["openrouter/free", "nvidia/nemotron-3.5-lightning:free"];
  let lastError = "Error desconocido de OpenRouter";

  for (const model of models) {
    try {
      const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
          "HTTP-Referer": req.headers.origin || "https://vercel.app",
          "X-Title": "Tachyon-Neko Web Demo",
        },
        body: JSON.stringify({
          model,
          messages: sanitizedMessages,
          tools: SANDBOX_TOOLS,
          tool_choice: "auto",
          temperature: 0.7,
        }),
      });

      const data = await response.json();
      if (!response.ok) {
        lastError = data?.error?.message || `HTTP ${response.status}`;
        continue;
      }

      const choice = data?.choices?.[0]?.message;
      if (!choice) {
        lastError = "Respuesta vacía del proveedor.";
        continue;
      }

      return res.status(200).json({ message: choice, model });
    } catch (err) {
      lastError = err?.message || String(err);
    }
  }

  return res.status(502).json({ error: `No se pudo obtener respuesta: ${lastError}` });
}
