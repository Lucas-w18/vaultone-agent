# Phone gateway — `harness serve`

A small web UI for the harness that you can open on your phone over Tailscale.
It uses only the Python standard library, one HTML page and plain JS, with no build step.

## Set up your phone

1. Install [Tailscale](https://tailscale.com/download) on the PC and on your
   phone, and sign in on both with the same account. (Tailscale is a private
   network between your own devices. Nobody else can reach the app.)
2. On the PC run `run.cmd serve` (Linux/macOS: `./run.sh serve`). It prints
   addresses like `open http://100.x.y.z:8765/` and, the first time, a token.
3. On the phone, open the `100.` address in the browser and paste the token.
4. Optional: in Safari tap Share → **Add to Home Screen**, so it opens like an app.

Keep the window open while you use it, or have it start with the PC (see
"Run it at logon" below). Lost the token? `run.cmd serve --show-token`.

## Reference

```
python -m harness serve                 # 127.0.0.1:8765 + your Tailscale IP:8765
python -m harness serve --show-token    # print the login token
python -m harness serve --rotate-token  # new token; every device must log in again
python -m harness serve --no-tailscale  # loopback only
```

On first run it creates `<home>/gateway_token` and prints it. On the phone,
open `http://<tailscale-ip>:8765/` (or `http://<machine>.<tailnet>.ts.net:8765/`),
paste the token once (let your phone save it: the form is password-manager friendly),
and the cookie keeps you logged in until you tap **Log out** or rotate the token.
(It lasts 400 days, the browser maximum, and renews on every visit.)

## Modes

| Mode | What the model gets | Gate |
|---|---|---|
| **chat** | no tools at all: the tool list is empty in code (`loop.CHAT_TOOLS = ()`), and no dispatcher exists | nothing to judge; any model, including red-team builds |
| **agent** | the normal tool set | every call goes through `delegation.Gate` (DELEGATION.md plus the built-in Nevers) |

The mode belongs to the session, is saved in the session file, and you switch it
with the Chat/Agent toggle or by typing `/mode chat` / `/mode agent`. The REPL has
the same `/mode` command and a `--mode` flag.

In agent mode:
- **Ask**: a card shows the exact tool and arguments, with Approve/Deny.
  If nobody answers within 5 minutes, the action is **denied**.
- **Never**: a red notice explains what was blocked.

## Security model

- **Bind:** only `127.0.0.1`/`::1` and Tailscale addresses (`100.64.0.0/10`,
  `fd7a:115c:a1e0::/48`). `0.0.0.0`, `::` and LAN addresses are refused in code,
  even with `--bind`.
- **Auth:** a random 256-bit token in `<home>/gateway_token`. The cookie is an
  HMAC of the token (`HttpOnly; SameSite=Strict`) and never contains the token
  itself. Login is limited to 5 failures per minute per address.
- **Every request:** the `Host` header must be one of the gateway's own
  addresses. This guards against DNS rebinding.
- **Every POST:** the `Origin` must be the gateway's own origin. Logged-in POSTs
  also need the `X-CSRF-Token` header and a JSON body.
- **Same Nevers as the REPL:** agent mode uses `Project.gate()`, so tools cannot
  write DELEGATION.md, SOUL.md, AGENTS.md, the harness code or the model config.
  The gateway token is Never for every tool, reads included. The gateway has no
  file-editing endpoints of its own.
- **Page:** strict CSP (`script-src 'self'`, no inline script), `X-Frame-Options:
  DENY`, `no-store`, and model text rendered with `textContent` only.
- **Transport:** plain HTTP inside the tailnet, where WireGuard encrypts it. Do not
  expose the port with Tailscale Funnel or a router port-forward.
- If your home is a git repo, add `gateway_token` to its `.gitignore`.
  `harness serve` warns when it is missing.

## Run it at logon

**Windows:** in the VaultOne folder, open PowerShell and paste:

```powershell
Set-Content "$([Environment]::GetFolderPath('Startup'))\VaultOne.cmd" "@start `"VaultOne`" /min `"$PWD\run.cmd`" serve"
```

From the next logon it starts in a minimized window (no admin rights needed).
To stop that, delete `VaultOne.cmd` from the folder that `Win+R` →
`shell:startup` opens. Start Tailscale first (it does by default): without
it the gateway listens on this PC only.

**Linux:** a systemd user service that runs `./run.sh serve` in this folder,
`After=tailscaled.service`.

To check it, run `netstat -ano | findstr :8765`. You should see exactly two
LISTENING lines: `127.0.0.1:8765` and `100.x.y.z:8765`, and never `0.0.0.0:8765`.
