"""Web dashboard."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import ai_video, autopilot, viral, claude_code, db, products, updater, worker, writer
from .config import HOME, load, set_value

HERE = Path(__file__).resolve().parent
cfg = load()
db.init(cfg["general"]["data_dir"])
viral.init()
worker.start()
autopilot.start()
viral.start(load)

app = FastAPI(title="Afiliasi")
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.globals["version"] = updater.local_version()
templates.env.filters["rp"] = lambda n: "Rp" + f"{int(n or 0):,}".replace(",", ".")
templates.env.filters["fromjson"] = lambda s: json.loads(s or "[]")


def _later(fn, delay: float = 0.8):
    threading.Timer(delay, fn).start()


def _msg(request: Request, title: str, body: str, back: str = "/"):
    return templates.TemplateResponse(request, "message.html", {"title": title, "body": body, "back": back})


def _go(url: str):
    return RedirectResponse(url, status_code=303)


# ---------- home ----------
@app.get("/")
def home(request: Request):
    today = dt.date.today()
    cal = []
    for d, name, tip in products.CALENDAR:
        day = dt.date.fromisoformat(d)
        if (day - today).days >= -7:
            cal.append({"date": day.strftime("%d %b %Y"), "name": name, "tip": tip, "days": (day - today).days})
    stats = db.one("""SELECT (SELECT COUNT(*) FROM products) p, (SELECT COUNT(*) FROM scripts) s,
                      (SELECT COUNT(*) FROM videos WHERE status IN ('siap','diposting')) v,
                      (SELECT COUNT(*) FROM videos WHERE status='diposting') posted,
                      (SELECT COALESCE(SUM(orders),0) FROM videos) orders,
                      (SELECT COALESCE(SUM(earned),0) FROM videos) earned""")
    c = load()
    return templates.TemplateResponse(request, "index.html", {
        "cal": cal[:5], "stats": stats, "engine": writer.pick_engine(c), "voice": c["voice"]["engine"],
        "shopee": bool(c["shopee"]["app_id"]), "auto": c["autopilot"], "ap": autopilot.status,
    })


# ---------- products ----------
@app.get("/produk")
def product_list(request: Request, sort: str = "skor"):
    c = load()
    rows = db.q("SELECT * FROM products WHERE status != 'hapus' ORDER BY id DESC")
    for r in rows:
        r["score"], r["good"], r["bad"] = products.score(r, c["filter"])
        r["nscripts"] = db.one("SELECT COUNT(*) n FROM scripts WHERE product_id=?", (r["id"],))["n"]
    if sort == "skor":
        rows.sort(key=lambda r: -r["score"])
    return templates.TemplateResponse(request, "products.html", {
        "rows": rows, "sort": sort, "shopee": bool(c["shopee"]["app_id"]), "f": c["filter"],
        "ap": autopilot.status, "busy": autopilot.research_state["running"], "refresh": autopilot.research_state["running"]})


@app.post("/produk/tambah")
def product_add(name: str = Form(...), platform: str = Form("tiktok"), link: str = Form(""), price: str = Form("0"),
                commission: str = Form("0"), rating: str = Form("0"), sold: str = Form("0"), category: str = Form(""),
                notes: str = Form("")):
    pid = db.insert("products", {
        "name": name.strip(), "platform": platform, "link": link.strip(), "price": int(products._num(price)),
        "commission": products._num(commission), "rating": products._num(rating), "sold": int(products._num(sold)),
        "category": category.strip(), "notes": notes.strip(),
    })
    return _go(f"/produk/{pid}")


@app.post("/produk/import")
async def product_import(request: Request, file: UploadFile = File(...), platform: str = Form("tiktok")):
    try:
        n = products.import_csv(await file.read(), platform)
    except Exception as e:  # noqa: BLE001
        return _msg(request, "Import gagal", f"File tidak bisa dibaca: {e}", "/produk")
    return _msg(request, "Import selesai", f"{n} produk ditambahkan. Produk dengan skor tertinggi ada di paling atas.", "/produk")


@app.post("/produk/shopee")
def product_shopee(request: Request, keyword: str = Form(...), sort: int = Form(2)):
    try:
        n = products.shopee_search(load(), keyword.strip(), sort)
    except Exception as e:  # noqa: BLE001
        return _msg(request, "Cari di Shopee gagal", str(e), "/produk")
    return _msg(request, "Selesai", f"{n} produk dari Shopee ditambahkan.", "/produk")


@app.get("/produk/{pid}")
def product_page(request: Request, pid: int):
    p = db.one("SELECT * FROM products WHERE id=?", (pid,))
    if not p:
        raise HTTPException(404)
    c = load()
    p["score"], p["good"], p["bad"] = products.score(p, c["filter"])
    scripts = db.q("SELECT * FROM scripts WHERE product_id=? ORDER BY id DESC", (pid,))
    vids = db.q("SELECT * FROM videos WHERE product_id=? ORDER BY id DESC", (pid,))
    photos = [x.name for x in ai_video.product_images(c["general"]["data_dir"], p)]
    return templates.TemplateResponse(request, "product.html", {
        "p": p, "scripts": scripts, "vids": vids, "angles": writer.ANGLES, "engine": writer.pick_engine(c),
        "photos": photos, "hf": bool(c["higgsfield"]["key"]),
        "refresh": any(v["status"] in ("antri", "proses") for v in vids)})


@app.post("/produk/{pid}/edit")
def product_edit(pid: int, name: str = Form(...), link: str = Form(""), price: str = Form("0"), commission: str = Form("0"),
                 rating: str = Form("0"), sold: str = Form("0"), category: str = Form(""), notes: str = Form(""),
                 status: str = Form("ide")):
    db.update("products", pid, name=name.strip(), link=link.strip(), price=int(products._num(price)),
              commission=products._num(commission), rating=products._num(rating), sold=int(products._num(sold)),
              category=category.strip(), notes=notes.strip(), status=status)
    return _go(f"/produk/{pid}")


@app.post("/produk/{pid}/foto")
async def product_photos(pid: int, files: list[UploadFile] = File(...)):
    folder = load()["general"]["data_dir"] / "foto" / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ai_video.IMG_EXT:
            continue
        n = len(list(folder.iterdir()))
        (folder / f"foto{n:02d}{ext}").write_bytes(await f.read())
    return _go(f"/produk/{pid}#foto")


@app.post("/produk/{pid}/foto-otomatis")
def product_photos_auto(request: Request, pid: int):
    p = db.one("SELECT * FROM products WHERE id=?", (pid,))
    n, how = ai_video.auto_images(load()["general"]["data_dir"], p)
    return _msg(request, "Foto produk", f"{n} gambar disiapkan: {how}.", f"/produk/{pid}#foto")


@app.get("/foto/{pid}/{name}")
def product_photo(pid: int, name: str):
    f = load()["general"]["data_dir"] / "foto" / str(pid) / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


@app.post("/foto/{pid}/{name}/hapus")
def product_photo_delete(pid: int, name: str):
    f = load()["general"]["data_dir"] / "foto" / str(pid) / Path(name).name
    if f.exists():
        f.unlink()
    return _go(f"/produk/{pid}#foto")


@app.post("/produk/{pid}/hapus")
def product_delete(pid: int):
    db.update("products", pid, status="hapus")
    return _go("/produk")


@app.post("/produk/{pid}/naskah")
def make_scripts(pid: int, angles: list[str] = Form(default=[]), ai: str = Form("")):
    p = db.one("SELECT * FROM products WHERE id=?", (pid,))
    c = load()
    for a in angles or ["jujur"]:
        if a in writer.ANGLES:
            s = writer.write(c, p, a, ai=ai == "1")
            db.insert("scripts", {"product_id": pid, **s})
    return _go(f"/produk/{pid}#naskah")


@app.post("/naskah/{sid}/edit")
def script_edit(sid: int, hook: str = Form(""), body: str = Form(""), cta: str = Form(""), caption: str = Form("")):
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    warnings = writer.check(" ".join([hook, body, cta, caption]), "tidak perlu rekam" in (s["shots"] or ""))
    db.update("scripts", sid, hook=hook.strip(), body=body.strip(), cta=cta.strip(), caption=caption.strip(), warnings=warnings)
    return _go(f"/produk/{s['product_id']}#s{sid}")


@app.post("/naskah/{sid}/hapus")
def script_delete(sid: int):
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    db.run("DELETE FROM scripts WHERE id=?", (sid,))
    return _go(f"/produk/{s['product_id']}#naskah")


@app.post("/naskah/{sid}/video")
async def script_video(request: Request, sid: int, files: list[UploadFile] = File(...)):
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404)
    if _blocking(s):
        return _msg(request, "Perbaiki naskah dulu",
                    "Naskah ini masih punya kalimat yang berisiko kena sanksi (lihat tanda merah). Edit naskahnya, simpan, lalu coba lagi.",
                    f"/produk/{s['product_id']}#s{sid}")
    vid = db.insert("videos", {"product_id": s["product_id"], "script_id": sid, "status": "antri", "stage": "Menunggu giliran"})
    up = load()["general"]["data_dir"] / "rekaman" / str(vid)
    up.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, f in enumerate(sorted(files, key=lambda f: f.filename or "")):
        if not f.filename:
            continue
        dest = up / f"{i:02d}{Path(f.filename).suffix.lower() or '.mp4'}"
        with open(dest, "wb") as out:
            while chunk := await f.read(1 << 20):
                out.write(chunk)
        saved.append(dest)
    if not saved:
        db.update("videos", vid, status="gagal", error="Belum ada rekaman yang dipilih.")
    else:
        worker.submit(vid, saved)
    return _go(f"/produk/{s['product_id']}#video")


def _blocking(s: dict) -> bool:
    return writer.blocking(json.loads(s["warnings"] or "[]"))


@app.post("/naskah/{sid}/hook")
def script_use_hook(sid: int, hook: str = Form(...)):
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    alts = [h for h in json.loads(s["hooks"] or "[]") if h != hook] + ([s["hook"]] if s["hook"] else [])
    body = s["body"]
    if s["hook"] and body.startswith(s["hook"].rstrip(".?!")):
        body = hook.rstrip(".?!") + body[len(s["hook"].rstrip(".?!")):]
    db.update("scripts", sid, hook=hook, hooks=alts[:4], body=body)
    return _go(f"/produk/{s['product_id']}#s{sid}")


@app.post("/produk/naskah-massal")
def scripts_batch():
    def job():
        c = load()
        rows = db.q("SELECT * FROM products WHERE status NOT IN ('hapus','stop')")
        rows = [r for r in rows if not db.one("SELECT id FROM scripts WHERE product_id=?", (r["id"],))]
        rows.sort(key=lambda r: -products.score(r, c["filter"])[0])
        rows = rows[:10]
        for i, p in enumerate(rows):
            autopilot._log(f"Menulis naskah massal {i + 1}/{len(rows)}: {p['name']}")
            angle = autopilot.ANGLE_ORDER[i % 3]
            db.insert("scripts", {"product_id": p["id"], **writer.write(c, p, angle, ai=True)})
        autopilot._log(f"Naskah massal selesai: {len(rows)} naskah baru." if rows else "Semua produk sudah punya naskah.")
    threading.Thread(target=job, daemon=True).start()
    return _go("/produk")


@app.post("/naskah/{sid}/ai")
def script_ai_video(request: Request, sid: int, engine: str = Form("gratis"), test: str = Form("")):
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404)
    if _blocking(s):
        return _msg(request, "Perbaiki naskah dulu", "Naskah ini masih punya kalimat berisiko (tanda merah). Edit, simpan, lalu coba lagi.",
                    f"/produk/{s['product_id']}#s{sid}")
    p = db.one("SELECT * FROM products WHERE id=?", (s["product_id"],))
    if not ai_video.product_images(load()["general"]["data_dir"], p):
        return _msg(request, "Butuh foto produk", "Upload 2-4 foto produk dulu (screenshot dari halaman toko juga boleh).",
                    f"/produk/{p['id']}#foto")
    kind = engine if engine in ("higgsfield", "gratis") else "gratis"
    hooks = [s["hook"]] + (json.loads(s["hooks"] or "[]")[:2] if test == "1" else [])
    for h in hooks:
        vid = db.insert("videos", {"product_id": s["product_id"], "script_id": sid, "kind": kind, "hook": h,
                                   "status": "antri", "stage": "Menunggu giliran"})
        worker.submit(vid, [])
    return _go(f"/produk/{s['product_id']}#video")


# ---------- autopilot ----------
@app.get("/autopilot")
def autopilot_page(request: Request):
    c = load()
    recent = db.q("""SELECT v.*, p.name pname FROM videos v JOIN products p ON p.id=v.product_id
                     WHERE v.auto=1 ORDER BY v.id DESC LIMIT 20""")
    return templates.TemplateResponse(request, "autopilot.html", {
        "a": c["autopilot"], "ap": autopilot.status, "recent": recent, "cc": claude_code.available(),
        "hf": bool(c["higgsfield"]["key"]), "researching": autopilot.research_state["running"],
        "refresh": autopilot.research_state["running"] or any(v["status"] in ("antri", "proses") for v in recent)})


@app.post("/autopilot")
def autopilot_save(enabled: str = Form("0"), videos_per_day: str = Form("2"), engine: str = Form("gratis"),
                   start_hour: str = Form("8"), claude_research: str = Form("0"), niche: str = Form("")):
    for k, v in (("enabled", enabled), ("videos_per_day", videos_per_day), ("engine", engine),
                 ("start_hour", start_hour), ("claude_research", claude_research), ("niche", niche)):
        set_value("autopilot", k, v.strip())
    return _go("/autopilot")


@app.post("/autopilot/sekarang")
def autopilot_now():
    autopilot._log(autopilot.make_one())
    return _go("/autopilot")


@app.post("/autopilot/semua")
def autopilot_all(hook_test: str = Form("1")):
    def job():
        autopilot._log("Menyiapkan semua video...")
        autopilot._log(autopilot.make_all(hook_test=hook_test == "1"))
    threading.Thread(target=job, daemon=True).start()
    return _go("/autopilot")


@app.post("/autopilot/riset")
def autopilot_research():
    threading.Thread(target=autopilot.find_products, daemon=True).start()
    return _go("/autopilot")


@app.post("/produk/otomatis")
def products_auto():
    threading.Thread(target=autopilot.find_products, daemon=True).start()
    return _go("/produk")


@app.post("/autopilot/ide")
async def autopilot_ideas(request: Request, file: UploadFile = File(...)):
    try:
        n = autopilot.import_ideas(await file.read())
    except Exception as e:  # noqa: BLE001
        return _msg(request, "Import gagal", str(e), "/autopilot")
    return _msg(request, "Selesai", f"{n} produk baru ditambahkan.", "/produk")


# ---------- viral study ----------
@app.get("/viral")
def viral_page(request: Request):
    rows = db.q("SELECT * FROM viral ORDER BY views DESC, id DESC")
    return templates.TemplateResponse(request, "viral.html", {
        "rows": rows, "st": viral.stats(), "guide": viral.guide(), "busy": viral._busy, "cc": claude_code.available(),
        "niche": load()["autopilot"]["niche"],
        "refresh": any(r["status"] in ("antri", "proses") for r in rows) or bool(viral._busy["msg"])})


@app.post("/viral/tambah")
def viral_add(links: str = Form("")):
    viral.add_links(links)
    return _go("/viral")


@app.post("/viral/cari")
def viral_find(niche: str = Form("")):
    def job():
        viral._busy["msg"] = "Claude Code sedang mencari video viral (3-10 menit)..."
        try:
            n = viral.find_links(niche)
            viral._busy["msg"] = f"Claude menemukan {n} video baru, sedang dipelajari." if n else "Claude tidak menemukan link baru."
        except Exception as e:  # noqa: BLE001
            viral._busy["msg"] = f"Cari video gagal: {e}"
    threading.Thread(target=job, daemon=True).start()
    return _go("/viral")


@app.post("/viral/panduan")
def viral_guide():
    threading.Thread(target=viral.make_guide, args=(load(),), daemon=True).start()
    return _go("/viral")


@app.post("/viral/{vid}/hapus")
def viral_delete(vid: int):
    db.run("DELETE FROM viral WHERE id=?", (vid,))
    return _go("/viral")


@app.post("/viral/{vid}/ulang")
def viral_retry(vid: int):
    db.update("viral", vid, status="antri", error="")
    return _go("/viral")


# ---------- ready to upload ----------
@app.get("/siap")
def ready(request: Request, show: str = "todo"):
    where = "v.status='siap'" if show == "todo" else "v.status IN ('siap','diposting')"
    rows = db.q(f"""SELECT v.*, p.name pname, p.link plink, s.caption, s.hook FROM videos v
                    JOIN products p ON p.id=v.product_id JOIN scripts s ON s.id=v.script_id
                    WHERE {where} ORDER BY v.id DESC""")
    return templates.TemplateResponse(request, "ready.html", {"rows": rows, "show": show})


@app.get("/video/{vid}/file")
def video_file(vid: int, download: int = 0):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if not v or not v["path"] or not Path(v["path"]).exists():
        raise HTTPException(404)
    return FileResponse(v["path"], media_type="video/mp4",
                        filename=f"afiliasi-{vid}.mp4" if download else None)


@app.get("/video/{vid}/cover")
def video_cover(vid: int):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    t = Path(v["folder"]) / "cover.jpg" if v and v["folder"] else None
    if not t or not t.exists():
        raise HTTPException(404)
    return FileResponse(t, filename=f"cover-{vid}.jpg")


@app.get("/video/{vid}/thumb")
def video_thumb(vid: int):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    t = Path(v["folder"]) / "thumb.jpg" if v and v["folder"] else None
    if not t or not t.exists():
        raise HTTPException(404)
    return FileResponse(t)


@app.post("/video/{vid}/folder")
def video_folder(vid: int):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if v and v["folder"] and sys.platform == "darwin":
        subprocess.Popen(["open", v["folder"]])
    return _go("/siap")


@app.post("/video/{vid}/posted")
def video_posted(vid: int, platform: str = Form(...)):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    posted = set(json.loads(v["posted"] or "[]"))
    posted ^= {platform}
    db.update("videos", vid, posted=sorted(posted), status="diposting" if posted else "siap")
    return _go(f"/siap?show=all#v{vid}")


@app.post("/video/{vid}/hasil")
def video_result(vid: int, views: str = Form("0"), orders: str = Form("0"), earned: str = Form("0")):
    db.update("videos", vid, views=int(products._num(views)), orders=int(products._num(orders)),
              earned=int(products._num(earned)))
    return _go(f"/siap?show=all#v{vid}")


@app.post("/video/{vid}/hapus")
def video_delete(vid: int):
    v = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    db.run("DELETE FROM videos WHERE id=?", (vid,))
    return _go(f"/produk/{v['product_id']}#video" if v else "/")


# ---------- results ----------
@app.get("/hasil")
def results(request: Request):
    rows = db.q("""SELECT p.id, p.name, COUNT(v.id) n, COALESCE(SUM(v.views),0) views, COALESCE(SUM(v.orders),0) orders,
                   COALESCE(SUM(v.earned),0) earned FROM products p JOIN videos v ON v.product_id=p.id
                   WHERE v.status='diposting' GROUP BY p.id ORDER BY earned DESC, orders DESC""")
    hooks = db.q("""SELECT v.id, v.views, v.orders, v.earned, COALESCE(NULLIF(v.hook,''), s.hook) hook, p.name pname
                    FROM videos v JOIN scripts s ON s.id=v.script_id JOIN products p ON p.id=v.product_id
                    WHERE v.status='diposting' ORDER BY v.views DESC LIMIT 30""")
    return templates.TemplateResponse(request, "results.html", {"rows": rows, "hooks": hooks})


# ---------- settings ----------
@app.get("/pengaturan")
def settings(request: Request):
    c = load()
    return templates.TemplateResponse(request, "settings.html", {"c": c, "engine": writer.pick_engine(c),
                                                                 "cc": claude_code.available()})


@app.post("/pengaturan")
def settings_save(gemini_key: str = Form(""), groq_key: str = Form(""), voice_engine: str = Form("edge"),
                  edge_voice: str = Form("id-ID-GadisNeural"), shopee_app_id: str = Form(""), shopee_secret: str = Form(""), hf_key: str = Form(""),
                  hf_model: str = Form(""), use_claude: str = Form("0"), el_key: str = Form(""), el_voice: str = Form("")):
    c = load()
    for sec, key, val in (("ai", "gemini_key", gemini_key), ("ai", "groq_key", groq_key),
                          ("voice", "engine", voice_engine), ("voice", "edge_voice", edge_voice),
                          ("shopee", "app_id", shopee_app_id), ("shopee", "secret", shopee_secret),
                          ("higgsfield", "key", hf_key), ("higgsfield", "model", hf_model), ("ai", "use_claude", use_claude),
                          ("voice", "elevenlabs_key", el_key), ("voice", "elevenlabs_voice", el_voice)):
        val = val.strip()
        if val == "••••" or val == str(c[sec][key]) or (key in ("model", "elevenlabs_voice") and not val):
            continue
        set_value(sec, key, val)
    return _go("/pengaturan?ok=1")


# ---------- update / shutdown ----------
@app.get("/update")
def update_page(request: Request):
    avail, remote, err = updater.update_available()
    return templates.TemplateResponse(request, "update.html", {
        "local": updater.local_version(), "remote": remote, "avail": avail, "err": err})


@app.post("/update")
def do_update(request: Request):
    try:
        updater.apply_update()
    except Exception as e:  # noqa: BLE001
        return _msg(request, "Update gagal", f"{type(e).__name__}: {e}")
    _later(updater.restart, 1.0)
    return HTMLResponse("""<meta http-equiv="refresh" content="6;url=/"><body style="font:16px system-ui;background:#0f1115;color:#e8eaf0;padding:40px">
      <h2>Update terpasang</h2><p>Afiliasi dimulai ulang, halaman ini kembali sendiri dalam beberapa detik...</p></body>""")


@app.post("/shutdown")
def shutdown(request: Request):
    _later(lambda: os._exit(0))
    return _msg(request, "Afiliasi sudah berhenti",
                "Jendela ini boleh ditutup. Untuk membuka lagi, klik dua kali ikon <b>Afiliasi</b> di Desktop.", "")
