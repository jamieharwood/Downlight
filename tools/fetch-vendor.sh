#!/usr/bin/env bash
# Downloads KaTeX and Mermaid into downlight/assets/vendor/ for running Downlight from source.
# The snap build fetches the same versions itself (see the katex and mermaid parts in
# snap/snapcraft.yaml); keep the versions here in step with it.
set -euo pipefail

KATEX_VERSION=0.16.11
MERMAID_VERSION=11.4.0

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
vendor="$root/downlight/assets/vendor"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fetch() { # name version
    local url="https://registry.npmjs.org/$1/-/$1-$2.tgz"
    echo "Fetching $url"
    mkdir -p "$tmp/$1"
    curl -fsSL "$url" -o "$tmp/$1.tgz"
    tar -xzf "$tmp/$1.tgz" -C "$tmp/$1" # npm tarballs unpack to package/
}

fetch katex "$KATEX_VERSION"
fetch mermaid "$MERMAID_VERSION"

rm -rf "$vendor/katex" "$vendor/mermaid"
mkdir -p "$vendor/katex/fonts" "$vendor/mermaid"
cp "$tmp/katex/package/dist/katex.min.js" "$tmp/katex/package/dist/katex.min.css" "$vendor/katex/"
cp -r "$tmp/katex/package/dist/fonts/." "$vendor/katex/fonts/"
cp "$tmp/mermaid/package/dist/mermaid.min.js" "$vendor/mermaid/"

echo "KaTeX $KATEX_VERSION and Mermaid $MERMAID_VERSION are in $vendor"
