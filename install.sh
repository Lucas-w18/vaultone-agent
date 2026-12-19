#!/usr/bin/env sh
# One-step setup on Linux or macOS: ./install.sh   (safe to run again: it only adds what is missing)
set -e
cd "$(dirname "$0")"
say() { printf '\n== %s\n' "$1"; }

say "Checking Python (3.12 or newer)"
PY=""
for c in python3.13 python3.12 python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        PY="$c"; break
    fi
done
[ -n "$PY" ] || { echo "Python 3.12+ is not installed (Ubuntu/Debian: sudo apt install python3 python3-venv)."; exit 1; }
echo "using $PY"

if [ ! -x .venv/bin/python ]; then
    say "Making a private Python environment (.venv)"
    "$PY" -m venv .venv || { echo "Could not make .venv. On Ubuntu/Debian: sudo apt install python3-venv"; exit 1; }
fi
VPY=.venv/bin/python

say "Installing VaultOne"
LOG=.venv/pip.log                                   # pip's warnings, shown only if it fails
"$VPY" -m pip install --quiet --upgrade pip 2>"$LOG" &&
    "$VPY" -m pip install --quiet -e . 2>>"$LOG" || { cat "$LOG"; echo "Installing failed (the messages above say why)."; exit 1; }

say "Setting up: your model, what the agent may do, and your own context"
"$VPY" -m harness setup || { echo "Setup failed (see above). Run it again with: ./run.sh setup"; exit 1; }

say "Done"
cat <<'EOF'
  ./run.sh                chat in this terminal
  ./run.sh setup          change the model or your context again
  ./run.sh permissions    see or change what the agent may do without asking
  ./run.sh serve          the phone app (needs Tailscale; see docs/GATEWAY.md)
  ./run.sh serve --show-token   the login code for your phone
  ./run.sh media          what the video studio still needs (docs/SETUP-MEDIA.md)
EOF
