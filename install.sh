#!/usr/bin/env sh
# One-step setup on Linux or macOS: ./install.sh   (safe to run again: it only adds what is missing)
# Without a checkout: curl -fsSL https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.sh | sh
#   needs nothing installed first: uv (astral.sh) brings its own Python, and puts `vaultone` on your PATH.
#   With VAULTONE_DIR set (or an older clone in ~/.local/share/vaultone) it uses a git clone there instead.
set -e
case "$0" in
*install.sh) ;;
*)  DEST="${VAULTONE_DIR:-$HOME/.local/share/vaultone}"
    if [ -z "$VAULTONE_DIR$VAULTONE_REPO" ] && [ ! -d "$DEST/.git" ]; then
        export PATH="$HOME/.local/bin:$PATH"
        if ! command -v uv >/dev/null 2>&1; then
            echo "Getting uv, which brings Python along"
            if command -v curl >/dev/null 2>&1; then curl -LsSf https://astral.sh/uv/install.sh | sh; else wget -qO- https://astral.sh/uv/install.sh | sh; fi
        fi
        echo "Installing VaultOne"
        uv tool install --quiet --upgrade --python 3.12 "${VAULTONE_PACKAGE:-vaultone}" || { echo "Installing failed (the messages above say why)."; exit 1; }
        uv tool update-shell >/dev/null 2>&1 || true
        if [ -f "${VAULTONE_HOME:-$HOME/.vaultone}/models.yaml" ]; then echo "Your settings are kept."
        elif (: </dev/tty) 2>/dev/null; then START=1; else vaultone setup --yes </dev/null; fi
        echo; echo "From now on, in a new terminal: vaultone     (update later: uv tool upgrade vaultone)"
        # the same few questions as any first start, and then straight in
        if [ -n "${START:-}" ]; then exec vaultone </dev/tty; fi
        exit 0
    fi
    echo "Getting VaultOne into $DEST"
    command -v git >/dev/null 2>&1 || { echo "git is not installed (Ubuntu/Debian: sudo apt install git)."; exit 1; }
    if [ -d "$DEST/.git" ]; then
        git -C "$DEST" pull --ff-only || { echo "Could not update $DEST. Move it aside and run this again."; exit 1; }
    else
        git clone --depth 1 "${VAULTONE_REPO:-https://github.com/Lucas-w18/vaultone-agent}" "$DEST"
    fi
    # stdin is this script, so the setup questions need the terminal; without one they take their defaults
    if (: </dev/tty) 2>/dev/null; then exec sh "$DEST/install.sh" </dev/tty; fi
    exec sh "$DEST/install.sh" --yes </dev/null ;;
esac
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
"$VPY" -m harness setup "$@" || { echo "Setup failed (see above). Run it again with: ./run.sh setup"; exit 1; }

say "Done"
cat <<'EOF'
  ./run.sh                chat in this terminal
  ./run.sh setup          change the model or your context again
  ./run.sh permissions    see or change what the agent may do without asking
  ./run.sh serve          the phone app (needs Tailscale; see docs/GATEWAY.md)
  ./run.sh serve --show-token   the login code for your phone
  ./run.sh media          what the video studio still needs (docs/SETUP-MEDIA.md)
EOF
