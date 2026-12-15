"""Autopilot: every day, pick the best products and make full-AI videos by itself.

It never posts anything: finished videos wait in "Siap Upload" for you to upload and attach the product.
"""
from __future__ import annotations

import datetime as dt
import json
import ssl
import threading
import time
import urllib.request

from . import ai_video, claude_code, db, products, worker, writer
from .config import load

ANGLE_ORDER = ["masalah", "demo", "harga", "jujur", "unboxing"]
status = {"last": "", "when": ""}

# Daily ideas written by a scheduled Claude Code run into the GitHub repo (ide/latest.json).
IDEAS_URL = "https://raw.githubusercontent.com/halleygeez/afiliasi/HEAD/ide/latest.json"


def _log(msg: str) -> None:
    status["last"] = msg
    status["when"] = time.strftime("%d %b %H:%M")


def import_ideas(raw: bytes) -> int:
    """Format: {"date": "...", "products": [{"name", "platform", "link", "price", "commission", "rating", "sold",
    "category", "notes", "image", "scripts": [{"angle", "hook", "hooks", "body", "cta", "caption"}]}]}.
    New products are added; ready-made scripts are attached to new and existing products (no duplicates)."""
    data = json.loads(raw)
    n = 0
    for p in data.get("products", []):
        name = str(p.get("name", "")).strip()[:200]
        if not name:
            continue
        row = db.one("SELECT id FROM products WHERE lower(name)=lower(?)", (name,))
        if row:
            pid = row["id"]
        else:
            pid = db.insert("products", {
                "name": name, "platform": p.get("platform", "tiktok"), "link": p.get("link", ""),
                "price": int(products._num(p.get("price"))), "commission": products._num(p.get("commission")),
                "rating": products._num(p.get("rating")), "sold": int(products._num(p.get("sold"))),
                "category": p.get("category", ""), "notes": p.get("notes", ""), "image": p.get("image", ""),
                "source": f"claude {data.get('date', '')}".strip(),
            })
            n += 1
        for sc in p.get("scripts", []):
            hook = str(sc.get("hook", "")).strip()
            if not hook or db.one("SELECT id FROM scripts WHERE product_id=? AND hook=?", (pid, hook)):
                continue
            text = " ".join(str(sc.get(k, "")) for k in ("body", "hook", "cta", "caption"))
            db.insert("scripts", {
                "product_id": pid, "angle": sc.get("angle", "jujur"), "hook": hook, "hooks": sc.get("hooks", [])[:3],
                "body": sc.get("body", ""), "cta": sc.get("cta", ""), "caption": sc.get("caption", ""),
                "shots": ["(video AI dari foto produk: tidak perlu rekam)"], "engine": "claude (riset)",
                "warnings": writer.check(text, True),
            })
    return n


def fetch_ideas() -> int:
    req = urllib.request.Request(IDEAS_URL, headers={"User-Agent": "afiliasi"})
    with urllib.request.urlopen(req, timeout=20, context=ssl.create_default_context()) as r:
        return import_ideas(r.read())


def _made_today() -> int:
    start = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    return db.one("SELECT COUNT(*) n FROM videos WHERE auto=1 AND created>=? AND status!='gagal'", (start,))["n"]


def make_all(engine: str | None = None, hook_test: bool = True, limit: int = 30) -> str:
    """Volume mode: one video for every script that has none yet (plus 2 more with the alternative hooks)."""
    cfg = load()
    engine = engine or cfg["autopilot"]["engine"]
    made = 0
    for s in db.q("""SELECT s.* FROM scripts s JOIN products p ON p.id=s.product_id
                     WHERE p.status NOT IN ('hapus','stop')
                     AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.script_id=s.id AND v.status!='gagal')"""):
        if writer.blocking(json.loads(s["warnings"] or "[]")):
            continue
        p = db.one("SELECT * FROM products WHERE id=?", (s["product_id"],))
        imgs = ai_video.product_images(cfg["general"]["data_dir"], p)
        if not imgs or ai_video.only_cards(imgs):
            ai_video.auto_images(cfg["general"]["data_dir"], p)
        hooks = [s["hook"]] + (json.loads(s["hooks"] or "[]")[:2] if hook_test else [])
        for h in hooks:
            if made >= limit:
                break
            vid = db.insert("videos", {"product_id": s["product_id"], "script_id": s["id"], "kind": engine, "hook": h,
                                       "status": "antri", "stage": "Menunggu giliran"})
            worker.submit(vid, [])
            made += 1
    return f"{made} video masuk antrean (mode volume, {engine})." if made else "Semua naskah sudah punya video."


def make_one(engine: str | None = None) -> str:
    """Pick the best product that has photos and make one full-AI video. Returns a short message."""
    cfg = load()
    engine = engine or cfg["autopilot"]["engine"]
    rows = db.q("SELECT * FROM products WHERE status NOT IN ('hapus','stop')")
    cands = []
    for p in rows:
        sc, _, bad = products.score(p, cfg["filter"])
        if any("berisiko" in b for b in bad):
            continue  # health/BPOM products are too risky for AI videos
        n = db.one("SELECT COUNT(*) n FROM videos WHERE product_id=? AND status!='gagal'", (p["id"],))["n"]
        cands.append((sc - 12 * n, p))
    cands.sort(key=lambda x: -x[0])
    for _, p in cands:
        if not ai_video.product_images(cfg["general"]["data_dir"], p):
            ai_video.auto_images(cfg["general"]["data_dir"], p)
        if not ai_video.product_images(cfg["general"]["data_dir"], p):
            continue
        used = {r["angle"] for r in db.q("SELECT angle FROM scripts WHERE product_id=?", (p["id"],))}
        for angle in [a for a in ANGLE_ORDER if a not in used] + ANGLE_ORDER:
            s = writer.write(cfg, p, angle, ai=True)
            if writer.blocking(s["warnings"]):
                continue
            sid = db.insert("scripts", {"product_id": p["id"], **s})
            vid = db.insert("videos", {"product_id": p["id"], "script_id": sid, "kind": engine, "auto": 1,
                                       "status": "antri", "stage": "Menunggu giliran"})
            worker.submit(vid, [])
            return f"Membuat video untuk: {p['name']} ({angle}, {engine})"
    return "Tidak ada produk yang punya foto. Upload foto produk atau tambah produk dari Shopee/Claude dulu."


research_state = {"running": False}


def find_products() -> None:
    """One button: take Claude's research (cloud file + Claude Code on this Mac if installed), score it,
    and look for product photos. Nothing to type."""
    if research_state["running"]:
        return
    research_state["running"] = True
    cfg = load()
    total = 0
    try:
        _log("Mengambil hasil riset produk dari Claude...")
        try:
            total += fetch_ideas()
        except Exception as e:  # noqa: BLE001
            _log(f"File riset belum bisa diambil ({e}), lanjut...")
        if claude_code.available():
            _log("Claude Code sedang riset produk viral di web (3-10 menit)...")
            try:
                total += import_ideas(json.dumps(claude_code.research(cfg["autopilot"]["niche"])).encode())
            except Exception as e:  # noqa: BLE001
                _log(f"Riset Claude Code gagal: {e}")
        _log("Mencari foto produk...")
        real, cards = 0, 0
        for p in db.q("SELECT * FROM products WHERE status NOT IN ('hapus','stop')"):
            imgs = ai_video.product_images(cfg["general"]["data_dir"], p)
            if not imgs or ai_video.only_cards(imgs):
                _, how = ai_video.auto_images(cfg["general"]["data_dir"], p)
                if how.startswith("kartu"):
                    cards += 1
                else:
                    real += 1
        _log(f"Selesai: {total} produk baru, {real} dapat foto asli"
             + (f", {cards} pakai kartu produk (foto asli diblokir situsnya; video tetap bisa dibuat)" if cards else "") + ".")
    finally:
        research_state["running"] = False


def research_now(niche: str) -> None:
    if research_state["running"]:
        return
    research_state["running"] = True
    _log("Claude Code sedang riset produk viral di web (bisa 3-10 menit)...")
    try:
        data = claude_code.research(niche)
        n = import_ideas(json.dumps(data).encode())
        _log(f"Riset Claude selesai: {n} produk baru ditambahkan")
    except Exception as e:  # noqa: BLE001
        _log(f"Riset Claude gagal: {e}")
    finally:
        research_state["running"] = False


def _loop() -> None:
    fetched_day = None
    while True:
        try:
            cfg = load()
            a = cfg["autopilot"]
            if str(a["enabled"]) == "1" and dt.datetime.now().hour >= int(a["start_hour"]):
                if fetched_day != dt.date.today():
                    fetched_day = dt.date.today()
                    find_products()
                if _made_today() < int(a["videos_per_day"]) and not worker.busy():
                    _log(make_one())
        except Exception as e:  # noqa: BLE001
            _log(f"Error: {e}")
        time.sleep(300)


def start() -> None:
    threading.Thread(target=_loop, daemon=True).start()
