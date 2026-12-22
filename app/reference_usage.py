"""Report only the finalized uploads bound to the successful generation."""
import math
from typing import Any

from .reference_video import URL_PREFIX


def receipt(assets: dict) -> list[dict] | None:
    rows = []
    for video in assets["videos"]:
        seconds = video.get("duration")
        asset = video.get("content_asset_id")
        if (video.get("status") != "finalized" or not isinstance(asset, str) or not asset
                or type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0):
            return None
        rows.append({"id": asset, "seconds": seconds})
    return rows


def billing_usage(task: dict[str, Any]) -> dict | None:
    normalized = task.get("normalized") or {}
    if task.get("status") != "succeeded" or normalized.get("kind") == "image":
        return None
    rows = (normalized.get("_cost_evidence") or {}).get("video_receipts")
    videos = normalized.get("videos")
    body = (task.get("upstream_request") or {}).get("body") or {}
    params = body.get("model_parameters")
    if (not isinstance(rows, list) or not isinstance(videos, list) or len(videos) != len(rows)
            or not isinstance(params, dict) or not body.get("model_id")
            or body["model_id"] != normalized.get("upstream_model")):
        return None
    refs = params.get("reference_videos", [])
    if "source_video" in params:
        if "reference_videos" in params:
            return None
        refs = [params["source_video"]]
    seconds = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
            return None
        value = row.get("seconds")
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            return None
        seconds.append(value)
    if refs != [{"content_asset_id": row["id"]} for row in rows]:
        return None
    if normalized.get("fixed_reference_video"):
        default = (normalized.get("default_reference_video") or {}).get("url")
        if not isinstance(default, str) or not default.startswith(URL_PREFIX) or videos != [default]:
            return None
        seconds = []
    if (normalized.get("prompt_reference_counts") or {}).get("videos") != len(seconds):
        return None
    total = round(math.fsum(seconds), 6)
    if seconds and total <= 0:
        return None
    return {"version": 1, "input_video_seconds": total,
            "input_video_seconds_source": "verified" if seconds else "none"}
