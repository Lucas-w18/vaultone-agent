# Installing VaultOne

Python 3.12+ is the only requirement for pip; the one-line installers and a
checkout also need git. Every path is safe to run again.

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

Both clone into `~/.local/share/vaultone` (`%LOCALAPPDATA%\vaultone` on Windows;
set `VAULTONE_DIR` for another folder), make a private `.venv` there and run the
setup questions. Running it again updates that folder. Start it from there with
`./run.sh` (Windows: `run.cmd`). With no terminal to ask in (CI, a container),
the Linux/macOS one takes the setup defaults and downloads no model.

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
```

`vaultone` and `harness` are the same command. Media generation
(images, video, music, 3D) is optional and separate: see
[SETUP-MEDIA.md](SETUP-MEDIA.md).
