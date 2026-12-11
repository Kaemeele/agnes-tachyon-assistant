import React, { useEffect, useState } from "react";
import LabCatMascot from "./components/LabCatMascot.jsx";
import { speakText, stopSpeaking } from "./utils/voice.js";

const NOTES_STORAGE_KEY = "tachyon_neko_notes_v1";

const QUICK_PROMPTS = [
  "Crea una nota de laboratorio con una checklist de React + Vite",
  "Analiza este código Python: def suma(a,b): return a+b",
  "Simula una búsqueda sobre qué es Vercel Serverless",
];

export default function App() {
  const [petState, setPetState] = useState("idle");
  const [muted, setMuted] = useState(false);
  const [input, setInput] = useState("");
  const [codeInput, setCodeInput] = useState("");
  const [showCodeBox, setShowCodeBox] = useState(false);
  const [loading, setLoading] = useState(false);

  const [messages, setMessages] = useState([
    {
      role: "assistant",
      content:
        "¡Saludos, asistente de pruebas! Soy Tachyon-Neko. Pregúntame lo que quieras, crea notas en el sandbox o pega código para analizarlo.",
    },
  ]);

  const [notes, setNotes] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(NOTES_STORAGE_KEY) || "[]");
    } catch {
      return [];
    }
  });
  const [analysisLog, setAnalysisLog] = useState(null);
  const [searchPreviews, setSearchPreviews] = useState([]);

  useEffect(() => {
    localStorage.setItem(NOTES_STORAGE_KEY, JSON.stringify(notes));
  }, [notes]);

  const executeSandboxTool = (name, args) => {
    if (name === "crear_nota_laboratorio") {
      const note = {
        id: Date.now() + Math.random(),
        titulo: String(args.titulo || "Nota sin título"),
        contenido: String(args.contenido || ""),
        fecha: new Date().toLocaleTimeString(),
      };
      setNotes((prev) => [note, ...prev]);
      return { ok: true, mensaje: `Nota '${note.titulo}' guardada en localStorage.` };
    }

    if (name === "analizar_codigo_o_texto") {
      const text = String(args.texto || "");
      setAnalysisLog({
        caracteres: text.length,
        lineas: text.split("\n").length,
        extracto: text.slice(0, 600),
      });
      return {
        ok: true,
        lineas: text.split("\n").length,
        caracteres: text.length,
        contenido: text.slice(0, 4000),
      };
    }

    if (name === "simular_navegacion") {
      const query = String(args.consulta || "").trim();
      const url = `https://www.google.com/search?q=${encodeURIComponent(query)}`;
      setSearchPreviews((prev) => [{ id: Date.now(), query, url }, ...prev.slice(0, 5)]);
      return { ok: true, consulta: query, url_segura: url };
    }

    return { ok: false, error: `Herramienta desconocida: ${name}` };
  };

  const sendMessage = async (customText) => {
    const baseText = (customText ?? input).trim();
    if (!baseText && !codeInput.trim()) return;

    const fullUserText = codeInput.trim()
      ? `${baseText || "Analiza este código o texto:"}\n\n\`\`\`\n${codeInput.trim()}\n\`\`\``
      : baseText;

    if (!customText) setInput("");
    setCodeInput("");
    setShowCodeBox(false);
    stopSpeaking();

    const nextHistory = [...messages, { role: "user", content: fullUserText }];
    setMessages(nextHistory);
    setLoading(true);
    setPetState("thinking");

    try {
      let apiMessages = nextHistory.map((m) => ({
        role: m.role,
        content: m.content,
      }));

      let finalReply = "";
      for (let turn = 0; turn < 3; turn++) {
        const resp = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ messages: apiMessages }),
        });

        const data = await resp.json();
        if (!resp.ok) {
          throw new Error(data.error || `Error HTTP ${resp.status}`);
        }

        const assistantMsg = data.message;
        apiMessages = [...apiMessages, assistantMsg];

        if (!assistantMsg.tool_calls || assistantMsg.tool_calls.length === 0) {
          finalReply = assistantMsg.content || "Listo, experimento completado.";
          break;
        }

        for (const tc of assistantMsg.tool_calls) {
          let parsedArgs = {};
          try {
            parsedArgs = JSON.parse(tc.function.arguments || "{}");
          } catch {
            parsedArgs = {};
          }
          const result = executeSandboxTool(tc.function.name, parsedArgs);
          apiMessages.push({
            role: "tool",
            tool_call_id: tc.id,
            content: JSON.stringify(result),
          });
        }
      }

      if (!finalReply) {
        finalReply = "Listo, revisa el panel lateral del laboratorio.";
      }

      setMessages((prev) => [...prev, { role: "assistant", content: finalReply }]);
      speakText(finalReply, {
        muted,
        onStart: () => setPetState("talking"),
        onEnd: () => setPetState("idle"),
      });
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: `⚠️ Error del laboratorio: ${err.message}` },
      ]);
      setPetState("idle");
    } finally {
      setLoading(false);
    }
  };

  const handlePoke = () => {
    setPetState("excited");
    setTimeout(() => setPetState((curr) => (curr === "excited" ? "idle" : curr)), 1600);
  };

  return (
    <div className="hud-grid">
      {/* Panel Izquierdo: Mascota HUD */}
      <aside className="hud-panel">
        <div className="hud-header">
          <span>🧬 Tachyon-Neko HUD</span>
          <span className="state-badge">{petState.toUpperCase()}</span>
        </div>

        <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "space-between", padding: 16 }}>
          <LabCatMascot state={petState} onPoke={handlePoke} />

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                className="btn-ghost"
                style={{ flex: 1 }}
                onClick={() => {
                  const next = !muted;
                  setMuted(next);
                  if (next) stopSpeaking();
                }}
              >
                {muted ? "🔇 Voz Silenciada" : "🔊 Voz Activa"}
              </button>
              <button className="btn-ghost" onClick={handlePoke}>
                ⚡ Reaccionar
              </button>
            </div>

            <p style={{ fontSize: 11, color: "var(--text-muted)", lineHeight: 1.4 }}>
              Demo pública segura: sin exposición de API keys ni código backend privado. Arrastra o haz clic en la mascota.
            </p>
          </div>
        </div>
      </aside>

      {/* Panel Central: Chat Terminal */}
      <main className="hud-panel">
        <div className="hud-header">
          <span>⚗️ Terminal de Experimentos</span>
          <button className="btn-ghost" onClick={() => setShowCodeBox((v) => !v)}>
            {showCodeBox ? "Ocultar Código" : "📋 Pegar Código / Apunte"}
          </button>
        </div>

        <div style={{ flex: 1, overflowY: "auto", padding: 16, display: "flex", flexDirection: "column", gap: 10 }}>
          {messages.map((m, idx) => (
            <div
              key={idx}
              style={{
                alignSelf: m.role === "user" ? "flex-end" : "flex-start",
                maxWidth: "84%",
                padding: "10px 14px",
                borderRadius: 12,
                fontSize: 13.5,
                lineHeight: 1.48,
                whiteSpace: "pre-wrap",
                background:
                  m.role === "user"
                    ? "linear-gradient(135deg, rgba(220,38,38,0.28), rgba(249,115,22,0.2))"
                    : "var(--bg-elevated)",
                border:
                  m.role === "user"
                    ? "1px solid rgba(249, 115, 22, 0.45)"
                    : "1px solid rgba(255, 255, 255, 0.08)",
              }}
            >
              {m.content}
            </div>
          ))}
        </div>

        <div style={{ padding: "8px 14px", display: "flex", flexWrap: "wrap", gap: 6, borderTop: "1px solid rgba(255,255,255,0.06)" }}>
          {QUICK_PROMPTS.map((q) => (
            <button key={q} className="btn-ghost" style={{ fontSize: 11 }} onClick={() => sendMessage(q)} disabled={loading}>
              {q}
            </button>
          ))}
        </div>

        {showCodeBox && (
          <div style={{ padding: "8px 14px", borderTop: "1px solid rgba(255,255,255,0.08)" }}>
            <textarea
              value={codeInput}
              onChange={(e) => setCodeInput(e.target.value)}
              placeholder="Pega aquí código fuente o texto para analizar..."
              rows={4}
              style={{
                width: "100%",
                background: "#0a0a10",
                color: "#f4f4f6",
                border: "1px solid var(--border-hud)",
                borderRadius: 8,
                padding: 8,
                fontFamily: "monospace",
                fontSize: 12,
              }}
            />
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage();
          }}
          style={{ display: "flex", gap: 8, padding: 14, borderTop: "1px solid rgba(239,68,68,0.25)" }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Escribe tu consulta para Tachyon-Neko..."
            disabled={loading}
            style={{
              flex: 1,
              background: "#0a0a10",
              color: "#fff",
              border: "1px solid rgba(255,255,255,0.16)",
              borderRadius: 8,
              padding: "9px 12px",
              fontSize: 13.5,
            }}
          />
          <button type="submit" className="btn-hud" disabled={loading}>
            {loading ? "Procesando..." : "Enviar"}
          </button>
        </form>
      </main>

      {/* Panel Derecho: Sandbox de Herramientas */}
      <aside className="hud-panel">
        <div className="hud-header">
          <span>🧪 Sandbox de Herramientas</span>
          {notes.length > 0 && (
            <button className="btn-ghost" onClick={() => setNotes([])}>
              Limpiar
            </button>
          )}
        </div>

        <div style={{ flex: 1, overflowY: "auto", padding: 14, display: "flex", flexDirection: "column", gap: 14 }}>
          <section>
            <h3 style={{ fontSize: 12, color: "var(--orange)", marginBottom: 8 }}>
              📁 Notas Virtuales (localStorage)
            </h3>
            {notes.length === 0 ? (
              <p style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Aún no hay notas. Pídele a Tachyon-Neko que cree una.
              </p>
            ) : (
              notes.map((n) => (
                <div
                  key={n.id}
                  style={{
                    background: "var(--bg-elevated)",
                    border: "1px solid rgba(239,68,68,0.25)",
                    borderRadius: 8,
                    padding: 10,
                    marginBottom: 8,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, fontWeight: 700 }}>
                    <span>{n.titulo}</span>
                    <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>{n.fecha}</span>
                  </div>
                  <pre style={{ marginTop: 6, fontSize: 11.5, whiteSpace: "pre-wrap", color: "#d1d5db" }}>
                    {n.contenido}
                  </pre>
                </div>
              ))
            )}
          </section>

          {analysisLog && (
            <section>
              <h3 style={{ fontSize: 12, color: "var(--crimson-bright)", marginBottom: 6 }}>
                🔍 Último Análisis ({analysisLog.lineas} líneas · {analysisLog.caracteres} chars)
              </h3>
              <pre
                style={{
                  background: "#0a0a10",
                  border: "1px solid rgba(255,255,255,0.1)",
                  borderRadius: 8,
                  padding: 8,
                  fontSize: 11,
                  whiteSpace: "pre-wrap",
                  color: "#fca5a5",
                }}
              >
                {analysisLog.extracto}
              </pre>
            </section>
          )}

          {searchPreviews.length > 0 && (
            <section>
              <h3 style={{ fontSize: 12, color: "var(--orange)", marginBottom: 6 }}>
                🌐 Enlaces Seguros de Búsqueda
              </h3>
              {searchPreviews.map((s) => (
                <a
                  key={s.id}
                  href={s.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    display: "block",
                    padding: "8px 10px",
                    marginBottom: 6,
                    borderRadius: 8,
                    background: "var(--bg-elevated)",
                    border: "1px solid rgba(249,115,22,0.3)",
                    color: "#fed7aa",
                    fontSize: 12,
                    textDecoration: "none",
                  }}
                >
                  🔎 Buscar: {s.query} ↗
                </a>
              ))}
            </section>
          )}
        </div>
      </aside>
    </div>
  );
}
