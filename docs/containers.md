# Run CastleStudio with Docker Compose

Use Docker Engine 25 or later with Compose v2.20.2 or later, or a recent
Docker Desktop with Linux containers. Run the commands from the repository
root in the same environment you use for CastleStudio.

## Start with your existing channel

[Sign in on the host](youtube-api.md) once. Google sends the OAuth redirect
to the local browser. If you already have a working login, keep it.

```sh
uv run castlestudio channel
docker compose up -d --build
docker compose logs --tail 5 dashboard
```

Open the latest **Dashboard at** link from the logs. It includes a private
random path. Keep the link and the logs private. The URL changes when the
dashboard restarts. The root path intentionally returns 404.

On first launch the dashboard waits for a successful initial Analytics
import. To follow the import, use `docker compose logs -f sync`. If daily
jobs are missing, run `uv run castlestudio setup-ctr` and
`uv run castlestudio setup-insights` on the host. YouTube can take up to
48 hours to generate the first files. Other analytics remain usable.

## How it runs

- **sync** updates [SQLite history](history.md) at startup and 24 hours
  after each successful run. It retries reported failures after one hour.
  It can refresh the saved token and replace daily reports.
- **dashboard** serves local history with a read-only mount. Refresh the
  page after a sync. For live retention, use the native
  `uv run castlestudio dashboard --live` on the host.
- Both services run without root privileges, with a read-only container
  filesystem and a temporary directory. They share the dedicated
  `~/.config/castlestudio` directory on the host. The dashboard reads
  `token.json` to check that the saved login matches the database. It
  does not refresh the login. Protect the entire directory, including
  backups. No credentials or history enter the image build.

The dashboard listens on the container interface so Docker can forward
requests. Compose publishes it on **127.0.0.1** only. The server requires
the matching Host header. Keep the loopback binding and use a trusted
local Docker network. Do not expose this personal dashboard on your LAN.

## Operations

```sh
docker compose ps
docker compose logs --tail 20 sync
docker compose restart sync
docker compose exec dashboard castlestudio analytics --offline --days 28
docker compose down
```

Restarting the sync service runs an immediate update. Stopping or rebuilding
the stack preserves your login and history. After changing channels, stop
the stack, sign in again on the host, run `uv run castlestudio sync` and
start the stack again. Stop Compose before clearing local history.

## Host configuration

By default Compose uses the home directory of the current shell, falling
back to `USERPROFILE` on Windows. The directory must already exist. In
PowerShell you can select the exact directory and change the port before
running `docker compose up -d --build`.

```powershell
$env:CASTLESTUDIO_CONFIG_DIR = "$env:USERPROFILE\.config\castlestudio"
$env:CASTLESTUDIO_PORT = "8877"
```

The default port is 8765. The same port is used on both sides of the
mapping. If Linux reports permission errors, match the non-root owner of
the directory (defaults are UID and GID 1000).

```sh
export CASTLESTUDIO_UID="$(id -u)"
export CASTLESTUDIO_GID="$(id -g)"
docker compose up -d --build
```

Windows and WSL have separate home directories. Use the same login and
history directory for both services. Keep SQLite on a local disk. If the
browser reports a missing database, check the selected directory and
`docker compose logs sync`.

## Try the image without a login

```sh
docker compose build sync
docker run --rm -p 127.0.0.1:8765:8765 castlestudio:local dashboard --demo --container-port 8765
```

Use the printed link. This demo uses fictional data and no host mounts.
