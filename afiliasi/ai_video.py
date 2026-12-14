"""Full-AI footage: make video clips from product photos, without recording anything.

Engines:
  higgsfield = Higgsfield API (paid credits): each photo becomes a realistic moving clip
               (hands holding / using the product). Needs an API key from cloud.higgsfield.ai.
  gratis     = free, on this computer: slow zoom/pan over the product photos.
               Fast and free, but TikTok Shop treats plain photo slideshows as low quality,
               so use it mainly for Shopee Video or for testing.
"""
from __future__ import annotations

import json
import os
import ssl
import subprocess
import re
import urllib.parse
import urllib.request
from pathlib import Path

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")

# Motion prompts for Higgsfield. No faces: AI likenesses of people are a policy risk.
PROMPTS = [
    "Hands holding this exact product in front of the camera, product slowly turning, soft natural window light, "
    "realistic vertical smartphone UGC video, no face, shallow depth of field",
    "Close-up of this exact product on a clean table, camera slowly pushing in to show details and texture, "
    "realistic home setting, vertical smartphone video",
    "A hand picking up and using this exact product at home, natural movement, realistic, vertical smartphone video, "
    "no face visible",
    "This exact product placed on a bright aesthetic shelf, gentle handheld camera orbit, realistic lighting, "
    "vertical smartphone video",
]


def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def download(url: str, dest: Path, timeout: int = 120) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest


UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _get(url: str, headers: dict | None = None, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return r.read().decode("utf-8", "replace")


def og_image(link: str) -> str:
    """The product photo that the shop page shares (og:image)."""
    html = _get(link)
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html) or \
        re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
    return m.group(1).replace("&amp;", "&") if m else ""


def bing_images(query: str, n: int = 8) -> list[str]:
    """Bing image search page; each result carries the original image URL as "murl"."""
    q = urllib.parse.quote(query)
    html = _get(f"https://www.bing.com/images/search?q={q}&form=HDRSC2&first=1&cc=id&setlang=id")
    urls = re.findall(r'murl&quot;:&quot;(https?://.*?)&quot;', html) or re.findall(r'"murl":"(https?://.*?)"', html)
    return [u.replace("\\/", "/") for u in urls][:n]


def ddg_images(query: str, n: int = 8) -> list[str]:
    """DuckDuckGo image search (no key)."""
    q = urllib.parse.quote(query)
    page = _get(f"https://duckduckgo.com/?q={q}&iax=images&ia=images")
    m = re.search(r'vqd=["\']?([\d-]+)', page) or re.search(r'"vqd":"([\d-]+)"', page)
    if not m:
        return []
    data = json.loads(_get(f"https://duckduckgo.com/i.js?l=id-id&o=json&q={q}&vqd={m.group(1)}&f=,,,,,&p=1",
                           {"Referer": "https://duckduckgo.com/", "Accept": "application/json"}))
    return [r["image"] for r in data.get("results", []) if str(r.get("image", "")).startswith("http")][:n]


FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
CARD_COLORS = ["0xFF5A5F", "0x00A699", "0xFC642D", "0x7B61FF", "0x1DA1F2", "0xFFB400"]


def _wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def product_card(product: dict, dest: Path, variant: int = 0) -> Path:
    """Always works, no internet: a clean poster of the product (name, category, price). Used only when
    no real photo can be found, so a video can still be made."""
    font = next((f for f in FONTS if Path(f).exists()), "")
    fnt = f":fontfile='{font}'" if font else ""
    color = CARD_COLORS[(product.get("id", 0) + variant) % len(CARD_COLORS)]
    name = re.sub(r"[^\w\s%+&-]", "", product.get("name", "Produk")).upper()
    lines = _wrap(name, 14)[:5]
    txt = dest.with_suffix(".txt")
    txt.write_text("\n".join(lines), encoding="utf-8")
    sub = (product.get("category") or "rekomendasi").upper()
    price_t = "CEK KERANJANG KUNING"  # prices change; never print a price that may be wrong
    filt = (f"drawbox=x=60:y=60:w=iw-120:h=ih-120:color=white@0.95:t=fill,"
            f"drawbox=x=60:y=60:w=iw-120:h=150:color={color}:t=fill,"
            f"drawtext=text='{sub[:28]}'{fnt}:fontsize=52:fontcolor=white:x=(w-tw)/2:y=105,"
            f"drawtext=textfile='{txt}'{fnt}:fontsize=96:line_spacing=18:fontcolor=0x111111:x=(w-tw)/2:y=(h-th)/2-80,"
            f"drawbox=x=(iw-760)/2:y=ih-420:w=760:h=140:color={color}:t=fill,"
            f"drawtext=text='{price_t}'{fnt}:fontsize=54:fontcolor=white:x=(w-tw)/2:y=h-385")
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=1080x1440", "-frames:v", "1",
                        "-vf", filt, str(dest)], capture_output=True, text=True)
    txt.unlink(missing_ok=True)
    if p.returncode != 0:  # even fonts failed: plain coloured card
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=1080x1440",
                        "-frames:v", "1", str(dest)], check=True)
    return dest


def _valid_image(path: Path) -> bool:
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        w, h = (int(x) for x in p.stdout.strip().split(",")[:2])
    except ValueError:
        return False
    return w >= 300 and h >= 300


def auto_images(data_dir: Path, product: dict, n: int = 3) -> tuple[int, str]:
    """Find product photos by itself. Tries, in order: the shop page photo, Bing images, DuckDuckGo images.
    If every site blocks us, makes product cards so a video can still be made.
    Returns (photos saved, how)."""
    folder = data_dir / "foto" / str(product["id"])
    folder.mkdir(parents=True, exist_ok=True)
    name = product["name"]
    sources = []
    if product.get("link"):
        sources.append(("toko", lambda: [og_image(product["link"])]))
    sources += [("bing", lambda: bing_images(name)), ("bing", lambda: bing_images(name + " shopee")),
                ("duckduckgo", lambda: ddg_images(name))]
    saved, how, tried = 0, [], set()
    for label, fn in sources:
        if saved >= n:
            break
        try:
            urls = [u for u in fn() if u]
        except Exception:  # noqa: BLE001  site blocked or changed: try the next one
            continue
        for u in urls:
            if saved >= n or u in tried:
                continue
            tried.add(u)
            dest = folder / f"auto{len(tried):02d}.jpg"
            try:
                download(u, dest, 20)
                if _valid_image(dest):
                    saved += 1
                    if label not in how:
                        how.append(label)
                    continue
            except Exception:  # noqa: BLE001
                pass
            dest.unlink(missing_ok=True)
    if saved:
        for old in folder.glob("kartu*"):
            old.unlink()
    if saved == 0:
        if list(folder.glob("kartu*")):
            return 0, "kartu produk (foto asli tidak bisa diambil)"
        for i in range(2):
            product_card(product, folder / f"kartu{i}.png", i)
        return 2, "kartu produk (foto asli tidak bisa diambil)"
    return saved, "foto dari " + " + ".join(how)


def only_cards(images: list[Path]) -> bool:
    return bool(images) and all(x.name.startswith("kartu") for x in images)


def product_images(data_dir: Path, product: dict) -> list[Path]:
    """Photos uploaded for this product, plus the product image from the shop (downloaded once)."""
    folder = data_dir / "foto" / str(product["id"])
    folder.mkdir(parents=True, exist_ok=True)
    if product.get("image") and not (folder / "toko.jpg").exists():
        try:
            download(product["image"], folder / "toko.jpg", 30)
        except Exception:  # noqa: BLE001
            pass
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in IMG_EXT and p.stat().st_size > 0)


def _to_jpg(img: Path, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(img), "-vf", "scale='min(1440,iw)':-2", "-q:v", "3", str(out)],
                   check=True)
    return out


def _find_video_url(obj) -> str | None:
    if isinstance(obj, dict):
        for k in ("video", "videos", "output", "result", "results", "raw"):
            if k in obj:
                u = _find_video_url(obj[k])
                if u:
                    return u
        u = obj.get("url")
        if isinstance(u, str) and u.startswith("http"):
            return u
        for v in obj.values():
            u = _find_video_url(v)
            if u:
                return u
    elif isinstance(obj, list):
        for v in obj:
            u = _find_video_url(v)
            if u:
                return u
    return None


def higgsfield_clips(cfg: dict, images: list[Path], product_name: str, work: Path, stage) -> list[Path]:
    h = cfg["higgsfield"]
    if not h["key"]:
        raise RuntimeError("Kunci Higgsfield belum diisi di Pengaturan.")
    os.environ["HF_KEY"] = h["key"]
    try:
        import higgsfield_client
    except ImportError as e:
        raise RuntimeError("Library Higgsfield belum terpasang. Tutup Afiliasi lalu buka lagi lewat ikon Desktop.") from e
    n = max(1, int(h["clips_per_video"]))
    clips = []
    for i in range(n):
        img = images[i % len(images)]
        stage(f"Higgsfield membuat klip {i + 1}/{n} (bisa 1-3 menit per klip)")
        url = higgsfield_client.upload_file(_to_jpg(img, work / f"in{i}.jpg"))
        prompt = f"{PROMPTS[i % len(PROMPTS)]}. Product: {product_name}"
        result = higgsfield_client.subscribe(h["model"], arguments={
            "image_url": url, "prompt": prompt, "duration": int(h["clip_seconds"]),
        })
        vurl = _find_video_url(result)
        if not vurl:
            raise RuntimeError(f"Higgsfield tidak mengirim video: {json.dumps(result)[:300]}")
        clips.append(download(vurl, work / f"ai{i:02d}.mp4"))
    return clips


def free_clips(cfg: dict, images: list[Path], work: Path, seconds: float) -> list[Path]:
    """Slow zoom / pan over each photo on a blurred background, 9:16."""
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    per = max(2.5, min(5.0, seconds / max(1, len(images))))
    frames = int(per * fps)
    moves = [
        "z='min(zoom+0.0015,1.25)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "z='if(eq(on,0),1.25,max(zoom-0.0015,1.0))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "z='1.15':x='(iw-iw/zoom)*on/{f}':y='ih/2-(ih/zoom/2)'",
        "z='1.15':x='(iw-iw/zoom)*(1-on/{f})':y='ih/2-(ih/zoom/2)'",
    ]
    out = []
    for i, img in enumerate(images):
        mv = moves[i % len(moves)].replace("{f}", str(frames))
        dest = work / f"free{i:02d}.mp4"
        fg_w = int(W * 0.92)
        filt = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.08[bg];"
                f"[0:v]scale={fg_w * 2}:-2,zoompan={mv}:d={frames}:s={fg_w}x{fg_w}:fps={fps}[fg];"
                f"[bg]loop=-1:1:0,fps={fps}[bgl];[bgl][fg]overlay=(W-w)/2:(H-h)/2-200:shortest=1,format=yuv420p")
        p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", f"{per:.2f}", "-i", str(img),
                            "-filter_complex", filt, "-t", f"{per:.2f}", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "20", "-an", str(dest)], capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"Gagal membuat klip dari foto {img.name}: {p.stderr.strip()[-300:]}")
        out.append(dest)
    return out
