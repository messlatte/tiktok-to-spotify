#!/bin/sh
# Double-click on a Mac: opens the review page (starts its server in the background if needed).
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"$DIR/tiktok-to-spotify" review || { echo; echo "Press Enter to close."; read -r _; }
