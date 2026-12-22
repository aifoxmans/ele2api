"""Observed ElevenLabs capabilities and documented model input requirements."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from .reference_video import reference_url


@dataclass(frozen=True)
class ModelSpec:
    id: str
    upstream_model: str
    resolution: str
    family: str
    inferred_alias: str = ""
    supported: bool = True

    @property
    def image(self) -> bool:
        return self.family in IMAGE_RATIOS

    @property
    def fixed(self) -> bool:
        return self.id.endswith(("-1080p", "-480p", "-540p", "-4k", "-preview", "-768p", "-360p", "-draft"))

    @property
    def durations(self) -> list[int]:
        if self.image:
            return []
        if self.family == "magi":
            return [4, 5, 10, 15, 20, 30]
        return list(range(self.min_duration, self.max_duration + 1))

    @property
    def limits(self) -> dict[str, int]:
        if self.family in VARIANTS:
            return dict(zip(("images", "videos", "audios"), VARIANTS[self.family].limits))
        return dict({"2.0": {"images": 9, "videos": 3, "audios": 3},
                     "2.5": {"images": 30, "videos": 10, "audios": 10},
                     "wan": {"images": 10, "videos": 5, "audios": 5},
                     "minimax": {"images": 9, "videos": 3, "audios": 3},
                     "kling": {"images": 10, "videos": 5, "audios": 0},
                     "vidu": {"images": 15, "videos": 0, "audios": 3}}[self.family])

    @property
    def max_duration(self) -> int:
        if self.family in VARIANTS:
            return VARIANTS[self.family].max_duration
        return {"2.0": 15, "2.5": 30, "wan": 30, "minimax": 15, "kling": 30, "vidu": 16}[self.family]

    @property
    def min_duration(self) -> int:
        if self.family in VARIANTS:
            return VARIANTS[self.family].min_duration
        return {"wan": 2, "kling": 3, "vidu": 3, "minimax": 5}.get(self.family, 4)

    @property
    def resolutions(self) -> tuple[str, ...]:
        if self.family in VARIANTS:
            return VARIANTS[self.family].resolutions
        if self.family == "2.0":
            return ("480p", "720p") if self.upstream_model.endswith(("-fast", "-mini")) else ("480p", "720p", "1080p", "4k")
        return {"2.5": ("480p", "720p", "1080p", "4k"), "wan": ("480p", "720p", "1080p"),
                "minimax": ("480p", "768p", "2k", "4k"), "kling": ("720p", "1080p"),
                "vidu": ("540p", "720p", "1080p", "2k", "4k")}[self.family]

    @property
    def ratios(self) -> set[str]:
        if self.family in VARIANTS:
            return VARIANTS[self.family].ratios
        if self.family == "kling":
            return {"21:9", "16:9", "1:1", "9:16"}
        if self.family == "vidu":
            return {"16:9", "1:1", "9:16", "4:3", "3:4"}
        if self.family == "wan":
            return {"16:9", "4:3", "1:1", "3:4", "9:16"}
        return {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}

    @property
    def material_constraints(self) -> dict[str, Any]:
        if self.family in {"happy", "magi"}:
            maximum = self.max_duration
            return {k: {"min_duration": 2, "max_duration": maximum, "max_total_duration": maximum}
                    for k in ("videos", "audios")}
        if self.family in {"muse", "muse_edit", "muse_extend"}:
            return {"audios": {"max_duration": 30}, "videos": {"min_duration": 4, "max_total_duration": 30}}
        if self.family in {"flux", "omni", "omni_draft", "banana3"}:
            return {"videos": {"max_duration": {"flux": 15, "banana3": 60.1}.get(self.family, 10.1)}}
        if self.family == "kling_flash":
            return MODELS["kling-4.0"].material_constraints
        if self.family in {"2.0", "2.5", "sd26", "sd26flash", "sd25flash", "sd25draft"}:
            maximum = 15.1 if self.family == "2.0" else 30.1
            # Seedance requires each audio clip to be at least two seconds:
            # https://docs.volcengine.com/docs/ark/create-video-generation-task-api?lang=zh
            return {"videos": {"max_duration": maximum, "min_total_duration": 2, "max_total_duration": maximum},
                    "audios": {"min_duration": 2, "max_duration": maximum, "max_total_duration": maximum}}
        if self.family == "minimax":
            return {"videos": {"min_duration": 2, "max_duration": 15.1, "max_total_duration": 15.1},
                    "audios": {"min_duration": 2, "max_duration": 15.1, "max_total_duration": 15.1}}
        if self.family == "wan":
            return {kind: {"max_duration": 15, "max_total_duration": 15} for kind in ("videos", "audios")}
        if self.family == "kling":
            return {"videos": {"min_duration": 3, "max_duration": 30.05, "max_total_duration": 30,
                               "min_dimension": 700, "min_aspect_ratio": 0.4, "max_aspect_ratio": 2.5}}
        return {}


MODELS = {spec.id: spec for spec in (
    ModelSpec("sd-2-0", "bytedance-seedance-v2-us", "720p", "2.0"),
    ModelSpec("sd-2-0-1080p", "bytedance-seedance-v2-us", "1080p", "2.0"),
    ModelSpec("sd-2-0-4k", "bytedance-seedance-v2-us", "4k", "2.0"),
    ModelSpec("sd-2-0-fast", "bytedance-seedance-v2-fast", "720p", "2.0"),
    ModelSpec("sd-2-0-mini", "bytedance-seedance-v2-mini", "720p", "2.0"),
    ModelSpec("sd-2-5", "bytedance-seedance-v2.5-us", "720p", "2.5"),
    ModelSpec("sd-2-5-480p", "bytedance-seedance-v2.5-us", "480p", "2.5"),
    ModelSpec("sd-2-5-1080p", "bytedance-seedance-v2.5-us", "1080p", "2.5"),
    ModelSpec("sd-2-5-480p-preview", "bytedance-seedance-v2.5-us", "480p", "2.5",
              "Compatibility alias for current Seedance 2.5 480p; no separate preview model was observed."),
    ModelSpec("wan-3.0", "wan-3.0", "720p", "wan"),
    ModelSpec("wan-3.0-480p", "wan-3.0", "480p", "wan"),
    ModelSpec("wan-3.0-1080p", "wan-3.0", "1080p", "wan"),
    ModelSpec("minimax-h3-768p", "minimax-h3", "768p", "minimax"),
    ModelSpec("kling-4.0", "kling-4", "720p", "kling"),
    ModelSpec("kling-4.0-1080p", "kling-4", "1080p", "kling"),
    ModelSpec("vidu-q4", "", "720p", "vidu", "No Vidu Q4 upstream mapping was observed.", False),
    ModelSpec("vidu-q4-540p", "", "540p", "vidu", "No Vidu Q4 upstream mapping was observed.", False),
)}

RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}
PHOTO = RATIOS | {"3:2", "5:4", "4:5", "2:3"}
RECRAFT = (PHOTO - {"21:9"}) | {"2:1", "14:10", "10:14", "6:10", "1:2"}
WIDE = PHOTO | {"8:1", "4:1", "1:4", "1:8"}
IMAGE_RATIOS = {"gpt": PHOTO | {"3:1", "2:1", "1:2", "1:3"}, "banana3": WIDE, "banana21": WIDE,
                "flux_image": PHOTO | {"2:1", "7:5", "5:7", "1:2"}, "muse_image": PHOTO,
                "seedream": RATIOS - {"21:9"}, "seedream_pro": RATIOS - {"21:9"},
                "krea": PHOTO, "banana_lite": PHOTO, "upscale": {"auto"},
                "recraft": RECRAFT, "recraft_flash": RECRAFT, "vector": RECRAFT - {"16:9", "9:16"},
                "ideogram": (PHOTO - {"21:9"}) | {"2:1", "16:10", "10:16", "1:2"}}


@dataclass(frozen=True)
class Variant:
    resolutions: tuple[str, ...]
    limits: tuple[int, int, int]
    min_duration: int
    max_duration: int
    prompt_limit: int
    ratios: set[str]


def video(tiers, limits, minimum, maximum, prompt, ratios=RATIOS):
    return Variant(tuple(tiers.split()), limits, minimum, maximum, prompt, ratios)


VARIANTS = {
    "sd26": video("720p 1080p 4k", (30, 10, 10), 4, 30, 12000),
    "sd26flash": video("720p 1080p", (10, 5, 5), 4, 30, 12000),
    "sd25flash": video("720p 480p", (10, 5, 5), 4, 30, 12000),
    "sd25draft": video("480p", (30, 10, 10), 4, 30, 12000),
    "happy": video("720p 480p 1080p", (50, 10, 10), 2, 45, 20000),
    "kling_flash": video("720p", (10, 5, 0), 3, 20, 2500, {"21:9", "16:9", "1:1", "9:16"}),
    "kling_preview": video("1080p", (2, 0, 0), 3, 45, 22000),
    "kling_draft": video("480p", (2, 0, 0), 3, 45, 22000),
    "magi": video("1080p", (10, 5, 5), 4, 30, 15000),
    "muse": video("720p", (20, 0, 5), 4, 30, 9964),
    "muse_edit": video("720p", (20, 5, 5), 4, 30, 10000),
    "muse_extend": video("720p", (20, 1, 5), 4, 30, 10000),
    "flux": video("720p 1080p", (2, 1, 0), 5, 20, 10000, RATIOS | {"2:1"}),
    "flux_max": video("720p 1080p", (2, 0, 0), 5, 20, 10000, RATIOS | {"2:1"}),
    "omni": video("720p 1080p 4k", (10, 3, 0), 3, 15, 10000, {"16:9", "9:16"}),
    "omni_draft": video("360p", (10, 3, 0), 3, 15, 10000, {"16:9", "9:16"}),
}
for family, ratios in IMAGE_RATIOS.items():
    tiers = {"banana3": ("1K", "2K", "4K", "8K"), "seedream": ("2K", "1K", "1.5K", "3K"),
             "krea": ("1K", "2K"), "recraft": ("1K", "2K"), "recraft_flash": (), "vector": (),
             "seedream_pro": ("2K", "1K"), "upscale": ("2K", "4K", "8K"), "banana_lite": ("1K",),
             "muse_image": ()}.get(family, ("1K", "2K", "4K"))
    images = {"krea": 8, "ideogram": 5, "recraft": 0, "recraft_flash": 0, "vector": 0,
              "upscale": 1}.get(family, 14 if family.startswith("banana") else 10)
    prompt_limit = {"krea": 5000, "ideogram": 10000, "recraft": 10000, "recraft_flash": 10000,
                    "vector": 10000}.get(family, 32000)
    VARIANTS[family] = Variant(tiers, (images, int(family == "banana3"), 0), 0, 0, prompt_limit, ratios)


def register(name: str, upstream: str, family: str):
    tiers = VARIANTS[family].resolutions if family in VARIANTS else MODELS["wan-3.0"].resolutions
    default = "720p" if family == "wan" else (tiers[0] if tiers else "")
    MODELS[name] = ModelSpec(name, upstream, default, family)
    if name != upstream:
        MODELS[upstream] = ModelSpec(upstream, upstream, default, family)
    if not MODELS[name].image and not MODELS[name].fixed:
        for tier in tiers:
            if tier != default:
                alias = f"{name}-{tier}"
                MODELS[alias] = ModelSpec(alias, upstream, tier, family)


MODELS["sd-2-5-4k"] = ModelSpec("sd-2-5-4k", "bytedance-seedance-v2.5-us", "4k", "2.5")
register("sd-2-5-480p-draft", "bytedance-seedance-v2.5-draft", "sd25draft")
register("sd-2-5-flash", "bytedance-seedance-v2.5-flash", "sd25flash")
register("sd-2-6", "bytedance-seedance-v2.6", "sd26")
register("sd-2-6-flash", "bytedance-seedance-v2.6-flash", "sd26flash")
register("happywan", "happy-wan", "happy")
register("wan-3.0-prime", "wan-3.0-prime", "wan")
register("kling-4.0-flash", "kling-4-flash", "kling_flash")
register("kling-pre-4.5-480p", "kling-4.5-preview-draft", "kling_draft")
register("kling-pre-4.5-1080p", "kling-4.5-preview", "kling_preview")
register("magi-2", "magi-2", "magi")
register("magi-2-1080p", "magi-2", "magi")
register("muse-video-2", "muse-video-2", "muse")
register("muse-video-2-extend", "muse-video-2-extend", "muse_extend")
register("muse-video-2-edit", "muse-video-2-edit", "muse_edit")
register("flux-3-video", "flux-3-video", "flux")
register("flux-3-max-video", "flux-3-max-video", "flux_max")
register("gemini-omni-1.2-flash", "gemini-omni-1.2-flash", "omni")
register("gemini-omni-1.2-flash-360p", "gemini-omni-1.2-flash-draft", "omni_draft")
for version in ("2.5", "2.6"):
    for style in ("sunburst", "flare"):
        model = f"gpt-image-{version}-{style}"
        register(model, model, "gpt")
register("nano-banana-3", "gemini-nano-banana-3", "banana3")
register("nano-banana-2.1", "gemini-nano-banana-2.1", "banana21")
register("seedream-5.5", "bytedance-seedream-5.5", "seedream")
register("flux-3-image", "flux-3-image", "flux_image")
register("muse-image-2", "muse-image-2", "muse_image")
register("krea-3", "krea-3", "krea")
register("ideogram-4.6", "ideogram-4.6", "ideogram")
register("nano-banana-3-upscale", "gemini-nano-banana-3-upscale", "upscale")
register("nano-banana-2-lite", "gemini-3.1-flash-lite-image", "banana_lite")
register("seedream-5-pro", "bytedance-seedream-5-pro", "seedream_pro")
register("bytedance-seedream-5-pro-us", "bytedance-seedream-5-pro-us", "seedream_pro")
register("recraft-v4.1", "recraft-v4.1", "recraft")
register("recraft-v4.1-flash", "recraft-v4.1-flash", "recraft_flash")
register("recraft-v4.1-pro-vector", "recraft-v4.1-pro-vector", "vector")

FOLLOW_INPUT = {"2.5", "sd26", "sd26flash", "sd25flash", "sd25draft"}
FRAME_ONLY = {"flux", "flux_max", "kling_preview", "kling_draft"}
NO_AUDIO_SWITCH = {"kling", "minimax", "kling_flash", "kling_preview", "kling_draft",
                   "muse", "muse_edit", "muse_extend", "omni", "omni_draft"}


def allowed_ratios(spec: ModelSpec) -> set[str]:
    if spec.family in {"muse_edit", "muse_extend"}:
        return {"auto"}
    return spec.ratios if spec.image or spec.family == "magi" else spec.ratios | {"auto"}


def image_parameters(body, spec, images, resolution):
    options = {}
    if any(key in body for key in ("duration", "seconds", "generate_audio", "seed", "enable_audio")):
        raise ValueError("unsupported image parameter")
    if body.get("response_format", "url") != "url" or body.get("output_format") is not None:
        raise ValueError("only original image URLs are supported")
    def choice(key, values, default):
        value = body.get(key, default)
        if value not in values:
            raise ValueError(f"unsupported {key} for {spec.id}")
        return value
    if spec.family == "gpt":
        options["quality"] = choice("quality", ("low", "medium", "high", "xhigh", "max"), "high")
    elif spec.family == "ideogram":
        options["quality"] = choice("quality", ("very_low", "low", "medium", "high"), "medium")
        if resolution == "4K" and options["quality"] == "very_low":
            raise ValueError("very_low supports at most 2K")
        if choice("edit_precision", ("standard", "precise"), "standard") == "precise":
            if not images:
                raise ValueError("precise edits require an input image")
            options.update(edit_precision="precise", aspect_ratio="auto")
    elif "quality" in body:
        raise ValueError("quality requires GPT Image or Ideogram")
    if spec.family == "krea":
        options["mode"] = choice("mode", ("quality", "fast"), "quality")
        options["reasoning"] = choice("reasoning", ("low", "medium", "high") if images else ("low", "medium"), "medium")
    if spec.family == "upscale" and len(images) != 1:
        raise ValueError("upscaling requires one image")
    if spec.family == "banana3":
        level = choice("thinking_level", ("minimal", "medium", "high"), "medium")
        if level != "medium":
            options["thinking_level"] = level
    elif "thinking_level" in body:
        raise ValueError("thinking_level requires Nano Banana 3")
    bg = body.get("image_background", body["background"] if isinstance(body.get("background"), str) else "auto")
    if bg not in ("auto", "opaque", "transparent") or (bg != "auto" and spec.family not in {"seedream", "gpt", "banana3", "ideogram"}):
        raise ValueError("unsupported image background")
    if bg != "auto" or spec.family in {"seedream", "ideogram"}:
        options["background"] = "auto" if options.get("edit_precision") else bg
    if spec.family in {"flux_image", "ideogram"}:
        options["enhance_prompt"] = body.get("enhance_prompt", True)
        if not isinstance(options["enhance_prompt"], bool):
            raise ValueError("enhance_prompt must be a boolean")
    return options

ALIASES = re.compile(r"(?:(?P<explicit>@)|(?<![A-Za-z0-9_@]))(?P<kind>视频|video|v|视|图片|image|img|图|音频|audio|音)\s*(?P<index>\d+)(?![A-Za-z0-9_])", re.I)
MEDIA_URL = re.compile(r"https?://[^\s<>\"'\u2018\u2019\u201c\u201d\u3000\u3001\uff0c\u3002\uff1b\uff01\uff1f\uff1a【】（）《》]+", re.I)
REFERENCE_LABEL = re.compile(
    r"参考(?P<zh_reference>视频|图片|音频)|(?P<zh_link>视频|图片|音频)链接|"
    r"reference\s+(?P<english>video|image|audio)\b", re.I)
REFERENCE_JOINERS = re.compile(r"(?:链接|地址|如下|分别|为|是|及|和|或|的|urls?|links?|and|or)", re.I)
MEDIA_EXTENSIONS = {
    "images": {"jpg", "jpeg", "png", "webp", "gif", "bmp", "avif", "heic", "heif", "tif", "tiff"},
    "videos": {"mp4", "mov", "webm", "m4v", "mkv", "avi", "3gp", "flv"},
    "audios": {"mp3", "wav", "m4a", "aac", "ogg", "opus", "flac", "aiff", "aif", "wma"},
}


def _url_spans(prompt: str) -> list[tuple[int, int, str]]:
    """Find whole URL tokens without decoding or rewriting signed queries."""
    result = []
    for match in MEDIA_URL.finditer(prompt):
        value = match.group(0)
        # Markdown/prose closing brackets are outside the URL when unbalanced.
        previous = None
        while value != previous:
            previous = value
            for opening, closing in (("(", ")"), ("[", "]"), ("{", "}"), ("（", "）"), ("【", "】"), ("《", "》")):
                while value.endswith(closing) and value.count(closing) > value.count(opening):
                    value = value[:-1]
        # A query is opaque: punctuation can be part of its signature. For
        # unsigned bare links only, remove ordinary sentence/list punctuation.
        if "?" not in value and "#" not in value:
            value = value.rstrip(".,;!:")
        if value:
            result.append((match.start(), match.start() + len(value), value))
    return result


def _plain_segments(prompt: str):
    end = 0
    for start, stop, value in _url_spans(prompt):
        yield False, prompt[end:start]
        yield True, value
        end = stop
    yield False, prompt[end:]


def _supplement_prompt_media(prompt: str, media: dict[str, list[str]]) -> None:
    """Import direct media links only under an explicit reference-media label."""
    spans = _url_spans(prompt)
    labels = list(REFERENCE_LABEL.finditer(prompt))
    declared = {url for values in media.values() for url in values}
    for start, _, value in spans:
        if value in declared:
            continue
        preceding = next((label for label in reversed(labels) if label.end() <= start), None)
        if preceding is None:
            continue
        between = prompt[preceding.end():start]
        # Permit a list of links after one label, including wrapped lines. Any
        # intervening prose or a different field prevents implicit extraction.
        for prior_start, prior_end, _ in reversed(spans):
            if preceding.end() <= prior_start and prior_end <= start:
                relative = prior_start - preceding.end()
                between = between[:relative] + between[prior_end - preceding.end():]
        between = REFERENCE_JOINERS.sub("", between)
        if re.search(r"[^\s\d:：=,，.。;；!！?？、|/\\()（）\[\]{}<>【】《》“”‘’*`\-]", between):
            continue
        label = preceding.group("zh_reference") or preceding.group("zh_link") or preceding.group("english")
        kind = {"视频": "videos", "图片": "images", "音频": "audios",
                "video": "videos", "image": "images", "audio": "audios"}[label.lower()]
        try:
            parsed = urlsplit(value)
        except ValueError:
            continue
        if not parsed.hostname or parsed.username or parsed.password:
            continue
        extension = unquote(parsed.path).rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower()
        if extension not in MEDIA_EXTENSIONS[kind]:
            continue
        media[kind].append(value)
        declared.add(value)


def media_alias_kind(label: str) -> str:
    if label.lower() in {"视频", "video", "v", "视"}:
        return "videos"
    if label.lower() in {"图片", "image", "img", "图"}:
        return "images"
    return "audios"


def prompt_references(prompt: str, media: dict[str, list[Any]], *,
                      strict_prompt_media_references: bool = False) -> list[tuple[str, int]]:
    found = []
    for is_url, segment in _plain_segments(prompt):
        if is_url:
            continue
        for match in ALIASES.finditer(segment):
            kind, index = media_alias_kind(match.group("kind")), int(match.group("index"))
            if not media[kind] and not match.group("explicit"):
                continue
            if not 1 <= index <= len(media[kind]):
                if strict_prompt_media_references:
                    raise ValueError(f"prompt references {match.group(0)} but only {len(media[kind])} {kind} were provided")
                continue
            found.append((kind, index))
    return found


def bind_prompt(prompt: str, assets: dict[str, list[Any]], sources: dict[str, Any] | None = None, *,
                strict_prompt_media_references: bool = False) -> dict[str, Any]:
    """Build typed prompt parts and a ProseMirror display document, never HTML."""
    provided = sources if sources is not None else assets
    parts, display = [], []

    def reference(kind, index):
        if not 1 <= index <= len(assets[kind]):
            raise ValueError("unbound media reference")
        asset = assets[kind][index - 1]
        asset_id = asset.get("content_asset_id") if isinstance(asset, dict) else None
        if not isinstance(asset_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", asset_id):
            raise ValueError("unbound media reference")
        singular = {"images": "image", "videos": "video", "audios": "audio"}[kind]
        ref = {"content_asset_id": asset_id}
        parts.append({"type": singular + "_reference", "reference": ref})
        display.append({"type": "prompt-tag", "attrs": {"id": f"{singular}-{index}",
                        "type": singular + "-reference", "label": singular.title() + " " + str(index),
                        "params": {"index": index - 1, "asset": ref}}})

    def text(value):
        if not value:
            return
        if parts and parts[-1]["type"] == "text":
            parts[-1]["text"] += value
            display[-1]["text"] += value
        else:
            parts.append({"type": "text", "text": value})
            display.append({"type": "text", "text": value})

    known = {}
    for kind in ("images", "videos", "audios"):
        for index, source in enumerate((sources or {}).get(kind) or [], 1):
            if isinstance(source, str):
                known.setdefault(source, (kind, index))
    for is_url, segment in _plain_segments(prompt):
        if is_url:
            bound = known.get(segment)
            reference(*bound) if bound else text(segment)
            continue
        end = 0
        for match in ALIASES.finditer(segment):
            text(segment[end:match.start()])
            kind, index = media_alias_kind(match.group("kind")), int(match.group("index"))
            count = len(provided.get(kind) or [])
            if ((not count and not match.group("explicit"))
                    or (not strict_prompt_media_references and not 1 <= index <= count)):
                text(match.group(0))
            else:
                if not 1 <= index <= count:
                    raise ValueError("unbound media reference")
                reference(kind, index)
            end = match.end()
        text(segment[end:])
    return {"prompt": parts, "display_prompt": {"type": "doc", "content": [{"type": "paragraph", "content": display}]}}


def _url(item: Any) -> str:
    if isinstance(item, dict):
        item = item.get("url") or item.get("image_url") or item.get("video_url") or item.get("audio_url")
        if isinstance(item, dict):
            item = item.get("url")
    if not isinstance(item, str) or not item.strip():
        raise ValueError("media reference must contain a nonempty URL")
    return item.strip()


def _media_list(body: dict[str, Any], names: tuple[str, ...]) -> list[str]:
    value: Any = []
    for name in names:
        if name in body:
            value = body[name]
            break
    if value is None:
        return []
    return [_url(item) for item in (value if isinstance(value, list) else [value])]


def normalize_request(body: dict[str, Any], *, strict_prompt_media_references: bool = False,
                      use_default_reference_video: bool = True,
                      default_reference_video_resolution: str = "480p") -> dict[str, Any]:
    name = str(body.get("model") or "sd-2-0-mini").strip()
    spec = MODELS.get(name)
    if spec is None:
        raise ValueError(f"unsupported model: {name}")
    if not spec.supported:
        raise ValueError(f"unsupported model on ElevenLabs: {name}; no upstream mapping was observed")
    media = {"images": _media_list(body, ("image_urls", "images", "reference_images", "image_url", "image", "input_reference")),
             "videos": _media_list(body, ("video_urls", "videos", "reference_videos", "video_url", "video")),
             "audios": _media_list(body, ("audio_urls", "audios", "reference_audios", "audio_url", "audio"))}
    prompt = str(body.get("prompt") or "").strip()
    frames = {}
    for key in ("first_frame", "start_frame", "last_frame", "end_frame"):
        if key in body:
            side = "first" if key in ("first_frame", "start_frame") else "last"
            if side in frames:
                raise ValueError("duplicate frame")
            frames[side] = _url(body[key])
    content = body.get("content")
    if isinstance(content, list):
        texts = []
        for item in content:
            if not isinstance(item, dict):
                raise ValueError("content items must be objects")
            kind = item.get("type")
            if kind == "text":
                texts.append(str(item.get("text") or ""))
            elif kind in {"image_url", "video_url", "audio_url"}:
                key = {"image_url": "images", "video_url": "videos", "audio_url": "audios"}[kind]
                role = item.get("role")
                if kind == "image_url" and role in ("first_frame", "last_frame"):
                    side = role.split("_")[0]
                    if side in frames:
                        raise ValueError("duplicate frame")
                    frames[side] = _url(item.get(kind))
                else:
                    media[key].append(_url(item.get(kind)))
            else:
                raise ValueError(f"unsupported content type: {kind}")
        if not prompt:
            prompt = "\n".join(texts).strip()
    if not prompt and spec.family != "upscale":
        raise ValueError("prompt is required")
    if frames:
        if spec.image or "first" not in frames or media["images"]:
            raise ValueError("first frame required without other image references")
        media["images"] = [frames[k] for k in ("first", "last") if k in frames]
    limit = {"2.5": 12000, "minimax": 7000, "wan": 20000, "kling": 2500}.get(spec.family, 10000)
    if len(prompt) > (VARIANTS[spec.family].prompt_limit if spec.family in VARIANTS else limit):
        raise ValueError("prompt exceeds this upstream model's limit")
    _supplement_prompt_media(prompt, media)
    if any(url.lower().startswith("ele2api-internal:") for urls in media.values() for url in urls):
        raise ValueError("internal media sources are reserved")
    if frames and len(media["images"]) != len(frames):
        raise ValueError("frames cannot be combined with image references")
    default_secs = {"happy": 5, "magi": 5, "omni": 6, "omni_draft": 6}.get(spec.family, spec.min_duration)
    raw_duration = body.get("duration", body.get("seconds", default_secs))
    if isinstance(raw_duration, bool) or not str(raw_duration).isdigit():
        raise ValueError("duration must be an integer number of seconds")
    duration = int(raw_duration)
    if not spec.image and duration not in spec.durations:
        raise ValueError(f"duration must be {spec.min_duration}–{spec.max_duration} seconds for {name}")
    default_ratio = "auto" if spec.family in {"muse_edit", "muse_extend", "upscale"} else "16:9"
    ratio = str(body.get("aspect_ratio") or body.get("ratio") or ("1:1" if spec.family == "vector" else default_ratio)).lower()
    if ratio not in allowed_ratios(spec):
        raise ValueError(f"unsupported aspect ratio for {name}: {ratio}")
    resolution = str(body.get("resolution") or spec.resolution).lower()
    if spec.image:
        resolution = resolution.upper()
    if resolution not in (spec.resolutions or ("",)):
        raise ValueError(f"unsupported resolution for {name}: {resolution}")
    if spec.fixed and resolution != spec.resolution:
        raise ValueError(f"{name} maps to actual {spec.resolution}; choose another model alias")
    for kind, limit in spec.limits.items():
        if len(media[kind]) > limit:
            raise ValueError(f"{name} supports at most {limit} {kind}")
    if spec.family in {"2.0", "minimax"} and sum(map(len, media.values())) > 12:
        raise ValueError(f"{name} supports at most 12 total reference materials")
    if spec.family in {"2.0", "minimax"} and media["audios"] and not (media["images"] or media["videos"]):
        raise ValueError("reference audio requires at least one reference image or video")
    if str(body.get("n", body.get("generate_count", 1))) != "1":
        raise ValueError("only one generation per task is supported")
    prompt_references(prompt, media, strict_prompt_media_references=strict_prompt_media_references)
    prompt_reference_counts = {kind: len(items) for kind, items in media.items()}
    has_media = any(media.values())
    if spec.family == "vidu" and not has_media:
        raise ValueError("the observed Vidu Q4 interface requires reference materials")
    if spec.image:
        return {"model": name, "kind": "image", "upstream_model": spec.upstream_model, "family": spec.family,
                "duration": 0, "resolution": resolution, "aspect_ratio": ratio, "prompt": prompt,
                "mode": "edit" if has_media else "t2i", "image_parameters": image_parameters(body, spec, media["images"], resolution),
                "strict_prompt_media_references": strict_prompt_media_references,
                "material_constraints": spec.material_constraints, "prompt_reference_counts": prompt_reference_counts,
                "fixed_reference_video": False, **media}
    if spec.family in {"muse_edit", "muse_extend"} and not media["videos"]:
        raise ValueError("Muse Video 2 Edit requires video inputs")
    default_mode = "reference_material" if has_media else "t2v"
    frames_required = bool(frames or (media["images"] and spec.family in FRAME_ONLY))
    if frames_required:
        default_mode = "i2v" if len(media["images"]) == 1 else "i2v_first_last"
    mode = str(body.get("mode") or default_mode)
    if frames_required and mode not in {"i2v", "i2v_first_last"}:
        raise ValueError("this input requires frame mode")
    if mode in {"i2v", "i2v_first_last"} and spec.family in {"kling_flash", "muse"} and len(media["images"]) > 1:
        raise ValueError("only a start frame is supported")
    if spec.family == "muse" and ratio == "auto" and mode not in {"i2v", "i2v_first_last"}:
        raise ValueError("auto requires a start frame")
    if mode not in {"t2v", "i2v", "i2v_first_last", "reference_images", "reference_material"}:
        raise ValueError(f"unsupported video mode: {mode}")
    if mode == "t2v" and has_media:
        raise ValueError("t2v cannot include reference materials")
    if mode in {"i2v", "i2v_first_last"} and (media["videos"] or media["audios"]):
        raise ValueError("first/last frame mode supports only images")
    if mode in {"i2v", "i2v_first_last"} and not media["images"]:
        raise ValueError("image-to-video requires an image")
    if mode in {"i2v", "i2v_first_last"} and len(media["images"]) > 2:
        mode = "reference_material"
    if spec.family == "vidu" and mode in {"i2v", "i2v_first_last"} and len(media["images"]) > 1:
        raise ValueError("Vidu first-frame mode supports one image; use reference_material for multiple images")
    generate_audio = body.get("generate_audio", body.get("enable_audio", True))
    if not isinstance(generate_audio, bool):
        if str(generate_audio).lower() not in {"true", "false"}:
            raise ValueError("generate_audio must be a boolean")
        generate_audio = str(generate_audio).lower() == "true"
    if spec.family in NO_AUDIO_SWITCH and not generate_audio:
        raise ValueError(f"{name} does not expose an audio-disable parameter in the observed ElevenLabs interface")
    seed = body.get("seed")
    if seed is not None:
        if spec.family in VARIANTS or spec.family == "kling" or spec.upstream_model.endswith("-us"):
            raise ValueError(f"{name} does not expose a seed parameter in the observed ElevenLabs interface")
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 4294967295:
            raise ValueError("seed must be an integer between 0 and 4294967295")
    enhance_prompt = body.get("enhance_prompt", True)
    if not isinstance(enhance_prompt, bool):
        raise ValueError("enhance_prompt must be a boolean")
    fixed_reference_video = spec.family == "2.5" and use_default_reference_video and not media["videos"] and not frames
    default_reference_video = None
    if fixed_reference_video:
        default_ratio = "16:9" if ratio == "auto" else ratio
        source = reference_url(default_reference_video_resolution, default_ratio)
        media["videos"].append(source)
        default_reference_video = {"url": source, "duration": 2,
                                   "resolution": default_reference_video_resolution, "aspect_ratio": default_ratio}
        mode = "reference_material"
    follows_input = (spec.family in FOLLOW_INPUT and (media["videos"] or mode in {"i2v", "i2v_first_last"})
                     or spec.family in {"kling_preview", "kling_draft", "kling_flash"} and mode in {"i2v", "i2v_first_last"})
    effective_aspect_ratio = "auto" if follows_input else ratio
    return {"model": name, "upstream_model": spec.upstream_model, "family": spec.family,
            "duration": duration, "resolution": resolution, "aspect_ratio": ratio,
            "effective_aspect_ratio": effective_aspect_ratio,
            "prompt": prompt, "mode": mode, "generate_audio": generate_audio,
            "seed": seed, "enhance_prompt": enhance_prompt, "material_constraints": spec.material_constraints,
            "strict_prompt_media_references": strict_prompt_media_references,
            "prompt_reference_counts": prompt_reference_counts, "fixed_reference_video": fixed_reference_video,
            "default_reference_video": default_reference_video, **media}


def public_models() -> list[dict[str, Any]]:
    return [{"id": spec.id, "object": "model", "owned_by": "eleapi",
             "meta": {"label": spec.id, "upstream_model": spec.upstream_model,
                      "modality": "image" if spec.image else "video", "actual_default_resolution": spec.resolution,
                      "capability_source": "observed_frontend_schema",
                      "upstream_mapping_observed": spec.supported, "account_access_checked_before_upload": True,
                      "aspect_ratio_follows_reference_video_or_frame": spec.family in FOLLOW_INPUT,
                      "inferred_alias": bool(spec.inferred_alias), "alias_note": spec.inferred_alias,
                      "combination_generation_verified": False},
             "capabilities": {} if not spec.supported else {"durations": spec.durations,
                              "resolutions": [spec.resolution] if spec.fixed else list(spec.resolutions),
                              "aspect_ratios": sorted(allowed_ratios(spec)), "media_limits": spec.limits,
                              "max_total_references": 12 if spec.family in {"2.0", "minimax"} else None,
                              "material_constraints": spec.material_constraints}}
            for spec in MODELS.values()]
