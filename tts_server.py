"""Servidor HTTP local ligero para síntesis de voz en español con F5-TTS."""

from __future__ import annotations

import os
import tempfile
import threading
from contextlib import asynccontextmanager

import soundfile as sf
import torch
import torchaudio
import uvicorn
from f5_tts.api import F5TTS
from fastapi import FastAPI, HTTPException, Response
from huggingface_hub import hf_hub_download
from pydantic import BaseModel


def _sf_torchaudio_load(uri, *args, **kwargs):
    data, sr = sf.read(str(uri), dtype="float32", always_2d=True)
    return torch.from_numpy(data.T.copy()), sr


def _sf_torchaudio_save(uri, src, sample_rate, *args, **kwargs):
    arr = src.detach().cpu().numpy()
    if arr.ndim == 2:
        arr = arr.T
    sf.write(str(uri), arr, int(sample_rate))


# torchaudio >= 2.11 requiere torchcodec/FFmpeg por defecto; soundfile evita esa dependencia en Windows.
torchaudio.load = _sf_torchaudio_load
torchaudio.save = _sf_torchaudio_save

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REF_AUDIO_PATH = os.path.join(BASE_DIR, "assets", "agnes_ref_es.wav")
REF_TEXT = "Interesante, veamos cómo reacciona mi querido conejillo de indias."

HF_REPO_ID = "jpgallegoar/F5-Spanish"
HF_CKPT_FILE = "model_1250000.safetensors"
HF_VOCAB_FILE = "vocab.txt"

_tts_model: F5TTS | None = None
_infer_lock = threading.Lock()


class TTSRequest(BaseModel):
    text: str


def _ensure_model_loaded() -> F5TTS:
    global _tts_model
    if _tts_model is not None:
        return _tts_model
    if not os.path.exists(REF_AUDIO_PATH):
        raise FileNotFoundError(f"Audio de referencia no encontrado: {REF_AUDIO_PATH}")

    print(f"[F5-TTS] Descargando/cargando checkpoint {HF_REPO_ID} ({HF_CKPT_FILE})...", flush=True)
    ckpt_path = hf_hub_download(repo_id=HF_REPO_ID, filename=HF_CKPT_FILE)
    vocab_path = hf_hub_download(repo_id=HF_REPO_ID, filename=HF_VOCAB_FILE)
    _tts_model = F5TTS(
        model="F5TTS_Base",
        ckpt_file=ckpt_path,
        vocab_file=vocab_path,
    )
    print(f"[F5-TTS] Modelo listo en {getattr(_tts_model, 'device', 'auto')}.", flush=True)
    return _tts_model


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _ensure_model_loaded()
    yield


app = FastAPI(title="Agnes F5-TTS Local Server", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok" if _tts_model is not None else "loading"}


@app.post("/tts")
def synthesize(req: TTSRequest) -> Response:
    if _tts_model is None:
        raise HTTPException(status_code=503, detail="Modelo F5-TTS aún cargando.")

    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="El campo 'text' no puede estar vacío.")

    fd, tmp_wav = tempfile.mkstemp(suffix=".wav", prefix="f5tts_")
    os.close(fd)
    try:
        with _infer_lock:
            _tts_model.infer(
                ref_file=REF_AUDIO_PATH,
                ref_text=REF_TEXT,
                gen_text=text,
                nfe_step=12,
                cross_fade_duration=0.15,
                speed=1.0,
                file_wave=tmp_wav,
            )
        with open(tmp_wav, "rb") as fh:
            wav_bytes = fh.read()
        return Response(content=wav_bytes, media_type="audio/wav")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if os.path.exists(tmp_wav):
            try:
                os.remove(tmp_wav)
            except OSError:
                pass


if __name__ == "__main__":
    _ensure_model_loaded()
    uvicorn.run(app, host="127.0.0.1", port=9881, log_level="info")
