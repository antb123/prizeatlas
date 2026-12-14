#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Build the awards website and serve it on localhost. Usage: ./startdev.sh [port] [--en-only]
set -euo pipefail

port=8000
port_set=0
build_options=()
for argument in "$@"; do
	case "$argument" in
		--en-only) build_options=(--en-only) ;;
		*[!0-9]*|"")
			echo "usage: ./startdev.sh [port] [--en-only]" >&2
			exit 2
			;;
		*)
			if (( port_set )); then
				echo "usage: ./startdev.sh [port] [--en-only]" >&2
				exit 2
			fi
			port="$argument"
			port_set=1
			;;
	esac
done
base="http://localhost:${port}/"

if ! python3 - "$port" <<'PY'
import socket
import sys

with socket.socket() as listener:
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(("127.0.0.1", int(sys.argv[1])))
    except OSError:
        raise SystemExit(1)
PY
then
	echo "website server port already in use port=$port" >&2
	exit 1
fi

cd "$(dirname "${BASH_SOURCE[0]}")/datasets"
uv run website/build.py --base-url "$base" "${build_options[@]}" --progress

# Stats the build does not report: what actually landed on disk, and how much the map has to draw.
count_children() { [[ -d "$1" ]] && find "$1" -mindepth 1 -maxdepth 1 -type d | wc -l || echo 0; }

pages="$(find website/dist -name '*.html' | wc -l)"
affiliations="$(count_children website/dist/affiliations)"
people="$(count_children website/dist/people)"
countries="$(count_children website/dist/countries)"
subjects="$(count_children website/dist/subjects)"
size="$(du -sh website/dist | cut -f1)"

# Map points are embedded as one application/json block; count them rather than trusting the database.
map_points="$(python3 - <<'PY'
import json, pathlib, re

page = pathlib.Path("website/dist/map/index.html")
match = re.search(r'<script[^>]*application/json[^>]*>(.*?)</script>', page.read_text(encoding="utf-8"), re.S) if page.exists() else None
data = json.loads(match.group(1)) if match else {}
print(len(data.get("birth", [])), len(data.get("affiliation", [])))
PY
)"

echo "website stats pages=${pages} affiliation_pages=${affiliations} person_pages=${people} country_pages=${countries} subject_pages=${subjects} map_birth=${map_points% *} map_affiliation=${map_points#* } dist=${size}"
echo "website serving base=${base} root=datasets/website/dist"

# --directory rather than cd: the build swaps dist out from under a running server, and a cwd handle would go stale.
exec python3 -m http.server "$port" --directory website/dist
