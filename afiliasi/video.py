"""Turn your own phone recordings + a script into a finished 9:16 video with voice-over and subtitles."""
from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import ai_video, db, voice
from .config import HOME


def _ff(args: list[str]) -> None:
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg gagal: {p.stderr.strip()[-400:]}")


def _has_audio(path: Path) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True)
    return bool(out.stdout.strip())


def _ass_color(hex_: str) -> str:
    h = hex_.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _ts(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass(path: Path, cfg: dict, hook: str, chunks: list[tuple[float, float, str]], total: float) -> None:
    v = cfg["video"]
    W, H = v["width"], v["height"]
    white, hi = _ass_color(v["caption_color"]), _ass_color(v["highlight_color"])
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{v['font']},{v['caption_size']},{white},{white},&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,6,2,2,60,60,{int(H * 0.30)},1",
        f"Style: Hook,{v['font']},{v['hook_size']},&H00000000,&H00000000,{hi},{hi},1,0,0,0,100,100,0,0,3,18,0,8,70,70,{int(H * 0.12)},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook:
        end = min(total, float(v["hook_seconds"]) or total)
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(end)},Hook,,0,0,0,,{_esc(hook.upper())}")
    for i, (a, b, txt) in enumerate(chunks):
        words = _esc(txt.upper()).split()
        # highlight the last word of each chunk in yellow, the way viral captions do
        if len(words) > 1:
            words[-1] = "{\\c" + hi + "}" + words[-1] + "{\\c" + white + "}"
        nxt = chunks[i + 1][0] if i + 1 < len(chunks) else b
        lines.append(f"Dialogue: 0,{_ts(a)},{_ts(max(b, min(nxt, b + 0.3)))},Cap,,0,0,0,,{' '.join(words)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _segments(clips: list[Path], total: float) -> list[tuple[Path, float, float]]:
    """Use every clip at least once, in order, looping if the recordings are shorter than the voice-over."""
    lens = [voice.duration(c) for c in clips]
    if not any(l > 0.3 for l in lens):
        raise RuntimeError("Rekaman tidak bisa dibaca. Coba simpan ulang video dari HP (format MP4/MOV).")
    share = max(1.5, total / len(clips))
    segs, t, i, used = [], 0.0, 0, {}
    while t < total - 0.05:
        k = i % len(clips)
        i += 1
        if lens[k] <= 0.3:
            continue
        start = used.get(k, 0.0)
        if start >= lens[k] - 0.3:
            start = 0.0
        take = min(share, lens[k] - start, total - t)
        if take < 0.4 and total - t > 0.4:
            used[k] = 0.0
            continue
        segs.append((clips[k], start, take))
        used[k] = start + take
        t += take
    return segs


def _fonts_dir(cfg: dict) -> str:
    if cfg["video"]["fonts_dir"]:
        return cfg["video"]["fonts_dir"]
    if platform.system() == "Darwin":
        return "/System/Library/Fonts/Supplemental"
    return ""


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "video"


def make(cfg: dict, video_id: int, clips: list[Path], work: Path) -> Path:
    """Build the final video. Returns the path of the finished mp4 (inside the Siap Upload folder)."""
    v = db.one("SELECT * FROM videos WHERE id=?", (video_id,))
    s = db.one("SELECT * FROM scripts WHERE id=?", (v["script_id"],))
    p = db.one("SELECT * FROM products WHERE id=?", (v["product_id"],))
    vc = cfg["video"]
    W, H, fps = vc["width"], vc["height"], vc["fps"]

    def stage(msg: str) -> None:
        db.update("videos", video_id, stage=msg)

    stage("Membuat suara (voice-over)")
    text = f"{s['body']} {s['cta']}".strip()
    voice_wav, chunks = voice.speak(cfg, text, work / "voice")
    total = voice.duration(voice_wav) + 0.5

    kind = v.get("kind") or "rekaman"
    if kind != "rekaman":
        imgs = ai_video.product_images(cfg["general"]["data_dir"], p)
        if not imgs:
            raise RuntimeError("Produk ini belum punya foto. Upload foto produk (screenshot dari toko) di halaman produk.")
        if kind == "higgsfield":
            clips = ai_video.higgsfield_clips(cfg, imgs, p["name"], work, stage)
        else:
            stage("Membuat gerakan dari foto produk")
            clips = ai_video.free_clips(cfg, imgs, work, total)

    stage("Memotong dan merapikan video")
    parts = []
    for n, (clip, start, take) in enumerate(_segments(clips, total)):
        out = work / f"seg{n:02d}.mp4"
        audio = ["-map", "0:a:0"] if _has_audio(clip) else ["-map", "1:a:0"]
        _ff(["-ss", f"{start:.2f}", "-t", f"{take:.2f}", "-i", str(clip), "-f", "lavfi", "-t", f"{take:.2f}",
             "-i", "anullsrc=r=44100:cl=stereo",
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={fps},format=yuv420p",
             "-map", "0:v:0", *audio, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
             "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest", str(out)])
        parts.append(out)
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{x.name}'\n" for x in parts))
    base = work / "base.mp4"
    _ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(base)])

    stage("Menempel suara dan subtitle")
    ass = work / "subs.ass"
    hook = v.get("hook") or s["hook"]
    write_ass(ass, cfg, hook, chunks, total)
    fd = _fonts_dir(cfg)
    sub = f"subtitles=subs.ass" + (f":fontsdir='{fd}'" if fd else "")
    vol = float(cfg["voice"]["original_audio_volume"])
    final = work / "final.mp4"
    _final(work, base, voice_wav, sub, vol, total, vc)

    stage("Menyimpan ke folder Siap Upload")
    day = time.strftime("%Y-%m-%d")
    folder = HOME / "Siap Upload" / f"{day} {video_id:03d} {slug(p['name'])}"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / "video.mp4"
    shutil.copy(final, dest)
    _ff(["-ss", "1", "-i", str(dest), "-frames:v", "1", "-vf", "scale=360:-1", str(folder / "thumb.jpg")])
    try:
        make_cover(base, hook, folder / "cover.jpg")  # frame without burned-in subtitles
    except Exception:  # noqa: BLE001  the cover is a bonus, never fail the video for it
        pass
    shots = json.loads(s["shots"] or "[]")
    (folder / "caption.txt").write_text(
        f"CAPTION (salin ke TikTok / Shopee Video):\n{s['caption']}\n\n"
        f"PRODUK: {p['name']}\nLINK: {p['link'] or '-'}\n\n"
        "SEBELUM POSTING:\n"
        "- TikTok: pasang produk di keranjang kuning saat upload (tombol 'Tambah link' > Produk).\n"
        "- Shopee Video: tambahkan produk dari menu 'Produk' saat upload.\n"
        + ("- WAJIB: nyalakan label 'Konten buatan AI' (TikTok: Pengaturan lainnya > Konten AI; Shopee: tandai AI). Video ini dibuat AI.\n"
           if kind != "rekaman" else "- Suara dari Microsoft/Mac (TTS) tidak wajib label AI.\n") +
        "- Jangan klaim kamu sudah memakai produk ini kalau belum.\n"
        "- Jangan upload video yang sama persis ke dua akun TikTok.\n\n"
        f"NASKAH:\n{s['body']} {s['cta']}\n\nADEGAN YANG DIREKAM:\n" + "\n".join(f"- {x}" for x in shots) + "\n",
        encoding="utf-8")
    return dest


def make_cover(video: Path, hook: str, out: Path) -> None:
    """Cover / thumbnail: a frame from the video with the hook in big text (for Shopee Video, YouTube, TikTok cover)."""
    from .ai_video import FONTS, _wrap
    font = next((f for f in FONTS if Path(f).exists()), "")
    fnt = f":fontfile='{font}'" if font else ""
    txt = out.with_suffix(".txt")
    txt.write_text("\n".join(_wrap(hook.upper(), 13)[:4]), encoding="utf-8")
    vf = (f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,eq=brightness=-0.12,"
          f"drawtext=textfile='{txt}'{fnt}:fontsize=118:line_spacing=20:fontcolor=white:borderw=10:bordercolor=black:"
          f"x=(w-tw)/2:y=(h-th)/2,drawbox=x=0:y=ih-200:w=iw:h=120:color=0xFFE600@0.95:t=fill,"
          f"drawtext=text='CEK KERANJANG KUNING'{fnt}:fontsize=60:fontcolor=black:x=(w-tw)/2:y=h-175")
    try:
        _ff(["-ss", "1.5", "-i", str(video), "-frames:v", "1", "-vf", vf, "-q:v", "3", str(out)])
    finally:
        txt.unlink(missing_ok=True)


def _final(work: Path, base: Path, voice_wav: Path, sub: str, vol: float, total: float, vc: dict) -> None:
    # run from the work folder so the subtitles filter path has no special characters
    args = ["ffmpeg", "-v", "error", "-y", "-i", base.name, "-i", str(voice_wav.relative_to(work)),
            "-filter_complex",
            f"[0:v]{sub}[v];[0:a]volume={vol}[o];[1:a]aresample=44100,volume=1.6[vo];"
            f"[o][vo]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[a]",
            "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "medium",
            "-crf", str(vc["crf"]), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
            "final.mp4"]
    p = subprocess.run(args, cwd=work, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg gagal: {p.stderr.strip()[-400:]}")
