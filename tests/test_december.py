import asyncio
import importlib
import json
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import live
from app.catalog import MODELS, normalize_request
from app.client import build_submit_body
from app.reference_usage import billing_usage, receipt
from app.store import Store


def prepare(model, **kwargs):
    normalized = normalize_request({"model": model, "prompt": "clouds", **kwargs})
    assets = {kind: [{"content_asset_id": f"{kind}-{i}", "status": "finalized", "duration": 2.25 + i}
                     for i, _ in enumerate(normalized[kind])] for kind in ("images", "videos", "audios")}
    return normalized, assets, build_submit_body(normalized, assets)


@pytest.mark.parametrize("model", [key for key, spec in MODELS.items() if spec.supported])
def test_each_route_constructs_native_request(model):
    spec = MODELS[model]
    kwargs = {}
    if spec.family in {"muse_edit", "muse_extend"}:
        kwargs["video_url"] = "https://example.org/a.mp4"
    if spec.family == "upscale":
        kwargs["image_url"] = "https://example.org/img.jpg"
    norm, assets, body = prepare(model, **kwargs)
    assert body["model_id"] == spec.upstream_model
    params = body["model_parameters"]
    assert ("duration_secs" in params) != spec.image
    if spec.image:
        assert not {"generate_audio", "reference_images", "seed"} & params.keys()
    if "resolution" in params:
        assert params["resolution"].lower() == spec.resolution.lower()
    assert all(len(assets[k]) <= v for k, v in spec.limits.items())


@pytest.mark.parametrize(("model", "args"), [
    ("sd-2-6", {"resolution": "480p"}), ("sd-2-6-flash", {"resolution": "4k"}),
    ("sd-2-5-flash", {"duration": 31}), ("happywan", {"duration": 46}),
    ("magi-2", {"duration": 6}), ("muse-video-2", {"video_url": "v"}),
    ("flux-3-max-video", {"video_url": "v"}), ("flux-3-video", {"video_url": "v", "image_url": "x"}),
    ("kling-4.0-flash", {"first_frame": "i", "last_frame": "ii"}),
    ("kling-pre-4.5-480p", {"video_url": "v"}), ("nano-banana-2.1", {"resolution": "8K"}),
    ("ideogram-4.6", {"resolution": "4K", "quality": "very_low"}),
    ("recraft-v4.1", {"image_url": "x"}), ("krea-3", {"reasoning": "high"}),
    ("nano-banana-3-upscale", {}), ("sd-2-5", {"video_url": "ele2api-internal://default-reference-video"}),
])
def test_disallow_incompatible_inputs(model, args):
    with pytest.raises(ValueError):
        prepare(model, **args)


def test_frame_roles_and_native_shapes():
    content = [{"type": "image_url", "role": side + "_frame", "image_url": {"url": side}}
               for side in ("last", "first")]
    norm, _, body = prepare("kling-pre-4.5-480p", content=content, duration=45)
    assert norm["images"] == ["first", "last"] and body["model_id"] == "kling-4.5-preview-draft"
    assert body["model_parameters"] == {"aspect_ratio": "auto", "resolution": "480p", "duration_secs": 45,
                                        "start_frame": {"content_asset_id": "images-0"},
                                        "end_frame": {"content_asset_id": "images-1"}}
    assert not prepare("sd-2-5", content=content)[0]["fixed_reference_video"]
    assert prepare("magi-2")[2]["model_parameters"] == {
        "aspect_ratio": "16:9", "generate_audio": True, "duration_secs": 5}
    params = prepare("gemini-omni-1.2-flash", image_url="i", video_url="v")[2]["model_parameters"]
    assert set(params) == {"aspect_ratio", "resolution", "images", "reference_videos"}
    params = prepare("nano-banana-3", resolution="8k", video_url="v", thinking_level="high")[2]["model_parameters"]
    assert params["resolution"] == "8K" and "reference_videos" in params and "images" not in params
    assert prepare("gpt-image-2.6-flare", background="transparent")[2]["model_parameters"] == {
        "aspect_ratio": "16:9", "images": [], "quality": "high", "background": "transparent", "resolution": "1K"}
    assert prepare("nano-banana-3-upscale", prompt="", image_url="i")[2]["model_parameters"] == {
        "image": {"content_asset_id": "images-0"}, "resolution": "2K"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("ELE_API_KEY", "gateway")
    monkeypatch.setenv("ELE_ADMIN_TOKEN", "admin")
    monkeypatch.setenv("ELE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    main = importlib.import_module("app.main")
    monkeypatch.setattr(main, "API_KEY", "gateway")
    monkeypatch.setattr(main, "store", Store(str(tmp_path / "receipt.db")))
    return TestClient(main.app, headers={"Authorization": "Bearer gateway"}), main


@pytest.mark.parametrize(("model","urls","seconds"), [
    ("sd-2-5", [], 0), ("sd-2-6", [], 0), ("sd-2-6", ["a", "b"], 5.5), ("flux-3-video", ["a"], 2.25)])
def test_persisted_receipts_match_both_success_routes(api, model, urls, seconds):
    client, main = api
    kwargs = {"video_urls": urls, "input_video_seconds": 999, "billing_usage": {"input_video_seconds": 999}}
    norm, assets, body = prepare(model, **kwargs)
    db = main.store
    db.create_task("t", kwargs, norm)
    db.update_task("t", {"cost_evidence": {"video_receipts": receipt(assets)}})
    db.update_task("t", {"upstream_request": {"body": body}, "cost_evidence": {"quoted": 30}})
    assert billing_usage(db.task("t")) is None
    task = db.update_task("t", {"status": "succeeded", "cost_evidence": {"charged": 28}})
    for path in ("/v1/videos/t", "/api/v3/contents/generations/tasks/t"):
        response = client.get(path).json()
        assert response["billing_usage"] == {"version": 1, "input_video_seconds": seconds,
                                              "input_video_seconds_source": "verified" if seconds else "none"}
        assert response["credits_consumed"] == 28
    task["upstream_request"]["body"]["model_parameters"]["reference_videos"] = [{"content_asset_id": "wrong"}]
    assert billing_usage(task) is None
    task["normalized"]["_cost_evidence"] = {"reference_seconds": 999}
    assert billing_usage(task) is None


@pytest.mark.parametrize("duration", [True, None, 0, -1, float("nan"), float("inf")])
def test_partial_or_invalid_receipts_are_untrusted(duration):
    norm, assets, body = prepare("sd-2-6", video_urls=["a", "b"])
    assets["videos"][1]["duration"] = duration
    assert receipt(assets) is None


def test_image_api_and_disabled_live(api, monkeypatch):
    client, main = api
    models = client.get("/v1/models").json()["data"]
    assert not any(m["id"] in ("vidu-q4", "scribe_v3_live") for m in models)
    assert client.post("/v1/videos", json={"model": "krea-3"}).status_code == 422
    assert client.post("/v1/images/generations", json={"model": "sd-2-6"}).status_code == 422
    def create(body, **kwargs):
        main.store.create_task("pic", body, normalize_request(body))
        return main.service.public_task(main.store.update_task("pic", {"status": "succeeded", "result_urls": ["url"]}))
    monkeypatch.setattr(main.service, "create", create)
    result = client.post("/v1/images/generations", json={"model": "krea-3", "prompt": "sea"}).json()
    assert result == client.get("/v1/images/pic").json()
    assert result["object"] == "image" and result["data"] == [{"type": "image", "url": "url"}]
    assert "billing_usage" not in result
    with client.websocket_connect(live.SPEECH) as ws:
        assert ws.receive()["code"] == 1013


@pytest.mark.parametrize("speech", [True, False])
def test_live_full_duplex_and_private_upstream_header(api, monkeypatch, speech):
    client, main = api
    monkeypatch.setenv("ELEVENLABS_API_KEY", "upstream")
    sent = []
    @asynccontextmanager
    async def connect(url, **kwargs):
        assert url.startswith("wss://api.elevenlabs.io" + (live.SPEECH if speech else live.TRANSCRIBE))
        assert ("eleven_v4_turbo" if speech else "scribe_v3_live") in url
        assert kwargs["additional_headers"] == {"xi-api-key": "upstream"}
        done = asyncio.Event()
        class Socket:
            async def send(self, text):
                sent.append(json.loads(text))
                if len(sent) == (2 if speech else 1):
                    done.set()
            async def __aiter__(self):
                await done.wait()
                yield json.dumps({"audio": "YQ==", "is_final": True} if speech else {
                    "message_type": "committed_transcript", "text": "hi"})
        yield Socket()
    monkeypatch.setattr(live, "connect", connect)
    path = "/v1/audio/speech/live?voice_id=voice" if speech else "/v1/audio/transcriptions/live"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(path, headers={"Authorization": "Bearer wrong"}):
            pass
    with client.websocket_connect(path) as ws:
        ws.send_json({"text": "hi", "flush": True} if speech else {
            "message_type": "input_audio_chunk", "audio_base_64": "YQ==", "commit": True, "sample_rate": 16000})
        result = ws.receive_json()
        if speech:
            assert result["is_final"] and sent[0] == {"voices": ["voice"]}
            assert sent[1]["inputs"][0]["voice_id"] == "voice"
        else:
            assert result["text"] == "hi" and sent[0]["commit"]
    assert "upstream" not in str(sent)
