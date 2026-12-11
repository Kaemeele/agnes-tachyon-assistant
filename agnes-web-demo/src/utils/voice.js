// Síntesis de voz gratuita en el navegador usando window.speechSynthesis

const PREFERRED_LOCALES = ["es-MX", "es-US", "es-419", "es-CO", "es-AR", "es"];

function pickSpanishVoice() {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    return null;
  }
  const voices = window.speechSynthesis.getVoices() || [];
  for (const locale of PREFERRED_LOCALES) {
    const match = voices.find((v) =>
      v.lang.toLowerCase().startsWith(locale.toLowerCase())
    );
    if (match) return match;
  }
  return voices.find((v) => v.lang.toLowerCase().includes("es")) || null;
}

export function cleanTextForSpeech(text) {
  return text
    .replace(/```[\s\S]*?```/g, " Revisa el código en el panel. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 360);
}

export function stopSpeaking() {
  if (typeof window !== "undefined" && "speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}

export function speakText(text, { muted = false, onStart, onEnd } = {}) {
  if (muted || typeof window === "undefined" || !("speechSynthesis" in window)) {
    onEnd?.();
    return;
  }
  const cleaned = cleanTextForSpeech(text);
  if (!cleaned) {
    onEnd?.();
    return;
  }

  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(cleaned);
  const voice = pickSpanishVoice();
  if (voice) {
    utterance.voice = voice;
    utterance.lang = voice.lang;
  } else {
    utterance.lang = "es-MX";
  }
  utterance.rate = 1.08;
  utterance.pitch = 1.05;

  utterance.onstart = () => onStart?.();
  utterance.onend = () => onEnd?.();
  utterance.onerror = () => onEnd?.();

  window.speechSynthesis.speak(utterance);
}
