"""Write scripts (hook, voice-over, CTA, caption, shot list) for a product.

Engines, in order for "auto": Gemini (free API key) -> Groq (free API key) -> Ollama (local) -> templates.
Every script is checked for claims that get TikTok Shop / Shopee affiliates penalised.
"""
from __future__ import annotations

import json
import random
import re
import ssl
import urllib.request

ANGLES = {
    "masalah": "Masalah lalu solusi: buka dengan masalah sehari-hari yang diselesaikan produk ini.",
    "unboxing": "Unboxing dan kesan pertama: buka paket, tunjukkan isi dan detail, reaksi jujur.",
    "jujur": "Review jujur: 2 kelebihan dan 1 kekurangan nyata, lalu untuk siapa produk ini cocok.",
    "demo": "Demo langsung: tunjukkan produk dipakai dari awal sampai hasilnya kelihatan.",
    "harga": "Worth it atau tidak: bandingkan harga dengan manfaat, tanpa menjelekkan merek lain.",
}

# Phrases that trigger "exaggerated / misleading claim" violations or send buyers off-platform.
BANNED = [
    (r"\bdalam \d+ (hari|jam|menit|minggu)\b", "Klaim hasil dalam waktu tertentu dianggap berlebihan."),
    (r"\b(dijamin|garansi hasil|pasti berhasil|100 ?%|terbukti secara klinis)\b", "Janji hasil pasti dianggap klaim berlebihan."),
    (r"\b(menyembuhkan|sembuh|obat|mengobati|anti ?kanker|diabetes|hipertensi)\b", "Klaim kesehatan/medis dilarang untuk affiliate."),
    (r"\b(turun \d+ ?kg|langsing permanen|putih permanen|memutihkan permanen)\b", "Klaim berat badan/pemutih permanen dilarang."),
    (r"\b(paling murah se-?indonesia|termurah|nomor 1 di dunia)\b", "Klaim superlatif tanpa bukti."),
    (r"(wa\.me|whatsapp|dm aku|chat wa|link di bio|beli di luar)", "Mengarahkan pembeli ke luar platform dilarang."),
]

SYSTEM = """Kamu penulis naskah video affiliate TikTok Shop dan Shopee Video Indonesia.
Gaya: bahasa sehari-hari anak muda Indonesia, santai, jujur, tidak lebay. Video tanpa wajah: yang terlihat hanya tangan dan produk.
Aturan WAJIB (melanggar = akun kena sanksi):
- Jangan klaim hasil dalam waktu tertentu ("dalam 3 hari"), jangan janji pasti/100%/dijamin.
- Jangan klaim kesehatan atau medis. Jangan sebut harga pasti (harga berubah), pakai "cek harganya di keranjang kuning".
- Wajib sebut minimal 1 kekurangan atau catatan jujur.
- Jangan arahkan ke WhatsApp/DM/luar aplikasi.
- Hook maksimal 8 kata, harus bikin orang berhenti scroll dalam 3 detik.
- Voice-over 45-80 kata (sekitar 20-35 detik dibaca), kecuali panduan gaya di bawah menyebut jumlah kata lain.
Cara menahan penonton (retensi):
- Kalimat PERTAMA adalah "pattern interrupt": fakta mengejutkan, hasil yang tak terduga, masalah yang bikin kesal,
  atau pertanyaan besar. DILARANG membuka dengan salam/basa-basi ("halo guys", "hai semuanya", "balik lagi", "kali ini aku mau").
- Di tengah, buka satu rasa penasaran ("tapi yang paling bikin kaget...", "dan ini yang jarang orang tahu...")
  lalu jawab sebelum penutup.
- Gaya ngobrol, setiap kalimat mengalir ke kalimat berikutnya, tanpa daftar kaku.""" 


AI_RULE = """
PENTING: video ini dibuat AI dari foto produk, pemilik akun BELUM memakai produknya.
Jangan pakai kalimat pengalaman pribadi ("aku udah coba", "aku pakai seminggu"). Pakai gaya informatif:
"barang ini...", "fiturnya...", "cocok buat...". Ambil fakta hanya dari nama produk dan catatan.
"shots" = 3-4 deskripsi gerakan kamera untuk video AI dari foto produk."""


def _style() -> str:
    try:
        from . import viral
        g = viral.guide()
    except Exception:  # noqa: BLE001
        g = ""
    return f"\nPANDUAN GAYA dari video viral yang sudah dipelajari (ikuti polanya, jangan salin kalimatnya):\n{g}\n" if g else ""


def _prompt(p: dict, angle: str, ai: bool = False) -> str:
    return f"""{SYSTEM}{AI_RULE if ai else ""}{_style()}

Produk: {p['name']}
Kategori: {p.get('category') or '-'}
Catatan dari pemilik akun (pakai ini, jangan mengarang fitur lain): {p.get('notes') or '-'}
Sudut video: {ANGLES[angle]}

Balas HANYA JSON valid dengan kunci:
"hook" (teks besar di layar 3 detik pertama, maksimal 8 kata),
"hooks" (3 hook ALTERNATIF dengan tipe berbeda: fakta mengejutkan, pertanyaan, masalah; masing-masing maksimal 8 kata),
"body" (naskah voice-over lengkap, dimulai dengan kalimat hook),
"cta" (ajakan penutup 1 kalimat, contoh: "Cek keranjang kuning ya, lagi ada diskon"),
"caption" (caption postingan 1-2 kalimat + 4-6 hashtag relevan, termasuk #racuntiktok atau #racunshopee),
"shots" (daftar 4-6 adegan yang harus direkam pakai HP, tangan saja, masing-masing 1 baris pendek)."""


def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def _post(url: str, body: dict, headers: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return json.loads(r.read())


def _gemini(cfg: dict, prompt: str) -> str:
    a = cfg["ai"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{a['gemini_model']}:generateContent"
    d = _post(url, {"contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}},
              {"x-goog-api-key": a["gemini_key"]})
    return d["candidates"][0]["content"]["parts"][0]["text"]


def _groq(cfg: dict, prompt: str) -> str:
    a = cfg["ai"]
    d = _post("https://api.groq.com/openai/v1/chat/completions",
              {"model": a["groq_model"], "temperature": 0.9, "response_format": {"type": "json_object"},
               "messages": [{"role": "user", "content": prompt}]},
              {"Authorization": f"Bearer {a['groq_key']}"})
    return d["choices"][0]["message"]["content"]


def _ollama_model(cfg: dict) -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models", [])]
    except Exception:  # noqa: BLE001
        return None
    if cfg["ai"]["ollama_model"]:
        return cfg["ai"]["ollama_model"]
    for pref in ("qwen2.5", "qwen3", "llama3", "gemma"):
        for n in names:
            if n.startswith(pref):
                return n
    return names[0] if names else None


def _ollama(cfg: dict, prompt: str) -> str:
    model = _ollama_model(cfg)
    d = _post("http://127.0.0.1:11434/api/generate",
              {"model": model, "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0.9}},
              {}, timeout=300)
    return d["response"]


def _claude(cfg: dict, prompt: str) -> str:
    from . import claude_code
    return claude_code.run(prompt + "\nJangan pakai tool apa pun, langsung balas JSON.", timeout=300)


def pick_engine(cfg: dict) -> str:
    e = cfg["ai"]["engine"]
    if e != "auto":
        return e
    from . import claude_code
    if cfg["ai"].get("use_claude", "1") == "1" and claude_code.available():
        return "claude"
    if cfg["ai"]["gemini_key"]:
        return "gemini"
    if cfg["ai"]["groq_key"]:
        return "groq"
    if _ollama_model(cfg):
        return "ollama"
    return "template"


# ---------- templates (no AI needed) ----------
HOOKS = {
    "masalah": ["Nyesel baru tahu barang ini", "Masalah kecil, solusinya ternyata ini", "Kenapa gak dari dulu pakai ini"],
    "unboxing": ["Unboxing {short} yang lagi viral", "Akhirnya beli {short} juga", "Isi paketnya bikin kaget"],
    "jujur": ["Review jujur {short}, worth it gak?", "Jangan beli {short} sebelum nonton ini", "Kelebihan dan kekurangan {short}"],
    "demo": ["Lihat cara pakainya", "{short} ini ternyata berguna banget", "Barang kecil yang kepake banget"],
    "harga": ["{short}: worth it atau zonk?", "Murah tapi kualitasnya gimana?", "Barang di bawah 100 ribu yang worth it"],
}


def _short(name: str) -> str:
    words = re.sub(r"[\[\(].*?[\]\)]", "", name).split()
    return " ".join(words[:3]) if words else name


AI_BODIES = {
    "masalah": "{h} Masalah kecil kayak gini sering bikin ribet, dan {short} ini dibuat buat itu. {p0}. Selain itu, {p1}. "
               "Catatannya, {minus}. Buat harganya, ini termasuk masuk akal.",
    "demo": "{h} Ini {short}. Cara pakainya simpel. {p0}. Terus {p1}. Satu catatan, {minus}.",
    "harga": "{h} {short} ini harganya ramah dompet, tapi {p0}. Plus {p1}. Catatannya, {minus}. Kalau kamu butuh, ini layak dicek.",
    "info": "{h} Ini dia {short}. Yang bikin banyak orang suka: {p0}, dan {p1}. Yang perlu kamu tahu, {minus}. "
            "Cocok buat kamu yang cari yang praktis.",
}


def _template(p: dict, angle: str, ai: bool = False) -> dict:
    short = _short(p["name"])
    notes = [s.strip(" .-") for s in re.split(r"[\n.;]+", p.get("notes") or "") if s.strip(" .-")]
    notes = [n[0].lower() + n[1:] for n in notes]
    options = [h.format(short=short) for h in HOOKS[angle]]
    random.shuffle(options)
    hook, alts = options[0], options[1:]
    h = hook if hook[-1] in ".?!" else hook + "."
    neg = re.compile(r"\b(kurang|kurangnya|minus|minusnya|sayang|sayangnya|tapi|cuma)\b", re.I)
    minus_notes = [n for n in notes if neg.search(n)]
    plus = [n for n in notes if not neg.search(n)][:2] or ["praktis dipakai sehari-hari", "ukurannya pas dan gampang disimpan"]
    if len(plus) == 1:
        plus.append("gampang dipakainya")
    minus = (re.sub(r"^(kekurangannya|kurangnya|minusnya|sayangnya|tapi)\s*,?\s*", "", minus_notes[0], flags=re.I)
             if minus_notes else "kamu perlu baca petunjuknya dulu biar hasilnya maksimal")
    if ai:
        key = angle if angle in AI_BODIES else "info"
        body = AI_BODIES[key].format(h=h, short=short, p0=plus[0].capitalize(), p1=plus[-1], minus=minus)
    else:
      body = {
        "masalah": f"{h} Dulu aku ribet terus, sampai akhirnya nemu {short}. {plus[0].capitalize()}. "
                   f"Yang aku suka, {plus[-1]}. Tapi jujur ya, {minus}. Buat harganya, menurutku ini worth it.",
        "unboxing": f"{h} Kita buka bareng ya. Paketnya rapi, ini dia {short}. Kesan pertama, {plus[0]}. "
                    f"Terus {plus[-1]}. Catatannya, {minus}. Nanti aku update lagi setelah aku pakai seminggu.",
        "jujur": f"{h} Aku udah coba {short}. Kelebihan pertama, {plus[0]}. Kedua, {plus[-1]}. "
                 f"Kekurangannya, {minus}. Jadi cocok buat kamu yang mau yang praktis dan gak mahal.",
        "demo": f"{h} Ini {short}. Cara pakainya gampang banget, lihat ya. {plus[0].capitalize()}. "
                f"Dan {plus[-1]}. Satu catatan, {minus}. Hasilnya kayak gini.",
        "harga": f"{h} Jujur aku ragu pas lihat harganya, tapi ternyata {plus[0]}. Plus {plus[-1]}. "
                 f"Minusnya, {minus}. Kalau kamu butuh, menurutku ini bukan zonk.",
      }[angle]
    tag = re.sub(r"[^a-z0-9]", "", short.lower())[:20]
    return {
        "hook": hook, "hooks": alts, "body": body, "cta": "Cek keranjang kuning ya, siapa tahu lagi diskon.",
        "caption": f"{hook} 👀 #racuntiktok #racunshopee #rekomendasi #{tag or 'barangviral'} #affiliate",
        "shots": ["Close-up produk di meja (2 detik)", "Tangan buka paket / ambil produk",
                  "Tunjukkan detail: tekstur, tombol, ukuran di tangan", "Produk dipakai langsung",
                  "Hasil akhir / sebelum-sesudah", "Produk diletakkan lagi + gerakan tunjuk ke bawah (keranjang)"],
    }


PERSONAL = r"\b(aku|saya) (udah|sudah|baru) (coba|pakai|pake|beli)|\bpengalaman(ku| aku| saya)\b|seminggu (aku|saya) pakai"


GREETING = r"^\s*(halo|hai|hi|hallo|assalamualaikum|selamat (pagi|siang|sore|malam)|balik lagi|kali ini aku|welcome)\b"


def blocking(warnings: list[str]) -> bool:
    """Warnings that must be fixed before a video is made (advice and AI-engine notes are not)."""
    return any(not (w.startswith("AI (") or w.startswith("Saran")) for w in warnings)


def check(text: str, ai: bool = False) -> list[str]:
    out = []
    if re.search(GREETING, text, re.I):
        out.append("Saran: jangan buka dengan salam. Kalimat pertama harus langsung bikin penasaran.")
    if ai:
        m = re.search(PERSONAL, text, re.I)
        if m:
            out.append(f'"{m.group(0)}": video AI tidak boleh mengaku sudah memakai produk (konten menyesatkan).')
    for pat, why in BANNED:
        m = re.search(pat, text, re.I)
        if m:
            out.append(f'"{m.group(0)}": {why}')
    return out


def _parse(raw: str) -> dict:
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    d = json.loads(m.group(0) if m else raw)
    shots = d.get("shots") or []
    if isinstance(shots, str):
        shots = [s for s in shots.splitlines() if s.strip()]
    alts = d.get("hooks") or []
    if isinstance(alts, str):
        alts = [a for a in alts.splitlines() if a.strip()]
    return {"hook": str(d.get("hook", "")).strip(), "body": str(d.get("body", "")).strip(),
            "hooks": [str(a).strip(" -•") for a in alts][:3],
            "cta": str(d.get("cta", "")).strip(), "caption": str(d.get("caption", "")).strip(),
            "shots": [str(s).strip(" -•") for s in shots]}


def write(cfg: dict, product: dict, angle: str, ai: bool = False) -> dict:
    """Return a script dict (hook, body, cta, caption, shots, engine, warnings)."""
    engine = pick_engine(cfg)
    note = ""
    try:
        if engine == "template":
            s = _template(product, angle, ai)
        else:
            fn = {"claude": _claude, "gemini": _gemini, "groq": _groq, "ollama": _ollama}[engine]
            s = _parse(fn(cfg, _prompt(product, angle, ai)))
            if not s["body"]:
                raise ValueError("jawaban AI kosong")
    except Exception as e:  # noqa: BLE001  AI failed: still give the user something usable
        note = f"AI ({engine}) gagal: {str(e)[:150]}. Dipakai template."
        engine = "template"
        s = _template(product, angle, ai)
    s["engine"] = engine
    s["angle"] = angle
    if ai:
        s["shots"] = ["(video AI dari foto produk: tidak perlu rekam)"]
    s["warnings"] = check(" ".join([s["body"], s["hook"], s["cta"], s["caption"]]), ai) + ([note] if note else [])
    return s
