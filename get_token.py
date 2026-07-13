#!/usr/bin/env python
"""
get_token.py — Google OAuth2 authentication flow.

Run this once to authenticate agentix with Google. It will:
1. Prompt you to authenticate in your browser
2. Save credentials to token.json
3. Token will auto-refresh when expired

Requires CLIENT_ID and CLIENT_SECRET in .env
"""

import os
import sys

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

load_dotenv()

# Required scopes for Drive, Gmail, Calendar
SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
]

TOKEN_PATH = os.getenv("GOOGLE_TOKEN_PATH", "token.json")


def main():
    client_id = os.getenv("CLIENT_ID")
    client_secret = os.getenv("CLIENT_SECRET")

    if not client_id or not client_secret:
        print("ERROR: CLIENT_ID and CLIENT_SECRET must be set in .env")
        print("\nSteps:")
        print("  1. Go to Google Cloud Console → OAuth 2.0 Credentials")
        print("  2. Create a Desktop app (OAuth 2.0 Client ID)")
        print("  3. Add to .env:")
        print("       CLIENT_ID='<your-client-id>.apps.googleusercontent.com'")
        print("       CLIENT_SECRET='<your-secret>'")
        print("  4. Re-run: python get_token.py")
        sys.exit(1)

    # Create InstalledAppFlow from environment variables
    client_config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost:8080"],
        }
    }

    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)

    # Run local server for OAuth callback
    try:
        creds = flow.run_local_server(port=8080, open_browser=True)
    except OSError:
        # Port 8080 in use; try without explicit port
        print("Port 8080 in use, attempting any available port...")
        creds = flow.run_local_server(port=0, open_browser=True)

    # Save credentials
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())

    print(f"\n✓ Token saved to {TOKEN_PATH}")
    print(f"  Expires: {creds.expiry}")
    print(f"\nYou can now run:")
    print(f"  python -m agentix <task>")


if __name__ == "__main__":
    main()
