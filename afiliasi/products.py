"""Product research: score products, import CSV exports, search the Shopee Affiliate Open API."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import ssl
import time
import urllib.request

from . import db

# Seasonal calendar (Indonesia). Dates for Ramadan/Lebaran are BRIN predictions; Kemenag decides.
CALENDAR = [
    ("2026-12-12", "Harbolnas 12.12", "Diskon besar semua marketplace. Konten 'barang worth it di bawah 100 ribu'."),
    ("2026-12-25", "Gajian + Natal", "Payday sale 25-31 Des. Kado, dekorasi, perlengkapan rumah."),
    ("2027-01-01", "Tahun Baru / 1.1", "Flash sale 1.1. Konten 'resolusi': rapi-rapi rumah, skincare rutin."),
    ("2027-01-15", "Mulai konten persiapan Ramadan", "Mukena, sajadah, toples kue, hampers, kurma, alat masak, perlengkapan mudik."),
    ("2027-02-08", "Awal Ramadan (perkiraan)", "Puncak belanja. Sahur cepat, takjil, baju Lebaran, skincare tahan puasa."),
    ("2027-03-09", "Idul Fitri (perkiraan 9-10 Mar)", "Baju Lebaran sampai H-10, lalu alat mudik dan hampers. Setelah Lebaran: evaluasi."),
]

# Words that suggest a product needs extra care (health claims, BPOM).
RISKY_CATEGORIES = ("suplemen", "obat", "pelangsing", "diet", "herbal", "pemutih", "whitening", "jamu")


def score(p: dict, f: dict) -> tuple[int, list[str], list[str]]:
    """0-100 score + reasons it is good + warnings. Based on the criteria in the research report."""
    good, bad, s = [], [], 0
    price, com, rating, sold = p.get("price") or 0, p.get("commission") or 0, p.get("rating") or 0, p.get("sold") or 0
    if price:
        if f["min_price"] <= price <= f["max_price"]:
            s += 25
            good.append("harga pas untuk beli spontan")
        elif price < f["min_price"]:
            s += 10
            bad.append("harga sangat murah, komisinya kecil")
        else:
            s += 5
            bad.append("harga di atas Rp150 ribu, orang lebih mikir dulu")
    if com:
        if com >= f["min_commission"]:
            s += 30 + min(10, int(com - f["min_commission"]))
            good.append(f"komisi {com:g}%")
        else:
            s += int(20 * com / f["min_commission"])
            bad.append(f"komisi cuma {com:g}%")
    if rating:
        if rating >= f["min_rating"]:
            s += 15
            good.append(f"rating {rating:g}")
        else:
            bad.append(f"rating {rating:g} (risiko retur/komplain)")
    if sold:
        if sold >= f["min_sold"]:
            s += 10 + min(10, int(sold / 1000))
            good.append(f"terjual {sold:,}".replace(",", "."))
        else:
            bad.append("penjualan masih sedikit")
    text = f"{p.get('name', '')} {p.get('category', '')}".lower()
    if any(w in text for w in RISKY_CATEGORIES):
        s -= 15
        bad.append("kategori berisiko: wajib cek BPOM, jangan klaim kesehatan")
    return max(0, min(100, s)), good, bad


# ---------- CSV import ----------
# Column names seen in exports from Shopee Affiliate, FindNiche, EchoTik, Kalodata etc.
ALIASES = {
    "name": ("name", "nama", "product name", "nama produk", "product", "produk", "title", "judul", "item name"),
    "link": ("link", "url", "offer link", "affiliate link", "link affiliate", "product link", "link produk", "short link"),
    "price": ("price", "harga", "harga (rp)", "price (idr)", "avg price", "harga rata-rata"),
    "commission": ("commission", "komisi", "commission rate", "komisi (%)", "tingkat komisi", "commission %"),
    "rating": ("rating", "ratingstar", "rating star", "bintang"),
    "sold": ("sold", "terjual", "sales", "penjualan", "units sold", "item sold"),
    "category": ("category", "kategori"),
    "shop": ("shop", "toko", "shop name", "nama toko", "seller"),
    "image": ("image", "gambar", "image url", "imageurl"),
}


def _num(v) -> float:
    s = str(v or "").lower().replace("rp", "").replace("%", "").strip()
    mult = 1
    for suf, m in (("rb", 1e3), ("k", 1e3), ("jt", 1e6), ("m", 1e6)):
        if s.endswith(suf):
            s, mult = s[: -len(suf)].strip(), m
            break
    # "12.500" (Indonesian thousands) vs "4.8" (decimal)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    s = s.replace(",", ".") if s.count(",") == 1 and "." not in s else s.replace(",", "")
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) * mult if m else 0.0


def import_csv(raw: bytes, platform: str) -> int:
    text = raw.decode("utf-8-sig", errors="replace")
    dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t") if text.strip() else csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    n = 0
    for r in rows:
        low = {(k or "").strip().lower(): v for k, v in r.items()}
        p = {}
        for field, names in ALIASES.items():
            for nm in names:
                if nm in low and str(low[nm]).strip():
                    p[field] = low[nm].strip()
                    break
        if not p.get("name"):
            continue
        com = _num(p.get("commission"))
        if 0 < com < 1:  # 0.12 -> 12%
            com *= 100
        db.insert("products", {
            "name": p["name"][:200], "platform": platform, "link": p.get("link", ""),
            "price": int(_num(p.get("price"))), "commission": round(com, 2), "rating": _num(p.get("rating")),
            "sold": int(_num(p.get("sold"))), "category": p.get("category", ""), "shop": p.get("shop", ""),
            "image": p.get("image", ""), "source": "csv",
        })
        n += 1
    return n


# ---------- Shopee Affiliate Open API ----------
# Official, free, needs an approved Shopee Affiliate account + App ID/Secret from the
# Open API page in the affiliate dashboard. Field names follow the public docs (productOfferV2);
# if Shopee changes them, the error message is shown in the dashboard.
QUERY = """{productOfferV2(keyword: %s, sortType: %d, page: %d, limit: %d) {
  nodes { itemId productName commissionRate price sales ratingStar imageUrl offerLink productLink shopName }
}}"""


def shopee_search(cfg: dict, keyword: str, sort: int = 2, limit: int = 30) -> int:
    """sort: 1 relevan, 2 terlaris, 5 komisi tertinggi. Returns number of products saved."""
    s = cfg["shopee"]
    if not s["app_id"] or not s["secret"]:
        raise RuntimeError("App ID / Secret Shopee belum diisi di Pengaturan.")
    payload = json.dumps({"query": QUERY % (json.dumps(keyword), sort, 1, limit)}, separators=(",", ":"))
    ts = str(int(time.time()))
    sig = hashlib.sha256((s["app_id"] + ts + payload + s["secret"]).encode()).hexdigest()
    req = urllib.request.Request(s["endpoint"], data=payload.encode(), headers={
        "Content-Type": "application/json",
        "Authorization": f"SHA256 Credential={s['app_id']}, Timestamp={ts}, Signature={sig}",
    })
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
        data = json.loads(r.read())
    if data.get("errors"):
        raise RuntimeError(f"Shopee menolak: {data['errors'][0].get('message')}")
    nodes = (((data.get("data") or {}).get("productOfferV2") or {}).get("nodes")) or []
    for nd in nodes:
        rate = float(nd.get("commissionRate") or 0)
        db.insert("products", {
            "name": nd.get("productName", "")[:200], "platform": "shopee",
            "link": nd.get("offerLink") or nd.get("productLink") or "",
            "price": int(float(nd.get("price") or 0)), "commission": round(rate * 100 if rate < 1 else rate, 2),
            "rating": float(nd.get("ratingStar") or 0), "sold": int(nd.get("sales") or 0),
            "shop": nd.get("shopName", ""), "image": nd.get("imageUrl", ""), "source": "shopee-api",
            "notes": f"Kata kunci: {keyword}",
        })
    return len(nodes)
