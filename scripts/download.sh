#!/usr/bin/env bash
set -u

URL="${URL:-https://www.cs.cmu.edu/~enron/enron_mail_20150507.tar.gz}"
DEST="${DEST:-${RAW:-${DATA_DIR:-data}/raw/enron_mail_20150507.tar.gz}}"
EXPECTED_SIZE="${EXPECTED_SIZE:-443254787}"
EXPECTED_SHA256="${EXPECTED_SHA256:-b3da1b3fe0369ec3140bb4fbce94702c33b7da810ec15d718b3fadf5cd748ca7}"

file_size() { wc -c < "$1" | tr -d ' '; }

file_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

verify() {
  local size sum
  size=$(file_size "$DEST")
  if [ "$size" != "$EXPECTED_SIZE" ]; then
    echo "download: size mismatch: expected $EXPECTED_SIZE, got $size" >&2
    return 1
  fi
  sum=$(file_sha256 "$DEST")
  if [ "$sum" != "$EXPECTED_SHA256" ]; then
    echo "download: SHA-256 mismatch: expected $EXPECTED_SHA256, got $sum" >&2
    return 1
  fi
}

mkdir -p "$(dirname "$DEST")"

if [ -f "$DEST" ]; then
  size=$(file_size "$DEST")
  if [ "$size" -ge "$EXPECTED_SIZE" ]; then
    if verify; then
      echo "download: $DEST present and verified, skipping"
      exit 0
    fi
    echo "download: file kept at $DEST" >&2
    exit 1
  fi
fi

echo "download: fetching $URL"
if ! curl -fL -C - -o "$DEST" "$URL"; then
  echo "download: curl failed; partial file kept at $DEST, rerun to resume" >&2
  exit 1
fi

if verify; then
  echo "download: ok"
else
  echo "download: file kept at $DEST" >&2
  exit 1
fi
