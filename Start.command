#!/bin/sh
# Double-click on a Mac: opens the start page in your browser (starts the local server in the background if needed).
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"$DIR/tiktok-to-spotify" || { echo; echo "Press Enter to close."; read -r _; }
