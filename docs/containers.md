# Run CastleStudio with Docker Compose

Use Docker Engine 25 or later with Compose v2.20.2 or later, or a recent
Docker Desktop with Linux containers. Run the commands from the repository
root in the same environment you use for CastleStudio.

## Start with your existing channel

[Sign in on the host](youtube-api.md) once. Google sends the OAuth redirect
to the local browser. If you already have a working login, keep it.
Compose initializes its own database automatically. To keep previously
downloaded files, [copy existing history](#reuse-native-history) first.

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

## Storage

Compose creates one named volume, `history`, per Compose project
(usually `castlestudio_history`). It holds the SQLite databases and active
channel marker under `/var/lib/castlestudio/history`. The sync worker can
write to the volume. The dashboard mounts it read-only. Only the login
directory uses a host bind mount. Keep the same Compose project name to
reuse the volume.

A normal `docker compose down` followed by `docker compose up -d --build`
preserves the volume. **Adding `-v` to `down` deletes the volume**, including
archived reports that may have expired on YouTube. Keep private backups.

Native commands such as `uv run castlestudio sync` manage separate history.
To deliberately clear **all channels** in the Docker volume, stop the
stack with `docker compose down` and use
`docker compose run --rm --no-deps sync sync --clear`. This preserves
the host login and native databases.

## Reuse native history

Optional, before the first Compose sync. Stop any running syncs and
dashboards, including native processes. Check that the host configuration
directory contains your `history/*.sqlite3` files. Run these commands
from the repository root to copy the closed databases for all channels.
Existing databases in the Docker volume are skipped.

```sh
docker compose down
docker compose build sync
docker compose run --rm --no-deps --entrypoint sh sync -ec 'umask 077; cp -n ~/.config/castlestudio/history/*.sqlite3 /var/lib/castlestudio/history/'
docker compose up -d
```

The worker verifies the current login and activates that channel on startup.
The originals remain on the host. The two copies update independently.

## Operations

```sh
docker compose ps
docker compose logs --tail 20 sync
docker compose restart sync
docker compose exec dashboard castlestudio analytics --offline --days 28
docker compose down
```

Restarting the sync service runs an immediate update. To change channels,
stop the stack, sign in again on the host, run
`docker compose run --rm --no-deps sync sync` and start the stack again.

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
mapping. On Linux, match the non-root owner of the host login directory
before the first build (defaults are UID and GID 1000). Keep these values
for subsequent builds. The first build sets ownership for a new volume.

```sh
export CASTLESTUDIO_UID="$(id -u)"
export CASTLESTUDIO_GID="$(id -g)"
docker compose up -d --build
```

### WSL

WSL uses `$HOME/.config/castlestudio` by default, even when the checkout
is on a Windows drive. You can start Compose without setting `USERPROFILE`.
If you signed in from Windows, point Compose at that login directory in
your WSL shell. Replace `YOUR_NAME` with your Windows profile folder.

```sh
export CASTLESTUDIO_CONFIG_DIR="/mnt/c/Users/YOUR_NAME/.config/castlestudio"
test -f "$CASTLESTUDIO_CONFIG_DIR/token.json" && docker compose up -d --build
```

Keep the same setting for subsequent Compose commands. Run
`docker compose config --quiet` to validate interpolation without starting
containers. If the dashboard reports a missing database, check the Compose
project name and `docker compose logs sync`.

## Try the image without a login

```sh
docker compose build sync
docker run --rm -p 127.0.0.1:8765:8765 castlestudio:local dashboard --demo --container-port 8765
```

Use the printed link. This demo uses fictional data and no host mounts.
