"""Build and run the real Compose services using an isolated, synthetic login."""

import json
import os
import re
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


def worker():
    from fake_youtube import YouTube
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    from castlestudio import auth, cli

    if auth.TOKEN_FILE.exists() or not (auth.CONFIG_DIR / "fixture").exists():
        raise RuntimeError("The test worker requires an empty fixture directory.")
    credentials = Credentials(
        token="sample",
        refresh_token="fixture",
        client_id="sample",
        client_secret="sample",
        token_uri="https://example.invalid",
        scopes=auth.SCOPES,
    )
    auth._save(credentials)
    auth.get_credentials = lambda: credentials
    AuthorizedSession.send = YouTube().send
    cli.main()


def check_login_paths(root):
    """Render the unmodified Compose file with only the relevant profile set."""
    env = os.environ.copy()
    for key in ("HOME", "USERPROFILE", "CASTLESTUDIO_CONFIG_DIR"):
        env.pop(key, None)
    empty = root / "empty.env"
    empty.touch()
    home = root / "WSL Home"
    profile = root / "Windows Profile"
    custom = root / "custom login"
    for settings, expected in [
        ({"HOME": home}, home / ".config/castlestudio"),
        ({"USERPROFILE": profile}, profile / ".config/castlestudio"),
        ({"HOME": home, "USERPROFILE": profile}, home / ".config/castlestudio"),
        ({"HOME": home, "CASTLESTUDIO_CONFIG_DIR": custom}, custom),
    ]:
        output = subprocess.check_output(
            [
                "docker",
                "compose",
                "--env-file",
                str(empty),
                "-f",
                "compose.yaml",
                "config",
                "--format",
                "json",
            ],
            env={**env, **{k: str(v) for k, v in settings.items()}},
        )
        services = json.loads(output)["services"]
        for name in ("sync", "dashboard"):
            mounts = services[name]["volumes"]
            assert [v["source"] for v in mounts if v["type"] == "bind"] == [
                str(expected)
            ]
    print("Compose login paths passed for HOME, USERPROFILE and explicit overrides.")


def smoke(root):
    check_login_paths(root)
    (root / "fixture").touch()
    # Only the worker gets the fake transport. It has no network interface.
    override = root / "test.json"
    override.write_text(
        json.dumps(
            {
                "services": {
                    "sync": {
                        "entrypoint": ["python", "/fixtures/compose_smoke.py"],
                        "network_mode": "none",
                        "volumes": ["./tests:/fixtures:ro"],
                    }
                }
            }
        )
    )
    port = 18765

    def compose(*args, capture=False, check=True):
        return subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                f"castlestudio-test-{os.getpid()}",
                "-f",
                "compose.yaml",
                "-f",
                str(override),
                *args,
            ],
            env={
                **os.environ,
                "CASTLESTUDIO_CONFIG_DIR": str(root),
                "CASTLESTUDIO_PORT": str(port),
                "CASTLESTUDIO_UID": str(os.getuid()),
                "CASTLESTUDIO_GID": str(os.getgid()),
            },
            check=check,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        ).stdout

    compose("config", "--quiet")
    try:
        compose("up", "--build", "--wait", "--wait-timeout", "120")
        assert (root / "token.json").is_file()
        assert not (root / "history").exists()
        # Remove both containers. A fresh dashboard must find the same data
        # without the worker being able to recreate it.
        compose("down", "--timeout", "5")
        compose("up", "--no-deps", "--wait", "--wait-timeout", "60", "dashboard")
        binding = compose("port", "dashboard", str(port), capture=True)
        assert binding.strip() == f"127.0.0.1:{port}"
        logs = compose("logs", "dashboard", capture=True)
        url = re.search(r"Dashboard at (http://[^\s]+)", logs).group(1)
        path = urlsplit(url).path
        assert url.startswith(f"http://127.0.0.1:{port}/") and len(path) > 20

        def get(target, **headers):
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", target, headers=headers)
                reply = conn.getresponse()
                return reply.status, reply.read()
            finally:
                conn.close()

        assert get("/healthz") == (200, b"{}")
        assert get("/")[0] == 404
        assert get(path, Host="example.org")[0] == 403
        assert b"Channel overview" in get(path)[1]
        assert get(path + "lifetime.json")[0] == 403
        status, body = get(path + "lifetime.json", **{"X-CastleStudio": "dashboard"})
        assert status == 200 and json.loads(body)["total"]["views"] == 200
        compose(
            "exec",
            "-T",
            "dashboard",
            "python",
            "-c",
            "import os; from castlestudio import auth, history; "
            "assert os.getuid() and not os.access(auth.CONFIG_DIR, os.W_OK); "
            "assert not os.access(history.directory(), os.W_OK)",
        )
        print(
            "Compose sync, volume persistence after down, offline dashboard and loopback checks passed."
        )
    except Exception:
        compose("logs", "--tail", "30", "sync", check=False)
        raise
    finally:
        compose("down", "--volumes", "--timeout", "5", check=False)


if __name__ == "__main__":
    if sys.argv[1:] == ["sync", "--daily"]:
        worker()
    elif len(sys.argv) == 1:
        with TemporaryDirectory() as directory:
            smoke(Path(directory))
    else:
        sys.exit("Unexpected Compose command")
