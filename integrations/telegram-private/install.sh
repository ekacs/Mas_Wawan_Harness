#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_APP_DIR="${HOME}/.local/share/herdr-tg-private"
TARGET_BIN_DIR="${HOME}/.local/bin"
TARGET_UNIT_DIR="${HOME}/.config/systemd/user"
CONFIG_DIR="${HOME}/.config/herdr-tg-private"

mkdir -p "${TARGET_APP_DIR}" "${TARGET_BIN_DIR}" "${TARGET_UNIT_DIR}" "${CONFIG_DIR}"
chmod 700 "${CONFIG_DIR}" 2>/dev/null || true

install -m 755 "${SCRIPT_DIR}/bridge.py" "${TARGET_APP_DIR}/bridge.py"
ln -sfn "${TARGET_APP_DIR}/bridge.py" "${TARGET_BIN_DIR}/herdr-tg-private"
install -m 644 "${SCRIPT_DIR}/herdr-tg-private.service" "${TARGET_UNIT_DIR}/herdr-tg-private.service"

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload
  systemctl --user enable herdr-tg-private.service
  if systemctl --user is-active --quiet herdr-tg-private.service; then
    echo "Catatan: layanan herdr-tg-private.service sedang berjalan dan tidak dihentikan oleh installer ini."
    echo "Jalankan 'herdr-tg-private restart' secara manual bila Anda ingin memuat kode bridge.py terbaru."
  fi
else
  echo "Peringatan: systemctl tidak ditemukan. Unit systemd belum diaktifkan." >&2
fi

echo ""
echo "Instalasi berkas selesai ke ${TARGET_APP_DIR} (token/config yang sudah ada tidak diubah)."
echo "Pastikan ${TARGET_BIN_DIR} ada di PATH Anda."
echo "Jalankan \`herdr-tg-private setup\` di terminal interaktif untuk memasangkan token."
