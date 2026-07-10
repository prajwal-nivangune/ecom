"""Customer portal — Cognito login + order-support chat with identity propagation.

Run:  streamlit run app.py

Security posture:
- Tokens live only in server-side st.session_state (never in the URL/query params).
- Access/id tokens are auto-refreshed (rotated) before they expire.
- Logout performs a Cognito global sign-out to revoke tokens.
- The agent independently verifies the token, so the portal cannot forge identity.
"""

from __future__ import annotations

import os
import time
import uuid

import streamlit as st

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # noqa: BLE001 - dotenv is optional
    pass

import cognito_auth as auth
from agent_client import stream_agent_reply
from aws_creds import check_aws_credentials, format_invoke_error


def _cfg(key: str, default: str = "") -> str:
    """Read config from st.secrets first, then environment."""
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:  # noqa: BLE001 - secrets.toml may be absent
        pass
    return os.getenv(key, default)


REGION = _cfg("AWS_REGION", "us-west-2")
CLIENT_ID = _cfg("COGNITO_APP_CLIENT_ID")
CLIENT_SECRET = _cfg("COGNITO_CLIENT_SECRET") or None
USER_POOL_ID = _cfg("COGNITO_USER_POOL_ID")
RUNTIME_ARN = _cfg("AGENT_RUNTIME_ARN")
QUALIFIER = _cfg("AGENT_QUALIFIER", "DEFAULT")


st.set_page_config(page_title="Order Support", page_icon="🛍️", layout="centered")


def _init_state() -> None:
    st.session_state.setdefault("tokens", None)   # dict form of TokenBundle
    st.session_state.setdefault("username", None)
    st.session_state.setdefault("claims", {})
    st.session_state.setdefault("session_id", None)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("pending_new_password", None)  # (username, session)


def _store_tokens(bundle: "auth.TokenBundle", username: str) -> None:
    st.session_state.tokens = {
        "id_token": bundle.id_token,
        "access_token": bundle.access_token,
        "refresh_token": bundle.refresh_token,
        "expires_at": bundle.expires_at,
    }
    st.session_state.username = username
    st.session_state.claims = auth.decode_claims(bundle.id_token)
    # Fresh, unpredictable session id per login (mitigates session fixation).
    st.session_state.session_id = f"portal-{uuid.uuid4().hex}"
    st.session_state.messages = []


def _current_bundle() -> "auth.TokenBundle":
    t = st.session_state.tokens
    return auth.TokenBundle(
        id_token=t["id_token"],
        access_token=t["access_token"],
        refresh_token=t.get("refresh_token"),
        expires_at=t["expires_at"],
    )


def _ensure_fresh_tokens() -> bool:
    """Rotate tokens if they are close to expiry. Returns False if session is dead."""
    bundle = _current_bundle()
    if not bundle.is_expiring():
        return True
    if not bundle.refresh_token:
        return False
    try:
        new_bundle = auth.refresh(
            bundle.refresh_token,
            st.session_state.username,
            region=REGION,
            client_id=CLIENT_ID,
            client_secret=CLIENT_SECRET,
        )
    except Exception:  # noqa: BLE001 - refresh token expired/revoked
        return False
    _store_tokens_keep_history(new_bundle)
    return True


def _store_tokens_keep_history(bundle: "auth.TokenBundle") -> None:
    st.session_state.tokens = {
        "id_token": bundle.id_token,
        "access_token": bundle.access_token,
        "refresh_token": bundle.refresh_token,
        "expires_at": bundle.expires_at,
    }
    st.session_state.claims = auth.decode_claims(bundle.id_token)


def _logout() -> None:
    tokens = st.session_state.tokens
    if tokens and tokens.get("access_token"):
        auth.global_sign_out(tokens["access_token"], region=REGION)
    for key in ("tokens", "username", "claims", "session_id", "messages", "pending_new_password"):
        st.session_state.pop(key, None)
    _init_state()


def _config_ok() -> bool:
    missing = [
        name
        for name, val in (
            ("COGNITO_APP_CLIENT_ID", CLIENT_ID),
            ("AGENT_RUNTIME_ARN", RUNTIME_ARN),
        )
        if not val
    ]
    if missing:
        st.error(
            "Missing configuration: "
            + ", ".join(missing)
            + ". Copy `.env.example` to `.env` and fill in the values."
        )
        return False
    return True


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
def render_login() -> None:
    st.title("🛍️ Order Support")
    st.caption("Sign in to chat with your personal order-support assistant.")

    pending = st.session_state.pending_new_password
    if pending:
        _render_new_password(pending)
        return

    with st.form("login"):
        email = st.text_input("Email", autocomplete="username")
        password = st.text_input("Password", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("Sign in", use_container_width=True)

    if submitted:
        if not email or not password:
            st.warning("Enter your email and password.")
            return
        try:
            bundle = auth.login(
                email,
                password,
                region=REGION,
                client_id=CLIENT_ID,
                client_secret=CLIENT_SECRET,
            )
        except auth.NewPasswordRequired as npr:
            st.session_state.pending_new_password = (email, npr.session)
            st.rerun()
        except auth.AuthError as exc:
            st.error(str(exc))
            return
        _store_tokens(bundle, email)
        st.rerun()


def _render_new_password(pending: tuple[str, str]) -> None:
    username, session = pending
    st.info("Your account needs a new password before first use.")
    with st.form("new_password"):
        new_pw = st.text_input("New password", type="password")
        confirm = st.text_input("Confirm new password", type="password")
        submitted = st.form_submit_button("Set password & sign in", use_container_width=True)
    if submitted:
        if new_pw != confirm:
            st.error("Passwords do not match.")
            return
        try:
            bundle = auth.complete_new_password(
                username,
                new_pw,
                session,
                region=REGION,
                client_id=CLIENT_ID,
                client_secret=CLIENT_SECRET,
            )
        except auth.AuthError as exc:
            st.error(str(exc))
            return
        st.session_state.pending_new_password = None
        _store_tokens(bundle, username)
        st.rerun()


def render_chat() -> None:
    claims = st.session_state.claims
    display_name = claims.get("name") or claims.get("email") or st.session_state.username

    with st.sidebar:
        st.subheader("Signed in")
        st.write(f"**{display_name}**")
        if claims.get("email"):
            st.caption(claims["email"])
        st.caption(f"sub: `{claims.get('sub', 'n/a')}`")
        st.divider()
        st.caption("Your identity is verified by the agent on every message, so it only ever "
                   "accesses your own account.")
        bundle = st.session_state.tokens
        if bundle and bundle.get("expires_at"):
            remaining = int(bundle["expires_at"] - time.time())
            if remaining > 0:
                st.caption(f"Cognito session: ~{remaining // 60}m remaining (auto-refreshes)")
            else:
                st.caption("Cognito session: expired — sign in again")
        aws_ok, aws_hint = check_aws_credentials(REGION)
        if aws_ok:
            st.caption("AWS credentials: OK (IAM inbound invoke)")
        else:
            st.warning(aws_hint)
        if st.button("Sign out", use_container_width=True):
            _logout()
            st.rerun()

    st.title("🛍️ Order Support")

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    prompt = st.chat_input("Ask about your orders, shipping, or refunds…")
    if not prompt:
        return

    if not _ensure_fresh_tokens():
        st.warning("Your Cognito session expired. Please sign in again.")
        _logout()
        st.rerun()

    aws_ok, aws_hint = check_aws_credentials(REGION)
    if not aws_ok:
        st.error(aws_hint)
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    bundle = _current_bundle()
    with st.chat_message("assistant"):
        try:
            reply = st.write_stream(
                stream_agent_reply(
                    prompt,
                    id_token=bundle.id_token,
                    access_token=bundle.access_token,
                    session_id=st.session_state.session_id,
                    user_sub=claims.get("sub"),
                    runtime_arn=RUNTIME_ARN,
                    region=REGION,
                    qualifier=QUALIFIER,
                )
            )
        except Exception as exc:  # noqa: BLE001 - surface invoke errors in the UI
            reply = format_invoke_error(exc)
            st.error(reply)

    st.session_state.messages.append({"role": "assistant", "content": reply})


def main() -> None:
    _init_state()
    if not _config_ok():
        return
    if st.session_state.tokens:
        render_chat()
    else:
        render_login()


main()
