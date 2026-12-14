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


def _test(text: str, out: Path, cfg: dict) -> None:
    secs = max(1.0, len(text.split()) / 2.6)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}",
                    "-c:a", "libmp3lame", str(out)], check=True)


def speak(cfg: dict, text: str, workdir: Path, words_per_chunk: int = 3) -> tuple[Path, list[tuple[float, float, str]]]:
    engine = cfg["voice"]["engine"]
    fn = {"edge": _edge, "say": _say, "test": _test}[engine]
    workdir.mkdir(parents=True, exist_ok=True)
    parts, chunks, t = [], [], 0.0
    gap = 0.12
    for i, s in enumerate(sentences(text)):
        f = workdir / f"s{i:02d}.{'aiff' if engine == 'say' else 'mp3'}"
        try:
            fn(s, f, cfg)
        except Exception as e:  # noqa: BLE001
            if engine == "edge":
                raise RuntimeError(f"Suara Microsoft (edge-tts) gagal: {e}. Cek internet, atau ganti suara ke 'say' di Pengaturan.") from e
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
