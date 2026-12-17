"""Google OAuth for a single YouTube channel on the local machine."""

import webbrowser
from pathlib import Path
from tempfile import TemporaryDirectory

from google.auth.credentials import TokenState
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error

SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)
CONFIG_DIR = Path.home() / ".config" / "castlestudio"
CLIENT_FILE = CONFIG_DIR / "client_secret.json"
TOKEN_FILE = CONFIG_DIR / "token.json"


class AuthError(Exception):
    """An authentication problem that can be reported without exposing secrets."""


def _check_grant(credentials: Credentials) -> None:
    if not credentials.refresh_token:
        raise AuthError("No refresh token. Run 'castlestudio auth login' again.")
    granted = credentials.granted_scopes
    if granted is None:
        granted = credentials.scopes or ()
    if not isinstance(granted, (list, tuple, set, frozenset)) or not all(
        scope in granted for scope in SCOPES
    ):
        raise AuthError(
            "Run 'castlestudio auth login' and grant both read permissions."
        )


def _save(credentials: Credentials) -> None:
    _check_grant(credentials)
    try:
        TOKEN_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Replace the old token only after the new file has been written.
        with TemporaryDirectory(dir=TOKEN_FILE.parent) as directory:
            temporary = Path(directory) / "token.json"
            temporary.touch(mode=0o600)
            temporary.write_text(credentials.to_json(), encoding="utf-8")
            temporary.replace(TOKEN_FILE)
    except OSError as exc:
        raise AuthError(f"Cannot save credentials to {TOKEN_FILE}.") from exc


def login(client_file: Path, *, open_browser: bool = True) -> None:
    """Ask the user for consent using a loopback redirect and PKCE."""
    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(client_file), SCOPES, autogenerate_code_verifier=True
        )
    except OSError as exc:
        raise AuthError(
            f"Cannot read {client_file}. Supply the Google JSON with --client-secrets."
        ) from exc
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise AuthError(
            "Invalid OAuth client file. Download a Desktop app JSON."
        ) from exc
    if (
        flow.client_type != "installed"
        or not flow.client_config.get("client_id")
        or not flow.client_config.get("client_secret")
    ):
        raise AuthError("Use the complete Desktop app JSON from Google Cloud.")

    try:
        credentials = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=open_browser,
            authorization_prompt_message=None
            if open_browser
            else "Open this URL: {url}",
            success_message="Return to the terminal to check the login result.",
            timeout_seconds=300,
            access_type="offline",
            prompt="consent",
        )
    except webbrowser.Error as exc:
        raise AuthError(
            "Cannot open a browser. Try 'auth login --no-browser'."
        ) from exc
    except WSGITimeoutError as exc:
        raise AuthError(
            "Login timed out. Run 'castlestudio auth login' again."
        ) from exc
    except (
        OAuth2Error,
        GoogleAuthError,
        OSError,
        ValueError,
        KeyError,
        Warning,
    ) as exc:
        # oauthlib raises Warning when the returned scopes differ from the request.
        raise AuthError("Google login failed. Check consent and try again.") from exc
    _save(credentials)


def saved_credentials() -> Credentials:
    """Read the local grant without refreshing it or contacting Google."""
    try:
        credentials = Credentials.from_authorized_user_file(str(TOKEN_FILE))
    except FileNotFoundError as exc:
        raise AuthError("Not signed in. Run 'castlestudio auth login'.") from exc
    except OSError as exc:
        raise AuthError(f"Cannot read credentials from {TOKEN_FILE}.") from exc
    except (ValueError, TypeError, AttributeError) as exc:
        raise AuthError(
            "Invalid credentials. Run 'castlestudio auth login' again."
        ) from exc

    _check_grant(credentials)
    return credentials


def get_credentials() -> Credentials:
    """Refresh the saved grant without opening a browser if needed."""
    credentials = saved_credentials()
    if credentials.token_state != TokenState.FRESH:
        try:
            credentials.refresh(Request())
        except RefreshError as exc:
            raise AuthError(
                "Refresh failed. Run 'castlestudio auth login' again."
            ) from exc
        except (GoogleAuthError, OSError) as exc:
            raise AuthError(
                "Cannot reach Google. Check your connection and retry."
            ) from exc
        _save(credentials)
    return credentials
