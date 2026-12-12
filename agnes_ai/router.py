"""Enrutador dinÃ¡mico de modelos (Torre LAN -> Laptop Local -> Oracle Cloud) con escalera de 3 niveles."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import socket
import time
from typing import Any, Callable
import urllib.parse
import urllib.request

import httpx2
from openai import OpenAI

_OLLAMA_TIMEOUT = httpx2.Timeout(15.0, connect=0.8)
_TORRE_HEALTH_CACHE: tuple[bool, float] | None = None
_TORRE_HEALTH_TTL = 45.0


def check_torre_online(host: str = "192.168.0.167", port: int = 11434) -> bool:
    global _TORRE_HEALTH_CACHE
    now = time.monotonic()
    if _TORRE_HEALTH_CACHE is not None:
        status, ts = _TORRE_HEALTH_CACHE
        if now - ts < _TORRE_HEALTH_TTL:
            return status
    try:
        with socket.create_connection((host, port), timeout=0.3):
            _TORRE_HEALTH_CACHE = (True, now)
            return True
    except OSError:
        _TORRE_HEALTH_CACHE = (False, now)
        return False



@dataclass(frozen=True)
class RouteDecision:
    provider: str
    node_name: str
    base_url: str
    model: str
    tier: int | str
    is_code: bool
    num_predict: int
    num_ctx: int | None = None
    client: OpenAI | None = None
    use_oci_sdk: bool = False


class ModelRouter:
    """Gestiona la prioridad de nodos y la escalera de modelos de 3 niveles."""

    NOTICE_THINKING = "Dame un momento, estoy calculando las variables..."
    NOTICE_CODE_DONE = "Listo, ya tienes el resultado en pantalla"

    def __init__(self) -> None:
        self.node_name = os.getenv("NODE_NAME", "laptop").strip().lower()
        self.torre_url = os.getenv(
            "OLLAMA_TORRE_URL",
            os.getenv("OLLAMA_REMOTE_URL", "http://192.168.0.167:11434"),
        ).strip().rstrip("/")
        parsed_torre = urllib.parse.urlparse(self.torre_url)
        self.torre_host = parsed_torre.hostname or "192.168.0.167"
        self.torre_port = parsed_torre.port or 11434

        self.local_url = os.getenv(
            "OLLAMA_LOCAL_URL",
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        ).strip().rstrip("/")

        self.tier1_model = os.getenv("OLLAMA_TIER1_MODEL", os.getenv("OLLAMA_FAST_MODEL", "llama3.2:latest")).strip()
        self.tier2_chat_model = os.getenv("OLLAMA_TIER2_CHAT_MODEL", "qwen2.5:7b").strip()
        self.tier2_code_model = os.getenv("OLLAMA_TIER2_CODE_MODEL", os.getenv("OLLAMA_HEAVY_MODEL", "qwen2.5-coder:7b")).strip()
        self.tier3_chat_model = os.getenv("OLLAMA_TIER3_CHAT_MODEL", os.getenv("OLLAMA_REMOTE_CHAT_MODEL", "qwen2.5:14b")).strip()
        self.tier3_code_model = os.getenv("OLLAMA_TIER3_CODE_MODEL", os.getenv("OLLAMA_REMOTE_MODEL", "qwen2.5-coder:14b")).strip()

        self.oci_enabled = os.getenv("OCI_GENAI_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
        self.oci_api_base_url = os.getenv("OCI_API_BASE_URL", "").strip().rstrip("/")
        self.oci_api_key = os.getenv("OCI_API_KEY", "").strip()
        self.oci_model_id = os.getenv("OCI_MODEL_ID", "").strip()
        self.oci_config_file = os.getenv("OCI_CONFIG_FILE", "").strip()
        self.oci_compartment_id = os.getenv("OCI_COMPARTMENT_ID", "").strip()
        self.gemini_news_model = os.getenv("GEMINI_NEWS_MODEL", "gemini-2.5-flash").strip()
        self.gemini_web_grounding_enabled = (
            os.getenv("ENABLE_GEMINI_WEB_GROUNDING", "true").strip().lower()
            in ("1", "true", "yes", "on")
        )

    @staticmethod
    def probe_ollama(base_url: str, timeout: float) -> set[str]:
        if not base_url:
            return set()
        try:
            tags_url = f"{base_url.rstrip('/')}/api/tags"
            req = urllib.request.Request(tags_url, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return set()
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return {
                    str(m.get("name", "")).strip()
                    for m in data.get("models", [])
                    if isinstance(m, dict) and m.get("name")
                }
        except Exception:
            return set()

    NOTICE_WEB = "Revisando los datos en la red..."

    @staticmethod
    def is_news_query(text: str) -> bool:
        low = text.lower()
        cues = (
            "novedad", "noticia", "actualidad", "esta semana", "hoy en",
            "quÃ© pasÃ³", "que paso", "Ãºltimo de", "ultimo de", "lanzÃ³", "lanzo",
            "anunciÃ³", "anuncio", "recientes",
        )
        return any(c in low for c in cues)

    @staticmethod
    def classify_tier(user_message: str, es_voz: bool = False) -> tuple[int, bool]:
        """Devuelve (tier, is_code) segÃºn la complejidad del mensaje."""
        q = user_message.lower()
        code_kw = (
            "cÃ³digo", "codigo", "script", "python", "javascript", "typescript",
            "funciÃ³n", "funcion", "clase", "api", "sql", "arquitectura", "refactor",
            "programa", "html", "css", "react", "json", "regex", "```",
        )
        complex_kw = (
            "proyecto", "sistema", "mÃ³dulo", "modulo", "diseÃ±a", "disena",
            "implementa", "migra", "integra", "end-to-end", "completo",
        )
        analysis_kw = (
            "error", "bug", "depurar", "debug", "traceback", "excepciÃ³n", "excepcion",
            "por quÃ©", "por que", "analiza", "explica", "compara", "resume",
        )

        is_code = any(k in q for k in code_kw)
        if not is_code and ModelRouter.is_news_query(q):
            return 1, False
        if any(k in q for k in complex_kw) or len(user_message) > 260 or (is_code and len(user_message) > 120):
            return 3, is_code
        if is_code or any(k in q for k in analysis_kw) or (not es_voz and len(user_message) > 110):
            return 2, is_code
        return 1, False

    def _pick_model_for_tier(self, tier: int, is_code: bool, available: set[str]) -> str:
        if tier == 1:
            candidates = [self.tier1_model, self.tier2_chat_model]
        elif tier == 2:
            primary = self.tier2_code_model if is_code else self.tier2_chat_model
            fallback = self.tier2_chat_model if is_code else self.tier2_code_model
            candidates = [primary, fallback, self.tier1_model]
        else:
            primary = self.tier3_code_model if is_code else self.tier3_chat_model
            fallback = self.tier3_chat_model if is_code else self.tier3_code_model
            candidates = [primary, fallback, self.tier2_code_model, self.tier2_chat_model, self.tier1_model]

        for model in candidates:
            if model and (not available or model in available):
                return model
        return next(iter(available), candidates[0])

    def resolve_route(self, user_message: str, es_voz: bool = False) -> RouteDecision | None:
        """Resuelve el nodo activo siguiendo la prioridad Torre -> Local -> Oracle Cloud."""
        tier, is_code = self.classify_tier(user_message, es_voz=es_voz)
        num_predict = {1: 140, 2: 700, 3: 2048}[tier]

        if self.node_name == "laptop" and tier == 1:
            target_url = "http://127.0.0.1:11434"
            return RouteDecision(
                provider="ollama_local",
                node_name="laptop",
                base_url=target_url,
                model=self.tier1_model or "llama3.2:latest",
                tier=1,
                is_code=False,
                num_predict=num_predict,
                client=OpenAI(base_url=f"{target_url}/v1", api_key="ollama", timeout=_OLLAMA_TIMEOUT, max_retries=0),
            )

        if check_torre_online(self.torre_host, self.torre_port):
            torre_models = self.probe_ollama(self.torre_url, timeout=0.4)
            if torre_models:
                model = self._pick_model_for_tier(tier, is_code, torre_models)
                num_ctx = 16384 if tier == 3 else None
                return RouteDecision(
                    provider="ollama_torre",
                    node_name="torre",
                    base_url=self.torre_url,
                    model=model,
                    tier=tier,
                    is_code=is_code,
                    num_predict=num_predict,
                    num_ctx=num_ctx,
                    client=OpenAI(base_url=f"{self.torre_url}/v1", api_key="ollama", timeout=_OLLAMA_TIMEOUT, max_retries=0),
                )

        local_models = self.probe_ollama(self.local_url, timeout=0.3)
        if local_models:
            model = self._pick_model_for_tier(tier, is_code, local_models)
            num_ctx = 4096 if tier == 3 else None
            return RouteDecision(
                provider="ollama_local",
                node_name="laptop",
                base_url=self.local_url,
                model=model,
                tier=tier,
                is_code=is_code,
                num_predict=num_predict,
                num_ctx=num_ctx,
                client=OpenAI(base_url=f"{self.local_url}/v1", api_key="ollama", timeout=_OLLAMA_TIMEOUT, max_retries=0),
            )

        if self.oci_enabled:
            if self.oci_api_base_url and self.oci_api_key and self.oci_model_id:
                return RouteDecision(
                    provider="oracle_cloud",
                    node_name="oci",
                    base_url=self.oci_api_base_url,
                    model=self.oci_model_id,
                    tier=tier,
                    is_code=is_code,
                    num_predict=num_predict,
                    client=OpenAI(base_url=self.oci_api_base_url, api_key=self.oci_api_key, timeout=_OLLAMA_TIMEOUT, max_retries=0),
                )
            if self.oci_config_file and self.oci_compartment_id and self.oci_model_id:
                return RouteDecision(
                    provider="oracle_cloud_sdk",
                    node_name="oci",
                    base_url="oci-sdk",
                    model=self.oci_model_id,
                    tier=tier,
                    is_code=is_code,
                    num_predict=num_predict,
                    use_oci_sdk=True,
                )

        return None

    def ask_oci_sdk(self, system_prompt: str, user_message: str, max_tokens: int) -> str:
        """Respaldo mediante SDK oficial de Oracle Cloud (oci)."""
        import oci  # type: ignore

        config = oci.config.from_file(self.oci_config_file)
        endpoint = os.getenv(
            "OCI_ENDPOINT",
            f"https://inference.generativeai.{config.get('region', 'us-chicago-1')}.oci.oraclecloud.com",
        )
        client = oci.generative_ai_inference.GenerativeAiInferenceClient(
            config=config,
            service_endpoint=endpoint,
        )
        chat_detail = oci.generative_ai_inference.models.ChatDetails(
            compartment_id=self.oci_compartment_id,
            serving_mode=oci.generative_ai_inference.models.OnDemandServingMode(
                model_id=self.oci_model_id
            ),
            chat_request=oci.generative_ai_inference.models.GenericChatRequest(
                messages=[
                    oci.generative_ai_inference.models.Message(
                        role="SYSTEM",
                        content=[oci.generative_ai_inference.models.TextContent(text=system_prompt)],
                    ),
                    oci.generative_ai_inference.models.Message(
                        role="USER",
                        content=[oci.generative_ai_inference.models.TextContent(text=user_message)],
                    ),
                ],
                max_tokens=max_tokens,
            ),
        )
        resp = client.chat(chat_detail)
        choices = resp.data.chat_response.choices
        if choices and choices[0].message.content:
            return choices[0].message.content[0].text.strip()
        raise RuntimeError("Respuesta vacÃ­a de Oracle Cloud GenAI SDK")

    @staticmethod
    def emit_tier_notices(
        decision: RouteDecision,
        reply: str,
        on_chat_notice: Callable[[str], None] | None = None,
        on_voice_notice: Callable[[str], None] | None = None,
        emit_done: bool = False,
    ) -> None:
        if not isinstance(decision.tier, int) or decision.tier < 2:
            return
        if not emit_done:
            if on_chat_notice:
                on_chat_notice(ModelRouter.NOTICE_THINKING)
            if on_voice_notice:
                on_voice_notice(ModelRouter.NOTICE_THINKING)
        elif decision.is_code and len(reply) > 350 and on_voice_notice:
            on_voice_notice(ModelRouter.NOTICE_CODE_DONE)

    def ask_gemini_web_grounding(self, system_prompt: str, user_message: str) -> str | None:
        """Consulta rápida de noticias usando Gemini Flash con Google Search Grounding (timeout 10s)."""
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not self.gemini_web_grounding_enabled or not api_key or api_key == "tu_api_key_aqui":
            return None
        try:
            from google import genai
            from google.genai import types as genai_types

            client = genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(timeout=10_000),
            )
            resp = client.models.generate_content(
                model=self.gemini_news_model,
                contents=user_message,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    tools=[{"google_search": {}}],
                    temperature=0.4,
                ),
            )
            text = (getattr(resp, "text", None) or "").strip()
            return text or None
        except Exception:
            return None
