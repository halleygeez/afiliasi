"""Learn from viral affiliate videos.

Paste TikTok / Shopee / YouTube Shorts links (or let Claude Code find them). For each video:
  - download it (yt-dlp), read title, hashtags, views, likes, length
  - transcribe the speech (faster-whisper, small model on CPU) -> hook = first sentence, words per second
  - detect cuts (scene changes per second) -> editing pace
Then summarise all studied videos into a "style guide" that the script writer follows.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS viral (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT UNIQUE,
  status TEXT DEFAULT 'antri',   -- antri | proses | selesai | gagal
  error TEXT DEFAULT '',
  title TEXT DEFAULT '',
  uploader TEXT DEFAULT '',
  views INTEGER DEFAULT 0,
  likes INTEGER DEFAULT 0,
  duration REAL DEFAULT 0,
  hashtags TEXT DEFAULT '[]',
  transcript TEXT DEFAULT '',
  hook TEXT DEFAULT '',
  wps REAL DEFAULT 0,            -- spoken words per second
  cuts REAL DEFAULT 0,           -- scene cuts per 10 seconds
  first_text_at REAL DEFAULT -1, -- when speech starts (seconds)
  created REAL
);
CREATE TABLE IF NOT EXISTS style (id INTEGER PRIMARY KEY, guide TEXT, updated REAL);
"""

_model = None


def init() -> None:
    with db._lock, db._conn() as c:
        c.executescript(SCHEMA)
        c.execute("UPDATE viral SET status='antri' WHERE status='proses'")


def add_links(text: str) -> int:
    n = 0
    for url in re.findall(r"https?://\S+", text):
        url = url.strip(").,'\"")
        if db.one("SELECT id FROM viral WHERE url=?", (url,)):
            continue
        db.insert("viral", {"url": url, "status": "antri"})
        n += 1
    return n


def _download(url: str, work: Path) -> tuple[dict, Path]:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "outtmpl": str(work / "v.%(ext)s"),
            "format": "best[height<=720]/best", "max_filesize": 200 * 1024 * 1024}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = [f for f in work.iterdir() if f.name.startswith("v.")]
    if not files:
        raise RuntimeError("Video tidak bisa didownload.")
    return info, files[0]


def _transcribe(video: Path, work: Path) -> tuple[str, float, float]:
    """Returns (text, words per second, first speech second)."""
    global _model
    wav = work / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-t", "120", "-ac", "1", "-ar", "16000", str(wav)],
                   check=True)
    from faster_whisper import WhisperModel
    if _model is None:
        _model = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = _model.transcribe(str(wav), language="id", vad_filter=True, beam_size=1)
    segs = list(segs)
    text = " ".join(s.text.strip() for s in segs).strip()
    if not segs:
        return "", 0.0, -1.0
    talk = sum(s.end - s.start for s in segs) or 1
    return text, len(text.split()) / talk, segs[0].start


def _cuts(video: Path, duration: float) -> float:
    p = subprocess.run(["ffmpeg", "-i", str(video), "-t", "90", "-vf", "select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    n = p.stderr.count("pts_time:")
    return round(n / max(1.0, min(duration, 90)) * 10, 1)


def _hook(transcript: str, title: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+", transcript.strip())
    first = parts[0] if parts and parts[0] else ""
    words = first.split()
    if len(words) > 14:
        first = " ".join(words[:14]) + "..."
    return first or re.sub(r"#\S+", "", title).strip()[:90]


def study(vid: int, data_dir: Path) -> None:
    row = db.one("SELECT * FROM viral WHERE id=?", (vid,))
    work = data_dir / "viral" / str(vid)
    work.mkdir(parents=True, exist_ok=True)
    db.update("viral", vid, status="proses")
    try:
        info, video = _download(row["url"], work)
        dur = float(info.get("duration") or 0)
        title = (info.get("description") or info.get("title") or "")[:500]
        tags = sorted(set(re.findall(r"#(\w+)", title)) | set(info.get("tags") or []))[:15]
        try:
            text, wps, first = _transcribe(video, work)
        except Exception:  # noqa: BLE001  speech is optional (music-only videos)
            text, wps, first = "", 0.0, -1.0
        db.update("viral", vid, status="selesai", title=title, uploader=info.get("uploader") or info.get("channel") or "",
                  views=int(info.get("view_count") or 0), likes=int(info.get("like_count") or 0), duration=dur,
                  hashtags=tags, transcript=text[:3000], hook=_hook(text, title), wps=round(wps, 2),
                  cuts=_cuts(video, dur), first_text_at=round(first, 1))
    except Exception as e:  # noqa: BLE001
        db.update("viral", vid, status="gagal", error=str(e)[:400])
    finally:
        for f in work.iterdir():
            f.unlink()
        work.rmdir()


def stats() -> dict:
    rows = db.q("SELECT * FROM viral WHERE status='selesai'")
    if not rows:
        return {}
    def avg(k, cond=lambda r: True):
        vals = [r[k] for r in rows if cond(r) and r[k] and r[k] > 0]
        return round(sum(vals) / len(vals), 1) if vals else 0
    tags: dict[str, int] = {}
    for r in rows:
        for t in json.loads(r["hashtags"] or "[]"):
            tags[t.lower()] = tags.get(t.lower(), 0) + 1
    return {
        "n": len(rows), "duration": avg("duration"), "wps": avg("wps"), "cuts": avg("cuts"),
        "speech_start": avg("first_text_at", lambda r: r["first_text_at"] >= 0),
        "tags": [t for t, _ in sorted(tags.items(), key=lambda x: -x[1])[:10]],
        "hooks": [r["hook"] for r in sorted(rows, key=lambda r: -r["views"]) if r["hook"]][:12],
    }


def basic_guide(st: dict) -> str:
    """Style guide without AI: numbers + example hooks."""
    if not st:
        return ""
    lines = [f"Dari {st['n']} video viral yang dipelajari:"]
    if st["duration"]:
        words = max(35, min(110, int(st["duration"] * (st["wps"] or 2.6) * 0.85)))
        lines.append(f"- Durasi rata-rata {st['duration']} detik => naskah sekitar {words} kata.")
    if st["wps"]:
        lines.append(f"- Tempo bicara {st['wps']} kata/detik (cepat dan padat, tanpa basa-basi).")
    if st["speech_start"]:
        lines.append(f"- Bicara rata-rata mulai di detik {st['speech_start']}: hook harus langsung di awal.")
    if st["cuts"]:
        lines.append(f"- Ganti adegan {st['cuts']} kali per 10 detik.")
    if st["tags"]:
        lines.append("- Hashtag yang sering dipakai: " + " ".join("#" + t for t in st["tags"]))
    if st["hooks"]:
        lines.append("Contoh hook dari video paling banyak ditonton:")
        lines += [f"- {h}" for h in dict.fromkeys(st["hooks"][:8])]
    return "\n".join(lines)


GUIDE_PROMPT = """Kamu analis konten affiliate TikTok/Shopee Indonesia. Di bawah ini data video affiliate yang viral
(judul, views, durasi, tempo, transkrip). Tulis PANDUAN GAYA singkat (maks 180 kata, bahasa Indonesia, poin-poin) yang
bisa langsung dipakai penulis naskah: pola hook yang berulang, struktur (urutan bagian), panjang ideal, gaya bahasa,
cara menyebut kekurangan, ajakan beli, dan hal yang JANGAN ditiru (klaim berlebihan, kata-kata terlarang).
Jangan menyalin kalimat mereka persis; tulis polanya.

{data}"""


def make_guide(cfg: dict) -> str:
    """AI style guide (Claude Code / Gemini / Groq / Ollama), falls back to the basic numbers."""
    from . import writer
    st = stats()
    base = basic_guide(st)
    rows = db.q("SELECT * FROM viral WHERE status='selesai' ORDER BY views DESC LIMIT 15")
    data = "\n\n".join(f"[{r['views']} views, {r['duration']:.0f} dtk, {r['wps']} kata/dtk] {r['title'][:150]}\n"
                       f"Transkrip: {r['transcript'][:600]}" for r in rows)
    guide = base
    engine = writer.pick_engine(cfg)
    if rows and engine != "template":
        try:
            fn = {"claude": writer._claude, "gemini": writer._gemini, "groq": writer._groq, "ollama": writer._ollama}[engine]
            ai = fn(cfg, GUIDE_PROMPT.format(data=data) + "\nBalas JSON: {\"guide\": \"...\"}")
            m = re.search(r"\{.*\}", ai, re.S)
            text = json.loads(m.group(0))["guide"] if m else ai
            guide = f"{text.strip()}\n\n{base}"
        except Exception:  # noqa: BLE001
            pass
    with db._lock, db._conn() as c:
        c.execute("INSERT OR REPLACE INTO style (id, guide, updated) VALUES (1, ?, ?)", (guide, time.time()))
    return guide


def guide() -> str:
    r = db.one("SELECT guide FROM style WHERE id=1")
    return r["guide"] if r else ""


FIND_PROMPT = """Cari di web {n} link video TikTok (tiktok.com/@.../video/...) affiliate Indonesia yang viral (banyak views)
untuk niche: {niche}. Utamakan video jualan/review produk dengan keranjang kuning, tahun 2026.
Balas HANYA JSON: {{"links": ["https://www.tiktok.com/@user/video/123", ...]}}"""


_busy = {"running": False, "msg": ""}


def _loop(get_cfg) -> None:
    while True:
        try:
            row = db.one("SELECT id FROM viral WHERE status='antri' ORDER BY id")
            if row:
                _busy["running"] = True
                cfg = get_cfg()
                study(row["id"], cfg["general"]["data_dir"])
                if not db.one("SELECT id FROM viral WHERE status='antri'"):
                    _busy["msg"] = "Menyusun panduan gaya..."
                    make_guide(cfg)
                    _busy["msg"] = ""
                continue
            _busy["running"] = False
        except Exception as e:  # noqa: BLE001
            _busy["msg"] = f"Error: {e}"
        time.sleep(5)


def start(get_cfg) -> None:
    import threading
    threading.Thread(target=_loop, args=(get_cfg,), daemon=True).start()


def find_links(niche: str, n: int = 10) -> int:
    from . import claude_code
    text = claude_code.run(FIND_PROMPT.format(n=n, niche=niche or "barang rumah tangga murah"), web=True, timeout=900)
    links = claude_code.extract_json(text).get("links", [])
    return add_links("\n".join(links))
