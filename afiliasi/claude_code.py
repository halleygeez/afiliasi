"""Use Claude Code (installed on this Mac and signed in) as the brain:
  - write scripts (engine "claude" in writer.py)
  - research trending / viral products on the web and add them to the product list

Runs `claude -p` (headless). Uses your Claude plan's quota, no API key needed.
Install once in Terminal:  curl -fsSL https://claude.ai/install.sh | bash   then run `claude` once to sign in.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

CANDIDATES = [
    Path.home() / ".local" / "bin" / "claude",
    Path.home() / ".claude" / "local" / "claude",
    Path("/usr/local/bin/claude"),
    Path("/opt/homebrew/bin/claude"),
]


def find() -> str | None:
    p = shutil.which("claude")
    if p:
        return p
    for c in CANDIDATES:
        if c.exists():
            return str(c)
    return None


def available() -> bool:
    return find() is not None


def run(prompt: str, web: bool = False, timeout: int = 600, model: str = "") -> str:
    exe = find()
    if not exe:
        raise RuntimeError("Claude Code belum terpasang di Mac ini (lihat Pengaturan > Claude Code).")
    cmd = [exe, "-p", prompt, "--output-format", "json"]
    if web:
        cmd += ["--allowedTools", "WebSearch", "WebFetch"]
    if model:
        cmd += ["--model", model]
    env = {**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, cwd=str(Path.home()))
    out = p.stdout.strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise RuntimeError(f"Claude Code error: {(p.stderr or out).strip()[-300:]}") from None
    if data.get("is_error"):
        raise RuntimeError(f"Claude Code: {str(data.get('result'))[:300]}")
    return str(data.get("result", ""))


def extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m.group(1) if m else text
    start = min([i for i in (body.find("{"), body.find("[")) if i >= 0], default=0)
    return json.loads(body[start:body.rfind("}" if body[start] == "{" else "]") + 1])


RESEARCH_PROMPT = """Kamu riset produk untuk affiliate TikTok Shop dan Shopee INDONESIA. Hari ini {today}.
Tema/niche: {niche}
Pakai web search (TikTok Creative Center, berita, blog affiliate Indonesia, X/Twitter, Shopee/Tokopedia) untuk
menemukan {n} produk yang SEDANG naik daun atau cocok dengan momen terdekat (12.12, gajian, Ramadan, dll).
Syarat: harga Rp25.000-150.000, bisa ditunjukkan di video tanpa wajah, BUKAN suplemen/obat/pelangsing/pemutih,
jelas manfaatnya dalam 3 detik.
Untuk tiap produk tulis catatan faktual singkat (fitur, kenapa lagi dicari, 1 kekurangan umum dari ulasan).
Jangan mengarang angka: kalau tidak tahu komisi/terjual, isi 0.
Balas HANYA JSON:
{{"products": [{{"name": "...", "platform": "tiktok|shopee", "category": "...", "price": 0, "commission": 0,
"rating": 0, "sold": 0, "link": "", "image": "", "notes": "..."}}]}}"""


def research(niche: str, n: int = 8) -> dict:
    import datetime as dt
    text = run(RESEARCH_PROMPT.format(today=dt.date.today().isoformat(), niche=niche or "bebas, yang paling laku", n=n),
               web=True, timeout=900)
    return extract_json(text)
