"""Tokens for the LiveKit "call" mode (see voice_agent.py and docs/LIVEKIT.md).

To join a call, the browser needs a short-lived token signed with the LiveKit
API secret. The secret stays on the server: the page asks R.U.B.A.I for a
token (POST /api/livekit/token), which is only valid for one new room, for a
limited time.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from .config import settings
from .voice_agent_names import VOICE_ATTRIBUTE

# A call token is only good for joining for this long (the call itself can
# last longer).
TOKEN_TTL = timedelta(minutes=10)


class CallUnavailable(Exception):
    """The call mode is not set up: the message says what is missing."""


def enabled() -> bool:
    return bool(
        settings.livekit_public_url
        and settings.livekit_api_key
        and settings.livekit_api_secret
    )


def new_call(voice: str | None = None) -> dict[str, str]:
    """A new room and a token to join it: {"url", "token", "room"}."""
    if not enabled():
        raise CallUnavailable(
            "Call mode is off: set LIVEKIT_URL, LIVEKIT_API_KEY and "
            "LIVEKIT_API_SECRET (see docs/LIVEKIT.md)."
        )
    try:
        from livekit import api
    except ImportError as e:
        raise CallUnavailable(
            "Call mode needs the LiveKit packages: "
            "pip install -r requirements-livekit.txt"
        ) from e
    room = f"rubai-{secrets.token_hex(4)}"
    token = (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(f"user-{secrets.token_hex(4)}")
        .with_name("User")
        .with_ttl(TOKEN_TTL)
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                room_create=True,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_attributes({VOICE_ATTRIBUTE: voice or ""})
        .to_jwt()
    )
    return {"url": settings.livekit_public_url, "token": token, "room": room}
