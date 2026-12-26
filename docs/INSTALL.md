# Installing VaultOne

The one-line installers need nothing first. pip needs Python 3.12+, a checkout
also git. Every path is safe to run again and keeps your settings.

## pip, pipx or uv

```sh
python -m pip install vaultone      # in a virtual environment
pipx install vaultone               # or: its own environment, on your PATH
uv tool install vaultone            # the same with uv
vaultone setup                      # model, permissions, your context
```

## One line

**Linux / macOS**

```sh
curl -fsSL https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.sh | sh
```

**Windows** (PowerShell)

```powershell
irm https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.ps1 | iex
```

Both get [uv](https://docs.astral.sh/uv/) if it is missing, which brings its own
Python, install `vaultone` as a command and ask the three setup questions.
Update with `uv tool upgrade vaultone`, remove with `uv tool uninstall vaultone`;
your own files stay in `~/.vaultone`. With no terminal to ask in (CI, a
container) they take the defaults and download no model.

For a git clone you can change, set `VAULTONE_DIR` to its folder first: the
installer clones there, makes a private `.venv` and is started with `./run.sh`
(Windows: `run.cmd`). An older install of that kind is updated in place.

## From a checkout

```sh
git clone https://github.com/Lucas-w18/vaultone-agent
cd vaultone-agent
./install.sh        # Windows: install.cmd (or install.ps1)
```

## After installing

```sh
vaultone --home demo-home init          # rules, templates, settings (separate home)
vaultone permissions                     # what the gate enforces
vaultone setup                           # model, permissions, your context
vaultone doctor                         # one-line fix for anything missing
vaultone bring                          # use what your other AI tools already have
vaultone media setup                    # pictures, video and music for this computer
```

`vaultone` and `harness` are the same command. Media generation
(images, video, music, 3D) is optional; the details are in
[SETUP-MEDIA.md](SETUP-MEDIA.md).
