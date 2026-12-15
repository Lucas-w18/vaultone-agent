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

say "Making your private home (~/.vaultone)"
"$VPY" -m harness init

say "Checking Ollama (runs the AI model)"
if ! command -v ollama >/dev/null 2>&1; then
    echo "Ollama is not installed: see https://ollama.com/download, then run this again to finish."
    exit 1
fi
MODEL=$("$VPY" -c "import yaml; d = yaml.safe_load(open('models.yaml', encoding='utf-8')); print(d['models'][d['default']]['model'])")
if ollama list | grep -qF "$MODEL"; then
    echo "$MODEL is already downloaded"
else
    echo "The default model is $MODEL (about 36 GB; it needs a GPU with 24 GB+ or lots of RAM)."
    echo "A smaller one works too: put its name in models.yaml under 'model:' and run this again."
    printf 'Download %s now? [Y/n] ' "$MODEL"; read -r ans || ans=n
    case "$ans" in [nN]*) ;; *) ollama pull "$MODEL" ;; esac
fi

say "Done"
cat <<'EOF'
  ./run.sh                chat in this terminal
  ./run.sh serve          the phone app (needs Tailscale; see docs/GATEWAY.md)
  ./run.sh serve --show-token   the login code for your phone
  ./run.sh media          what the video studio still needs (docs/SETUP-MEDIA.md)
EOF
