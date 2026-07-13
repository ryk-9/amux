# agentix/memory/auth.py

import json
import os

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

TOKEN_PATH = os.getenv("GOOGLE_TOKEN_PATH", "token.json")


def get_google_token() -> str:
    """
    Load token.json, refresh if expired, return valid access token.
    Raises RuntimeError with a clear fix instruction if token.json missing.
    Never returns an expired token.
    """
    if not os.path.exists(TOKEN_PATH):
        raise RuntimeError(
            f"Google token not found at {TOKEN_PATH}. "
            "Run python get_token.py to authenticate."
        )
    creds = Credentials.from_authorized_user_file(TOKEN_PATH)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
    if not creds.valid:
        raise RuntimeError(
            "Google token is invalid and could not be refreshed. "
            "Re-run python get_token.py."
        )
    return creds.token
