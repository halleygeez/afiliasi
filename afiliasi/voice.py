"""Voice-over: text -> audio file + timed subtitle chunks.

Each sentence is spoken separately so we know exactly when it starts and ends; inside a
sentence, words are timed by their length. Engines:
  edge  = free Microsoft neural voices (internet needed, package edge-tts)
  say   = the Indonesian voice built into macOS ("Damayanti"), works offline
  test  = silence, only for testing without sound
"""
from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip())
    return [p for p in parts if re.search(r"\w", p)]


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    return float(out.stdout.strip() or 0)


def _edge(text: str, out: Path, cfg: dict) -> None:
    import edge_tts
    v = cfg["voice"]
    asyncio.run(edge_tts.Communicate(text, v["edge_voice"], rate=v["rate"]).save(str(out)))


def _say(text: str, out: Path, cfg: dict) -> None:
    subprocess.run(["say", "-v", cfg["voice"]["say_voice"], "-o", str(out.with_suffix(".aiff")), text], check=True)
    out.with_suffix(".aiff").rename(out)


def _elevenlabs(text: str, out: Path, cfg: dict) -> None:
    import json as _json
    import ssl
    import urllib.request
    v = cfg["voice"]
    if not v.get("elevenlabs_key"):
        raise RuntimeError("Kunci ElevenLabs belum diisi di Pengaturan.")
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        ctx = ssl.create_default_context()
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{v['elevenlabs_voice']}?output_format=mp3_44100_128",
        data=_json.dumps({"text": text, "model_id": v.get("elevenlabs_model", "eleven_multilingual_v2")}).encode(),
        headers={"xi-api-key": v["elevenlabs_key"], "Content-Type": "application/json", "Accept": "audio/mpeg"})
    with urllib.request.urlopen(req, timeout=120, context=ctx) as r:
        out.write_bytes(r.read())


def _test(text: str, out: Path, cfg: dict) -> None:
    secs = max(1.0, len(text.split()) / 2.6)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}",
                    "-c:a", "libmp3lame", str(out)], check=True)


def speak(cfg: dict, text: str, workdir: Path, words_per_chunk: int = 3) -> tuple[Path, list[tuple[float, float, str]]]:
    engine = cfg["voice"]["engine"]
    fn = {"edge": _edge, "say": _say, "elevenlabs": _elevenlabs, "test": _test}[engine]
    workdir.mkdir(parents=True, exist_ok=True)
    parts, chunks, t = [], [], 0.0
    gap = 0.12
    for i, s in enumerate(sentences(text)):
        f = workdir / f"s{i:02d}.{'aiff' if engine == 'say' else 'mp3'}"
        try:
            fn(s, f, cfg)
        except Exception as e:  # noqa: BLE001
            if engine in ("edge", "elevenlabs"):
                raise RuntimeError(f"Suara {engine} gagal: {e}. Cek internet/kunci, atau ganti suara ke 'say' (suara Mac) di Pengaturan.") from e
            raise
        d = duration(f)
        parts.append(f)
        words = s.split()
        total = sum(len(w) + 1 for w in words) or 1
        start = t
        for j in range(0, len(words), words_per_chunk):
            grp = words[j:j + words_per_chunk]
            share = sum(len(w) + 1 for w in grp) / total * d
            chunks.append((start, start + share, " ".join(grp)))
            start += share
        t += d + gap
    if not parts:
        raise RuntimeError("Naskah kosong, tidak ada yang bisa dibacakan.")
    # join sentences with a short pause, as one wav
    out = workdir / "voice.wav"
    inputs, filt = [], []
    for i, p in enumerate(parts):
        inputs += ["-i", str(p)]
        filt.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur={gap}[a{i}]")
    filt.append("".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filt), "-map", "[out]", str(out)],
                   check=True)
    return out, chunks
