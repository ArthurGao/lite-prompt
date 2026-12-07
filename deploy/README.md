# Deploying lite-prompt (served mode)

lite-prompt behind Caddy on one Docker host, for a few people sharing one password, showing only the
repos `lite-prompt.toml` lists (design §17). The app's port is never published: Caddy terminates TLS,
checks the password on every path and adds the proxy secret the app requires on every request.

| File | What |
| --- | --- |
| `Dockerfile` | page built with Node 22 → Python 3.12 slim + git; non-root (uid 10001); health check on loopback |
| `compose.yaml` | `lite-prompt` (no `ports:`, read-only root, `/data` volume, config mounted read-only) + `caddy` (80/443) |
| `Caddyfile` | `basic_auth` on `/*`, `header_up X-Lite-Prompt-Proxy` |
| `.env.example` | `DOMAIN`, `BASIC_AUTH_USER`, `BASIC_AUTH_HASH`, `LITE_PROMPT_PROXY_SECRET`, `LITE_PROMPT_GITHUB_TOKEN` |
| `lite-prompt.toml.example` | `mode = "served"`, `public_origin`, `refresh_minutes`, `[[repos]]` |
| `compose.rehearsal.yaml` | a rehearsal on the dev machine: Caddy on `127.0.0.1:8783` / `8784` only |

The app refuses to start without `public_origin` in the config and a `LITE_PROMPT_PROXY_SECRET` of at
least 32 characters; it shows GitHub sources only. Secrets live in `.env` on the host (mode 600), never
in the image, the config, the repository or a log.

## On an Oracle Cloud VM

Facts about the owner's account, its Always Free limits and how its VMs are hardened are in the KB
(`global/accounts/oracle-vm/README.md`); read it first. In short: an Ubuntu aarch64 `VM.Standard.A1.Flex`
within the Always Free quota, SSH only from the owner's IP, Docker installed. The image builds natively
on arm64; nothing here is published to a registry.

1. **Network.** In the VM's security list (and the host firewall, before its REJECT rule) open TCP 80
   and 443 and UDP 443 from anywhere; keep 22 limited to the owner's IP. Nothing else.
2. **Code.** `git clone https://github.com/ArthurGao/lite-prompt.git ~/lite-prompt && cd ~/lite-prompt/deploy`
3. **Name.** Point a DNS name at the VM, or use `<ip-with-dashes>.sslip.io` (a real certificate
   without a domain).
4. **Config.** `cp lite-prompt.toml.example lite-prompt.toml`; set `public_origin = "https://<DOMAIN>"`
   and the `[[repos]]` to show.
5. **Secrets.** `cp .env.example .env && chmod 600 .env`, then fill in:
   - `DOMAIN`: the name from step 3.
   - `BASIC_AUTH_USER` and `BASIC_AUTH_HASH` from
     `docker run --rm caddy:2.10.2-alpine caddy hash-password --plaintext '<password>'` (keep the hash in
     single quotes). Share the password out of band.
   - `LITE_PROMPT_PROXY_SECRET`: `openssl rand -hex 32`.
   - `LITE_PROMPT_GITHUB_TOKEN`: empty for public repos; for private ones a fine-grained token with
     Contents: read and Metadata: read on exactly the listed repos.
6. **Build and start.** `docker compose build && docker compose up -d --wait`. The first start clones
   every listed repo (partial clones, into the `data` volume) before the app reports healthy.
7. **Verify.**
   - `curl -s -o /dev/null -w '%{http_code}\n' https://<DOMAIN>/` → `401`
   - `curl -s -u '<user>:<password>' https://<DOMAIN>/api/repos | jq '.[].source'` → the listed repos
   - `docker compose ps` → `lite-prompt` shows `8780/tcp` with no host port; both services healthy
   - `docker compose logs lite-prompt` → `cloned …` per repo, no secret
8. **Update.** `cd ~/lite-prompt && git pull && cd deploy && docker compose up -d --build --wait`
9. **Roll back.** `git -C ~/lite-prompt checkout <previous commit> && docker compose up -d --build --wait`
   (the cache clones in the `data` volume are kept and simply fetched again).
10. **Switch off.** `docker compose down` (keeps the volumes); `docker compose down -v` also removes the
    cache clones and Caddy's certificates. Close 80/443 in the security list if nothing else uses them.

Rotating: change the password hash or the proxy secret in `.env`, then `docker compose up -d` (both
services read them at start). A token that may have leaked: revoke it on GitHub first, then replace it.

## Model review through llm-gateway (P7b, design §18.3)

Optional: uncertain prompts in code are reviewed by a model. With an API backend, set `[review]` in
`lite-prompt.toml` (see the example) and the key's variable in `.env`; nothing else. With the host's
**llm-gateway** (the demo VM; the owner's subscription — only the owner's pushes cause reviews, and the
gateway's own daily limits still apply):

1. `[review]` in `lite-prompt.toml` with backend `gateway` and `api_key_env = "LITE_PROMPT_GATEWAY_TOKEN"`
   (the gateway's default address, `127.0.0.1:8787`, is right).
2. In `.env`: `COMPOSE_FILE=compose.yaml:compose.gateway.yaml` and `LITE_PROMPT_GATEWAY_TOKEN=` the
   gateway's token (`LLMGW_TOKEN` in `~/.config/llmgw/env`). The overlay puts both services on the host's
   network: the app listens on `127.0.0.1:8780` and reaches the gateway on loopback; Caddy keeps 80 / 443.
   `docker compose down && docker compose up -d --wait` switches the network mode.
3. `systemctl --user enable --now llmgw`; check: `curl -s http://127.0.0.1:8787/healthz`.

Switching off: `systemctl --user disable --now llmgw`; then either remove `[review]` (or leave it: failed
calls keep candidates "uncertain"), and `claude auth logout` before anyone else uses the host
(`KB/global/accounts/oracle-vm/`). Dropping the overlay from `COMPOSE_FILE` returns to the bridge network.

## Rehearsal on the dev machine

From the repository root, with an env file and config outside the repository (`DOMAIN=localhost` gives
Caddy's internal CA; `public_origin = "https://localhost:8784"`; `LITE_PROMPT_CONFIG` set to the config's
path):

```
docker compose -p lite-prompt-rehearsal -f deploy/compose.yaml -f deploy/compose.rehearsal.yaml \
  --env-file <env> up -d --build --wait
curl -sk -o /dev/null -w '%{http_code}\n' https://localhost:8784/                    # 401
curl -sk -u 'viewer:<password>' https://localhost:8784/api/repos | jq '.[].source'   # the repos
docker compose -p lite-prompt-rehearsal -f deploy/compose.yaml -f deploy/compose.rehearsal.yaml \
  --env-file <env> down -v && docker image rm lite-prompt:local
```

## Not here (design §17.5)

Per-user accounts, an audit of who viewed what, a published image, platforms other than a Docker host.
