#!/usr/bin/env bash
# Downloads the product photos listed in frontend/images/sources.txt into frontend/images/.
# Each line is:  <file name>  <image link>   (lines without a link are skipped)
set -euo pipefail
cd "$(dirname "$0")/../frontend/images"

while read -r name url; do
  [[ -z "${name:-}" || "$name" == \#* || -z "${url:-}" ]] && continue
  echo "Downloading $name"
  curl -fsSL --max-time 30 -o "$name.png" "$url" || echo "  could not download $name, skipping"
done < sources.txt
echo "Done. Rebuild the frontend image to pick the photos up."
