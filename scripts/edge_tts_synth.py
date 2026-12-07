from __future__ import annotations

import asyncio
import io
import wave

import edge_tts
import miniaudio
import numpy as np

EDGE_SPANISH_VOICES = [
    {"id": "es-MX-DaliaNeural", "label": "Español México — Dalia (Femenina)"},
    {"id": "es-MX-JorgeNeural", "label": "Español México — Jorge (Masculina)"},
    {"id": "es-CO-SalomeNeural", "label": "Español Colombia — Salomé (Femenina)"},
    {"id": "es-CO-GonzaloNeural", "label": "Español Colombia — Gonzalo (Masculina)"},
    {"id": "es-ES-ElviraNeural", "label": "Español España — Elvira (Femenina)"},
    {"id": "es-ES-AlvaroNeural", "label": "Español España — Álvaro (Masculina)"},
    {"id": "es-AR-ElenaNeural", "label": "Español Argentina — Elena (Femenina)"},
    {"id": "es-AR-TomasNeural", "label": "Español Argentina — Tomás (Masculina)"},
    {"id": "es-US-PalomaNeural", "label": "Español EE.UU. — Paloma (Femenina)"},
    {"id": "es-US-AlonsoNeural", "label": "Español EE.UU. — Alonso (Masculina)"},
]


def speed_to_edge_rate(speed: float) -> str:
    clamped = max(0.5, min(2.0, float(speed)))
    pct = round((clamped - 1.0) * 100)
    return f"{pct:+d}%"


async def _collect_edge_mp3(text: str, voice: str, rate: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    parts: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            data = chunk.get("data")
            if data:
                parts.append(data)
    return b"".join(parts)


def synthesize_edge_mp3(
    text: str,
    voice: str = "es-MX-DaliaNeural",
    speed: float = 1.0,
) -> bytes:
    rate = speed_to_edge_rate(speed)
    mp3_bytes = asyncio.run(_collect_edge_mp3(text, voice=voice, rate=rate))
    if not mp3_bytes:
        raise RuntimeError(f"Edge TTS devolvió audio vacío para la voz '{voice}'.")
    return mp3_bytes


def synthesize_edge_pcm(
    text: str,
    voice: str = "es-MX-DaliaNeural",
    speed: float = 1.0,
) -> tuple[int, np.ndarray]:
    mp3_bytes = synthesize_edge_mp3(text, voice=voice, speed=speed)
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.FLOAT32,
        nchannels=1,
    )
    pcm = np.asarray(decoded.samples, dtype=np.float32).copy()
    return int(decoded.sample_rate), pcm


def synthesize_edge_wav_bytes(
    text: str,
    voice: str = "es-MX-DaliaNeural",
    speed: float = 1.0,
    volume: float = 1.0,
) -> bytes:
    sample_rate, pcm = synthesize_edge_pcm(text, voice=voice, speed=speed)
    gain = max(0.0, min(1.5, float(volume)))
    scaled = np.clip(pcm * gain, -1.0, 1.0)
    int16_pcm = (scaled * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16_pcm.tobytes())
    return buf.getvalue()
