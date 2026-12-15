"""Settings from ~/Afiliasi/config.toml (falls back to defaults)."""
from __future__ import annotations

import os
import tomllib
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# mac.sh sets AFILIASI_HOME=~/Afiliasi so replacing the app folder never deletes your data.
HOME = Path(os.environ.get("AFILIASI_HOME") or ROOT)
CONFIG_PATH = HOME / "config.toml"

DEFAULTS: dict = {
    "general": {"data_dir": "data"},
    # Product filter used to score products (from the research report).
    "filter": {
        "min_price": 25000,
        "max_price": 150000,
        "min_commission": 10.0,  # percent
        "min_rating": 4.7,
        "min_sold": 100,
    },
    # Script writer. engine: auto | gemini | groq | ollama | template
    # auto = Gemini if a key is set, else Groq if a key is set, else Ollama if running, else templates.
    "ai": {
        "engine": "auto",
        "use_claude": "1",  # auto: use Claude Code first if it is installed on this Mac
        "gemini_key": "",
        "gemini_model": "gemini-flash-latest",
        "groq_key": "",
        "groq_model": "openai/gpt-oss-120b",
        "ollama_model": "",
    },
    # Voice-over. engine: edge (free Microsoft voices, needs internet) | say (built-in Mac voice, offline)
    "voice": {
        "engine": "edge",
        "edge_voice": "id-ID-GadisNeural",  # or id-ID-ArdiNeural (male)
        "rate": "+8%",
        "say_voice": "Damayanti",
        "elevenlabs_key": "",  # paid, most natural voice (Starter plan allows commercial use)
        "elevenlabs_voice": "21m00Tcm4TlvDq8ikWAM",  # voice id from the ElevenLabs Voice Library
        "elevenlabs_model": "eleven_multilingual_v2",
        "original_audio_volume": 0.25,  # sound from your own recording, under the voice-over
    },
    "video": {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "crf": 21,
        "font": "Arial Black",
        "caption_size": 74,
        "caption_color": "#FFFFFF",
        "highlight_color": "#FFE600",
        "hook_size": 78,
        "hook_seconds": 3.0,
        "fonts_dir": "",
    },
    # Full-AI videos from product photos (no recording).
    # engine: higgsfield (paid API, realistic) | gratis (free zoom/pan over photos)
    "higgsfield": {
        "key": "",  # "API_KEY:API_SECRET" from cloud.higgsfield.ai
        "model": "kling-video/v2.5-turbo/standard/image-to-video",
        "clips_per_video": 3,
        "clip_seconds": 5,
    },
    # Autopilot: every day, pick the best products and make videos by itself.
    "autopilot": {
        "enabled": "0",
        "videos_per_day": "2",
        "engine": "gratis",  # higgsfield | gratis
        "start_hour": "8",
        "claude_research": "1",  # once a day, let Claude Code search the web for trending products
        "niche": "",  # e.g. "perlengkapan rumah dan dapur"
    },
    # Shopee Affiliate Open API (only after your Shopee Affiliate account is approved).
    "shopee": {
        "app_id": "",
        "secret": "",
        "endpoint": "https://open-api.affiliate.shopee.co.id/graphql",
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    cfg = deepcopy(DEFAULTS)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "rb") as f:
            cfg = _merge(DEFAULTS, tomllib.load(f))
    data_dir = Path(cfg["general"]["data_dir"])
    if not data_dir.is_absolute():
        data_dir = HOME / data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg["general"]["data_dir"] = data_dir
    return cfg


def set_value(section: str, key: str, value: str) -> None:
    """Write one string setting into config.toml (used by the Settings page)."""
    lines = CONFIG_PATH.read_text().splitlines() if CONFIG_PATH.exists() else []
    val = '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    out, cur, done = [], None, False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if cur == section and not done:
                out.append(f"{key} = {val}")
                done = True
            cur = s.strip("[]").strip()
        elif cur == section and s.split("=")[0].strip() == key and not s.startswith("#"):
            out.append(f"{key} = {val}")
            done = True
            continue
        out.append(ln)
    if not done:
        if cur != section:
            out += ["", f"[{section}]"]
        out.append(f"{key} = {val}")
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text("\n".join(out) + "\n")
