# Afiliasi

Mesin konten affiliate TikTok Shop & Shopee Video yang jalan di laptop sendiri (Mac Intel/Apple Silicon, tanpa GPU).
Terpisah dari Klipin.

**Alur:** produk → skor → naskah (AI gratis + cek kalimat terlarang) → kamu rekam produk pakai HP (tangan saja) →
video 9:16 jadi otomatis (voice-over bahasa Indonesia, subtitle, hook) → folder **Siap Upload** berisi video + caption → upload manual + pasang keranjang.

Upload sengaja tetap manual: API TikTok tidak bisa memasang produk di keranjang kuning, dan posting otomatis massal
melanggar aturan spam. Video AI template / foto diam juga kena sanksi TikTok Shop sejak Agustus 2026.

## Pasang di Mac
1. Download ZIP repo ini, buka (unzip).
2. Klik kanan `Afiliasi.command` → Open. Kalau macOS memblokir ("unidentified developer"): System Settings → Privacy & Security → Open Anyway.
3. Dashboard terbuka di http://127.0.0.1:8010. Lain kali klik ikon **Afiliasi** di Desktop.

Data kamu (pengaturan, database, video jadi) ada di `~/Afiliasi`. Kalau Klipin sudah terpasang, ffmpeg-nya dipakai ulang.

## Mode Full AI + Autopilot (v0.2)
- **Full AI**: upload 2-4 foto produk → video jadi tanpa rekam. Mesin: **Higgsfield** (berbayar, klip AI realistis via API, kunci `API_KEY:API_SECRET`)
  atau **gratis** (foto dibuat bergerak di Mac). Naskah mode AI dilarang mengaku "sudah coba"; caption.txt mengingatkan label AI.
- **Autopilot**: setiap hari (mulai jam X) memilih produk skor terbaik yang punya foto, menulis naskah dengan sudut berbeda, membuat N video, menaruhnya di Siap Upload.
- **Claude Code**: kalau Claude Code terpasang & login di Mac (`curl -fsSL https://claude.ai/install.sh | bash`), Afiliasi memakainya untuk
  menulis naskah dan untuk riset produk viral harian lewat web search (`claude -p`, memakai kuota paket Claude). Hasil riset juga bisa
  dibaca dari `ide/latest.json` di repo ini.

## Belajar dari video viral (v0.3)
Menu **Video Viral**: tempel link TikTok/Shorts (atau minta Claude Code mencarikan). Tiap video didownload (yt-dlp), ditranskrip
(faster-whisper small, CPU), dihitung hook, durasi, tempo bicara, ganti adegan, hashtag. Ringkasannya jadi **panduan gaya** yang
otomatis dipakai saat menulis naskah (Claude/Gemini/Groq/Ollama). Video hanya dipelajari, tidak disimpan.

## Mengikuti referensi "faceless channel pakai Claude" (v0.5)
- Naskah: kalimat pertama "pattern interrupt" (tanpa salam basa-basi), satu rasa penasaran di tengah, gaya ngobrol.
- 3 hook alternatif per naskah + tombol "buat 3 video, beda hook"; menu Hasil menampilkan hook mana yang paling ditonton (uji CTR).
- Naskah massal: 10 produk teratas sekaligus (batch).
- Cover/thumbnail otomatis (cover.jpg) dan suara ElevenLabs opsional.

## Fitur
- **Produk**: tambah manual, import CSV (Shopee Affiliate, FindNiche, EchoTik, Kalodata, Google Sheets), atau cari lewat
  Shopee Affiliate Open API (setelah akun affiliate disetujui). Skor 0-100: harga Rp25-150 rb, komisi ≥10%, rating ≥4,7, terjual.
- **Naskah**: 5 sudut (masalah-solusi, unboxing, review jujur, demo, worth it). Mesin: Gemini / Groq (kunci gratis), Ollama, atau template.
  Setiap naskah dicek dari klaim berlebihan, klaim kesehatan, dan ajakan keluar platform; video tidak dibuat sebelum diperbaiki.
- **Video**: rekaman HP dipotong & disusun 9:16 mengikuti panjang suara, suara asli dikecilkan, voice-over (Microsoft edge-tts atau suara Mac "Damayanti"),
  subtitle kuning-putih, hook 3 detik.
- **Siap Upload**: video + caption + link, tombol salin, tandai sudah diposting, catat views / pesanan / komisi.
- **Hasil**: saran per produk (lanjutkan / ganti). **Kalender jualan**: 12.12 sampai Lebaran 2027.

## Jalankan di Linux/Windows (pengembang)
```
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python -m afiliasi web   # butuh ffmpeg di PATH
```
