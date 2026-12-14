#!/bin/bash
# Afiliasi untuk macOS (Intel atau Apple Silicon), tanpa Homebrew.
# Pertama kali: install semua yang dibutuhkan ke folder ini (tools/ dan .venv/), lalu buka dashboard.
# Berikutnya: langsung buka dashboard.
# Cara pakai:  bash mac.sh
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"
# Semua file milik kamu (pengaturan, klip, program pendukung) disimpan di ~/Afiliasi,
# jadi folder aplikasi ini boleh diganti versi baru kapan saja tanpa kehilangan apa pun.
export AFILIASI_HOME="$HOME/Afiliasi"
BIN="$AFILIASI_HOME/tools/bin"
VENV="$AFILIASI_HOME/venv"
mkdir -p "$BIN"
export PATH="$BIN:$PATH"
export UV_PYTHON_INSTALL_DIR="$AFILIASI_HOME/tools/python"
TMP="$(mktemp -d)"

# Sudah jalan? Cukup buka dashboard-nya.
if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:8010/"; then
  echo "Afiliasi sudah jalan. Membuka dashboard..."
  open "http://127.0.0.1:8010"
  exit 0
fi

MACOS="$(sw_vers -productVersion)"
ARCH="$(uname -m)"
echo "== Afiliasi | macOS $MACOS | $ARCH =="
if [ "${MACOS%%.*}" -lt 11 ]; then
  echo "macOS kamu ($MACOS) terlalu lama. Afiliasi butuh macOS 11 (Big Sur) atau lebih baru."
  exit 1
fi

step() { echo; echo ">> $1"; }

# Sudah pakai Klipin? Pakai ulang program yang sudah didownload (hemat waktu dan kuota).
for f in ffmpeg ffprobe uv; do
  if [ ! -x "$BIN/$f" ] && [ -x "$HOME/Klipin/tools/bin/$f" ]; then cp "$HOME/Klipin/tools/bin/$f" "$BIN/$f"; fi
done

# 1. uv: pengelola Python (download Python 3.12 sendiri, tidak mengganggu Python bawaan Mac)
if [ ! -x "$BIN/uv" ]; then
  step "Download uv (pengelola Python)"
  if [ "$ARCH" = "arm64" ]; then T="aarch64-apple-darwin"; else T="x86_64-apple-darwin"; fi
  curl -fL# "https://github.com/astral-sh/uv/releases/latest/download/uv-$T.tar.gz" -o "$TMP/uv.tgz"
  tar -xzf "$TMP/uv.tgz" -C "$TMP"
  cp "$TMP/uv-$T/uv" "$BIN/uv"
  chmod +x "$BIN/uv"
fi

# 2. ffmpeg + ffprobe (build statis, sudah termasuk libass untuk subtitle)
get_ff() {  # $1 = ffmpeg | ffprobe
  [ -x "$BIN/$1" ] && return 0
  if [ "$ARCH" = "arm64" ]; then A="arm64"; else A="x64"; fi
  if curl -fL# "https://github.com/eugeneware/ffmpeg-static/releases/latest/download/$1-darwin-$A.gz" -o "$TMP/$1.gz"; then
    gunzip -f "$TMP/$1.gz" && mv "$TMP/$1" "$BIN/$1"
  else
    echo "   Sumber pertama gagal, coba sumber cadangan..."
    if [ "$1" = "ffmpeg" ]; then U="https://evermeet.cx/ffmpeg/getrelease/zip"; else U="https://evermeet.cx/ffmpeg/getrelease/ffprobe/zip"; fi
    curl -fL# "$U" -o "$TMP/$1.zip" && unzip -o -q "$TMP/$1.zip" -d "$BIN"
  fi
  chmod +x "$BIN/$1"
  xattr -d com.apple.quarantine "$BIN/$1" 2>/dev/null || true
}
if [ ! -x "$BIN/ffmpeg" ] || [ ! -x "$BIN/ffprobe" ]; then
  step "Download ffmpeg (sekitar 50 MB)"
  get_ff ffmpeg
  get_ff ffprobe
fi

# 3. Python 3.12 + library
if [ ! -x "$VENV/bin/python" ]; then
  step "Siapkan Python 3.12"
  uv venv --python 3.12 "$VENV"
fi
step "Cek library Python (pertama kali agak lama)"
uv pip install --python "$VENV/bin/python" -q -r requirements.txt

# 4. Config + pindahkan data dari versi lama (kalau ada)
[ -f config.toml ] && [ ! -f "$AFILIASI_HOME/config.toml" ] && mv config.toml "$AFILIASI_HOME/config.toml"
[ -d data ] && [ ! -d "$AFILIASI_HOME/data" ] && mv data "$AFILIASI_HOME/data"
if [ ! -f "$AFILIASI_HOME/config.toml" ]; then
  cp config.example.toml "$AFILIASI_HOME/config.toml"
  echo "   Pengaturan dibuat: ~/Afiliasi/config.toml"
fi

# 5. Ikon Afiliasi di Desktop (klik dua kali untuk membuka Afiliasi)
SHORTCUT="$HOME/Desktop/Afiliasi.command"
printf '#!/bin/bash\nbash "%s/mac.sh"\n' "$ROOT" > "$SHORTCUT"
chmod +x "$SHORTCUT"

if ! ffmpeg -hide_banner -filters 2>/dev/null | grep -q " ass "; then
  echo "PERINGATAN: ffmpeg ini tidak punya libass, subtitle tidak bisa dibakar ke video."
fi
rm -rf "$TMP"

echo
echo "=================================================================="
echo " Afiliasi siap! Dashboard terbuka di browser: http://127.0.0.1:8010"
echo " Biarkan jendela ini terbuka (boleh di-minimize)."
echo " Untuk mematikan: klik tombol 'Stop Afiliasi' di dashboard."
echo " Lain kali: klik dua kali ikon 'Afiliasi' di Desktop."
echo "=================================================================="
mkdir -p "$AFILIASI_HOME/Siap Upload"
( sleep 4; open "http://127.0.0.1:8010" ) &
exec "$VENV/bin/python" -m afiliasi web
