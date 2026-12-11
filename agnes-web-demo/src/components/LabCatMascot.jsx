import React, { useRef, useState } from "react";

export default function LabCatMascot({ state = "idle", onPoke }) {
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const dragRef = useRef({ active: false, startX: 0, startY: 0, baseX: 0, baseY: 0 });

  const handlePointerDown = (e) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      baseX: offset.x,
      baseY: offset.y,
    };
  };

  const handlePointerMove = (e) => {
    if (!dragRef.current.active) return;
    const dx = Math.max(-70, Math.min(70, dragRef.current.baseX + (e.clientX - dragRef.current.startX)));
    const dy = Math.max(-45, Math.min(45, dragRef.current.baseY + (e.clientY - dragRef.current.startY)));
    setOffset({ x: dx, y: dy });
  };

  const handlePointerUp = (e) => {
    if (!dragRef.current.active) return;
    const moved =
      Math.abs(e.clientX - dragRef.current.startX) +
      Math.abs(e.clientY - dragRef.current.startY);
    dragRef.current.active = false;
    if (moved < 6) {
      onPoke?.();
    }
  };

  const stateClass = `mascot-${state}`;
  const accentColor = state === "excited" ? "#f97316" : "#ef4444";

  return (
    <div
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      style={{
        transform: `translate(${offset.x}px, ${offset.y}px)`,
        cursor: dragRef.current.active ? "grabbing" : "grab",
        userSelect: "none",
        touchAction: "none",
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        padding: "12px",
      }}
      title="Haz clic para interactuar o arrastra la mascota"
    >
      <svg
        width="210"
        height="210"
        viewBox="0 0 200 200"
        className={stateClass}
        aria-label="Mascota gato científico cibernético"
      >
        <defs>
          <radialGradient id="hudGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor={accentColor} stopOpacity="0.28" />
            <stop offset="100%" stopColor="#08080c" stopOpacity="0" />
          </radialGradient>
        </defs>

        <circle cx="100" cy="105" r="88" fill="url(#hudGlow)" />

        {state === "thinking" && (
          <circle
            cx="100"
            cy="105"
            r="82"
            fill="none"
            stroke="#f97316"
            strokeWidth="2"
            strokeDasharray="10 8"
            className="thinking-ring"
          />
        )}

        {/* Cola cibernética */}
        <path
          d="M 142 162 Q 178 148 172 112"
          fill="none"
          stroke="#272736"
          strokeWidth="10"
          strokeLinecap="round"
          className="cat-tail"
        />
        <circle cx="172" cy="112" r="5" fill="#f97316" className="cat-tail" />

        {/* Bata de laboratorio */}
        <path
          d="M 55 178 L 65 134 Q 100 126 135 134 L 145 178 Z"
          fill="#1b1b26"
          stroke="#ef4444"
          strokeWidth="2"
        />
        <path d="M 86 133 L 100 162 L 114 133" fill="none" stroke="#f97316" strokeWidth="2.5" />

        {/* Orejas */}
        <polygon points="52,78 44,32 82,56" fill="#181823" stroke="#ef4444" strokeWidth="2.5" />
        <polygon points="148,78 156,32 118,56" fill="#181823" stroke="#ef4444" strokeWidth="2.5" />
        <polygon points="56,70 50,42 75,58" fill={accentColor} opacity="0.7" />
        <polygon points="144,70 150,42 125,58" fill={accentColor} opacity="0.7" />

        {/* Cabeza */}
        <ellipse cx="100" cy="98" rx="52" ry="44" fill="#14141e" stroke="#ef4444" strokeWidth="2.5" />

        {/* Gafas de laboratorio en la frente */}
        <rect x="58" y="54" width="34" height="18" rx="7" fill="#0d0d14" stroke="#f97316" strokeWidth="2.2" />
        <rect x="108" y="54" width="34" height="18" rx="7" fill="#0d0d14" stroke="#f97316" strokeWidth="2.2" />
        <line x1="92" y1="63" x2="108" y2="63" stroke="#f97316" strokeWidth="2.5" />
        <ellipse cx="75" cy="63" rx="10" ry="4" fill="#f97316" opacity="0.28" />
        <ellipse cx="125" cy="63" rx="10" ry="4" fill="#f97316" opacity="0.28" />

        {/* Ojos */}
        <g className="cat-eyes">
          <ellipse cx="78" cy="100" rx="9" ry="10" fill={state === "excited" ? "#f97316" : "#ef4444"} />
          <ellipse cx="122" cy="100" rx="9" ry="10" fill={state === "excited" ? "#f97316" : "#ef4444"} />
          <circle cx="80" cy="97" r="3" fill="#fff" />
          <circle cx="124" cy="97" r="3" fill="#fff" />
        </g>

        {/* Nariz y boca */}
        <polygon points="96,112 104,112 100,117" fill="#f97316" />
        {state === "talking" ? (
          <ellipse cx="100" cy="124" rx="8" ry="6" fill="#ef4444" className="cat-mouth-talking" />
        ) : state === "excited" ? (
          <path d="M 88 121 Q 100 133 112 121" fill="none" stroke="#f97316" strokeWidth="2.8" strokeLinecap="round" />
        ) : (
          <path d="M 91 122 Q 100 127 109 122" fill="none" stroke="#f4f4f6" strokeWidth="2.2" strokeLinecap="round" />
        )}

        {/* Bigotes HUD */}
        <line x1="36" y1="102" x2="58" y2="106" stroke="#ef4444" strokeWidth="1.5" opacity="0.65" />
        <line x1="34" y1="114" x2="58" y2="114" stroke="#f97316" strokeWidth="1.5" opacity="0.65" />
        <line x1="142" y1="106" x2="164" y2="102" stroke="#ef4444" strokeWidth="1.5" opacity="0.65" />
        <line x1="142" y1="114" x2="166" y2="114" stroke="#f97316" strokeWidth="1.5" opacity="0.65" />
      </svg>
    </div>
  );
}
