"""Cognito authentication helpers for the customer portal.

Uses the ``USER_PASSWORD_AUTH`` flow (no registration/sign-up in the portal).
Tokens are returned to the caller and are only ever held in Streamlit's
server-side ``session_state`` — never placed in the URL/query params, which
mitigates token leakage and session-fixation via shared links.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Optional

from botocore.exceptions import ClientError

from aws_creds import _aws_session


class AuthError(Exception):
    """Raised when authentication fails or a challenge cannot be satisfied."""


class NewPasswordRequired(Exception):
    """Raised when an admin-created user must set a permanent password first."""

    def __init__(self, session: str, message: str = "New password required"):
        super().__init__(message)
        self.session = session


@dataclass
class TokenBundle:
    id_token: str
    access_token: str
    refresh_token: Optional[str]
    expires_at: float  # epoch seconds when the access/id token expires

    @property
    def seconds_remaining(self) -> float:
        return self.expires_at - time.time()

    def is_expiring(self, skew_seconds: int = 60) -> bool:
        return self.seconds_remaining <= skew_seconds


def _client(region: str):
    return _aws_session().client("cognito-idp", region_name=region)


def _secret_hash(username: str, client_id: str, client_secret: Optional[str]) -> Optional[str]:
    if not client_secret:
        return None
    msg = (username + client_id).encode("utf-8")
    digest = hmac.new(client_secret.encode("utf-8"), msg, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _bundle_from_auth_result(result: dict[str, Any]) -> TokenBundle:
    expires_in = int(result.get("ExpiresIn", 3600))
    return TokenBundle(
        id_token=result["IdToken"],
        access_token=result["AccessToken"],
        refresh_token=result.get("RefreshToken"),
        expires_at=time.time() + expires_in,
    )


def login(
    username: str,
    password: str,
    *,
    region: str,
    client_id: str,
    client_secret: Optional[str] = None,
) -> TokenBundle:
    """Authenticate a user and return their tokens.

    Raises ``NewPasswordRequired`` for admin-created users, ``AuthError`` otherwise.
    """
    client = _client(region)
    auth_params = {"USERNAME": username, "PASSWORD": password}
    secret_hash = _secret_hash(username, client_id, client_secret)
    if secret_hash:
        auth_params["SECRET_HASH"] = secret_hash

    try:
        resp = client.initiate_auth(
            ClientId=client_id,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters=auth_params,
        )
    except client.exceptions.NotAuthorizedException:
        raise AuthError("Incorrect email or password.")
    except client.exceptions.UserNotFoundException:
        raise AuthError("No account found for that email.")
    except client.exceptions.UserNotConfirmedException:
        raise AuthError("This account is not confirmed yet.")
    except Exception as exc:  # noqa: BLE001 - surface any client error to the UI
        raise AuthError(str(exc))

    challenge = resp.get("ChallengeName")
    if challenge == "NEW_PASSWORD_REQUIRED":
        raise NewPasswordRequired(resp["Session"])
    if challenge:
        raise AuthError(f"Unsupported sign-in challenge: {challenge}")

    return _bundle_from_auth_result(resp["AuthenticationResult"])


def complete_new_password(
    username: str,
    new_password: str,
    session: str,
    *,
    region: str,
    client_id: str,
    client_secret: Optional[str] = None,
) -> TokenBundle:
    """Satisfy the NEW_PASSWORD_REQUIRED challenge and return tokens."""
    client = _client(region)
    challenge_responses = {"USERNAME": username, "NEW_PASSWORD": new_password}
    secret_hash = _secret_hash(username, client_id, client_secret)
    if secret_hash:
        challenge_responses["SECRET_HASH"] = secret_hash

    try:
        resp = client.respond_to_auth_challenge(
            ClientId=client_id,
            ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=session,
            ChallengeResponses=challenge_responses,
        )
    except Exception as exc:  # noqa: BLE001
        raise AuthError(str(exc))

    return _bundle_from_auth_result(resp["AuthenticationResult"])


def refresh(
    refresh_token: str,
    username: str,
    *,
    region: str,
    client_id: str,
    client_secret: Optional[str] = None,
) -> TokenBundle:
    """Rotate the access/id tokens using the refresh token."""
    client = _client(region)
    auth_params = {"REFRESH_TOKEN": refresh_token}
    secret_hash = _secret_hash(username, client_id, client_secret)
    if secret_hash:
        auth_params["SECRET_HASH"] = secret_hash

    resp = client.initiate_auth(
        ClientId=client_id,
        AuthFlow="REFRESH_TOKEN_AUTH",
        AuthParameters=auth_params,
    )
    result = resp["AuthenticationResult"]
    # REFRESH_TOKEN_AUTH does not return a new refresh token; keep the old one.
    result.setdefault("RefreshToken", refresh_token)
    return _bundle_from_auth_result(result)


def global_sign_out(access_token: str, *, region: str) -> None:
    """Revoke all tokens for the user (invalidates refresh tokens everywhere).

    Used on logout to mitigate token replay / session fixation.
    """
    try:
        _client(region).global_sign_out(AccessToken=access_token)
    except Exception:  # noqa: BLE001 - best effort; local state is cleared regardless
        pass


def decode_claims(token: str) -> dict[str, Any]:
    """Decode (WITHOUT verifying) a JWT for display purposes only.

    The authoritative verification happens agent-side. This is purely to show the
    signed-in user their own identity in the UI.
    """
    try:
        payload_b64 = token.split(".")[1]
        padding = "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(payload_b64 + padding))
    except Exception:  # noqa: BLE001
        return {}
