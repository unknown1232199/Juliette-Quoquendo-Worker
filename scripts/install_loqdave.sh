#!/bin/sh
set -eu

VERSION="2026.11.01"
REPOSITORY="wagwan-piffting-blud/ENDEC_Dave"
ASSET="loqdave-linux-amd64"
DEST_DIR="${LOQ_DAVE_DIR:-$(pwd)/bin}"
DEST="$DEST_DIR/loqdave"
URL="https://github.com/$REPOSITORY/releases/download/$VERSION/$ASSET"

if [ "$(uname -m)" != "x86_64" ]; then
    echo "LoqDave Linux binary requires x86_64; detected: $(uname -m)" >&2
    exit 1
fi

mkdir -p "$DEST_DIR"
TMP="$DEST.tmp"
trap 'rm -f "$TMP"' EXIT HUP INT TERM

if command -v curl >/dev/null 2>&1; then
    curl --fail --location --silent --show-error "$URL" -o "$TMP"
elif command -v wget >/dev/null 2>&1; then
    wget -q "$URL" -O "$TMP"
else
    echo "curl or wget is required to download LoqDave" >&2
    exit 1
fi

if [ ! -s "$TMP" ]; then
    echo "Downloaded LoqDave binary is empty" >&2
    exit 1
fi

chmod 755 "$TMP"
mv "$TMP" "$DEST"
"$DEST" --help >/dev/null 2>&1 || {
    echo "Downloaded file did not pass the LoqDave startup check" >&2
    exit 1
}

echo "LoqDave $VERSION installed at $DEST"
