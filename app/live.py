"""Authenticated, single-session relay for ElevenLabs Live audio."""
from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import urlencode

from fastapi import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect

SPEECH = "/v1/text-to-dialogue/stream-input"
TRANSCRIBE = "/v1/speech-to-text/realtime"
MODELS = {SPEECH: ("eleven_v4_turbo", "eleven_v4"), TRANSCRIBE: ("scribe_v3_live", "scribe_v2_realtime")}
OPTIONS = {
    SPEECH: {"output_format", "language_code", "inactivity_timeout"},
    TRANSCRIBE: {"audio_format", "commit_strategy", "language_code", "include_timestamps",
                 "include_language_detection", "vad_silence_threshold_secs", "vad_threshold",
                 "min_speech_duration_ms", "min_silence_duration_ms"},
}


def upstream_key():
    return os.environ.get("ELEVENLABS_API_KEY", "").strip()


def public_models():
    if not upstream_key():
        return []
    return [{"id": model, "object": "model", "owned_by": "eleapi",
             "meta": {"upstream_model": model, "modality": "tts" if path == SPEECH else "stt",
                      "transport": "websocket", "endpoint": path, "combination_generation_verified": False}}
            for path, models in MODELS.items() for model in models]


async def stream(socket: WebSocket, path: str):
    key = upstream_key()
    await socket.accept()
    if not key:
        await socket.close(1013, "Live audio is not configured")
        return
    query = dict(socket.query_params)
    voice = query.pop("voice_id", "") if path == SPEECH else ""
    model = query.pop("model_id", MODELS[path][0])
    if model not in MODELS[path] or query.keys() - OPTIONS[path]:
        await socket.close(1008, "Unsupported Live model or option")
        return
    query["model_id"] = model
    url = "wss://api.elevenlabs.io" + path + "?" + urlencode(query)
    code = 1000
    try:
        async with connect(url, additional_headers={"xi-api-key": key}, open_timeout=12, close_timeout=3,
                           max_size=8 * 1024 * 1024, proxy=None) as upstream:
            if voice:
                await upstream.send(json.dumps({"voices": [voice]}))

            async def send():
                while True:
                    frame = json.loads(await socket.receive_text())
                    if not isinstance(frame, dict) or any(k in frame for k in ("xi_api_key", "xi-api-key", "authorization")):
                        raise ValueError("invalid Live input")
                    if voice and "text" in frame:
                        frame["inputs"] = [{"voice_id": voice, "text": frame.pop("text"),
                                            "new_turn": frame.pop("new_turn", False)}]
                    await upstream.send(json.dumps(frame, ensure_ascii=False))

            async def receive():
                async for message in upstream:
                    if isinstance(message, bytes):
                        await socket.send_bytes(message)
                    else:
                        await socket.send_text(message)

            tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except WebSocketDisconnect:
        return
    except (KeyError, ValueError):
        code = 1007
    except Exception:
        # Never forward upstream exception details or credentials, and never replay paid input.
        code = 1011
    await socket.close(code)
