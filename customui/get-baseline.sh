#!/usr/bin/env bash
# Fetch and unpack the factory Web-UI for FI8910W (version 2.4.10.13) from foscam.eu.
# This produces customui/baseline/ — the starting point for our modifications.
#
# This script is reproducible: source URL is the official Foscam-EU
# product-attachments endpoint, and the resulting Web-UI .bin has md5
# 4e99b01949c4e1057973973c28a9b672 (verified 2026-06-07).

set -euo pipefail
cd "$(dirname "$0")"

BIN=factory-2.4.10.13.bin
EXPECTED_MD5=4e99b01949c4e1057973973c28a9b672

if [ ! -f "$BIN" ]; then
  DOWNLOAD_DIR=$(mktemp -d "${TMPDIR:-/tmp}/foscam-baseline.XXXXXX")
  trap 'rm -rf "$DOWNLOAD_DIR"' EXIT
  echo ">> downloading Foscam firmware bundle..."
  curl -fsSL --max-time 120 -A "Mozilla/5.0" -o "$DOWNLOAD_DIR/firmware.zip" \
    "https://www.foscam.eu/productattachments/index/download?id=456"
  echo ">> extracting Web-UI..."
  unzip -j -o "$DOWNLOAD_DIR/firmware.zip" "Web UI/2.4.10.13.bin" -d "$DOWNLOAD_DIR"
  mv "$DOWNLOAD_DIR/2.4.10.13.bin" "$BIN"
fi

ACTUAL_MD5=$(md5 -q "$BIN" 2>/dev/null || md5sum "$BIN" | cut -d' ' -f1)
if [ "$ACTUAL_MD5" != "$EXPECTED_MD5" ]; then
  echo "!! md5 mismatch: $ACTUAL_MD5 != $EXPECTED_MD5" >&2
  exit 1
fi
echo ">> md5 OK ($ACTUAL_MD5)"

python3 webui_pack.py unpack "$BIN" baseline
echo ">> baseline ready at customui/baseline/"
