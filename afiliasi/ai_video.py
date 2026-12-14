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


def search_images(query: str, n: int = 3) -> list[str]:
    """Best effort: DuckDuckGo image search (no key)."""
    q = urllib.parse.quote(query)
    page = _get(f"https://duckduckgo.com/?q={q}&iax=images&ia=images")
    m = re.search(r'vqd=["\']?([\d-]+)', page)
    if not m:
        return []
    data = json.loads(_get(f"https://duckduckgo.com/i.js?l=id-id&o=json&q={q}&vqd={m.group(1)}&f=,,,,,&p=1",
                           {"Referer": "https://duckduckgo.com/"}))
    out = []
    for r in data.get("results", []):
        u = r.get("image", "")
        if u.startswith("http") and (r.get("width") or 0) >= 400:
            out.append(u)
        if len(out) >= n:
            break
    return out


def auto_images(data_dir: Path, product: dict, n: int = 3) -> int:
    """Find product photos by itself: shop page photo first, then image search. Returns photos saved."""
    folder = data_dir / "foto" / str(product["id"])
    folder.mkdir(parents=True, exist_ok=True)
    urls = []
    if product.get("link"):
        try:
            u = og_image(product["link"])
            if u:
                urls.append(u)
        except Exception:  # noqa: BLE001
            pass
    try:
        urls += search_images(product["name"] + " produk", n)
    except Exception:  # noqa: BLE001
        pass
    saved = 0
    for i, u in enumerate(dict.fromkeys(urls)):
        if saved >= n:
            break
        dest = folder / f"auto{i:02d}.jpg"
        try:
            download(u, dest, 30)
            subprocess.run(["ffprobe", "-v", "error", str(dest)], check=True, capture_output=True)
            saved += 1
        except Exception:  # noqa: BLE001
            dest.unlink(missing_ok=True)
    return saved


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
