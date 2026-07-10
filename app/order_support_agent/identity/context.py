"""User-identity propagation for the Order Support Agent.

The AgentCore Runtime is invoked with SigV4 (IAM) inbound auth, so the caller's
end-user identity is carried *inside* the invocation payload as a Cognito JWT.
This module cryptographically verifies that token against the Cognito user pool
JWKS (defense-in-depth — the agent never trusts a client-asserted identity),
resolves the authenticated Cognito user to an internal ``customer_id``, and makes
that identity available to tools via a context variable plus an audit log trail.

Actor-chain provenance (Uber-style, app-level) records who initiated work and
which agent executed it so every hop can answer "who did what, when, and why."
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("order_support_agent.audit")

# ---------------------------------------------------------------------------
# Configuration (all provided via environment / agentcore.json envVars)
# ---------------------------------------------------------------------------
COGNITO_REGION = os.getenv("COGNITO_REGION") or os.getenv("AWS_REGION", "us-west-2")
COGNITO_USER_POOL_ID = os.getenv("COGNITO_USER_POOL_ID")
# Optional: restrict accepted tokens to a specific app client.
COGNITO_APP_CLIENT_ID = os.getenv("COGNITO_APP_CLIENT_ID")
# When true, reject any invocation that does not carry a verifiable token.
REQUIRE_VERIFIED_IDENTITY = os.getenv("REQUIRE_VERIFIED_IDENTITY", "false").lower() == "true"
# Custom Cognito attribute that may hold the internal customer id directly.
CUSTOMER_ID_CLAIM = os.getenv("CUSTOMER_ID_CLAIM", "custom:customer_id")
AGENT_ID = os.getenv("AGENT_ID", "order_support_agent")

Initiator = Literal["user", "agent", "both", "external"]
RequestedBy = Literal["user_prompt", "agent_plan", "external_system"]
Decision = Literal["allow", "deny"]

# Keys that must never appear in audit records (token leakage mitigation).
_SENSITIVE_KEYS = frozenset(
    {
        "id_token",
        "access_token",
        "refresh_token",
        "bearer_token",
        "authorization",
        "token",
        "password",
        "client_secret",
        "secret",
    }
)


@dataclass
class AuthenticatedIdentity:
    """Resolved end-user identity for the current invocation."""

    sub: Optional[str] = None
    email: Optional[str] = None
    name: Optional[str] = None
    customer_id: Optional[str] = None
    token_use: Optional[str] = None
    verified: bool = False
    claims: dict[str, Any] = field(default_factory=dict)

    @property
    def actor_id(self) -> Optional[str]:
        """Stable per-user id for memory namespacing and audit trails."""
        return self.customer_id or self.sub


@dataclass
class ActorContext:
    """Provenance for the current invocation — user, agent, and hop chain."""

    session_id: Optional[str] = None
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    agent_id: str = AGENT_ID
    initiator: Initiator = "external"
    requested_by: RequestedBy = "external_system"
    act_chain: list[str] = field(default_factory=list)

    def labels(self) -> list[str]:
        return list(self.act_chain)


# Per-invocation identity / actor context. contextvars keep these isolated
# across concurrent async invocations handled by the same worker process.
_current_identity: contextvars.ContextVar[Optional[AuthenticatedIdentity]] = contextvars.ContextVar(
    "current_identity", default=None
)
_current_actor: contextvars.ContextVar[Optional[ActorContext]] = contextvars.ContextVar(
    "current_actor", default=None
)


def set_current_identity(identity: Optional[AuthenticatedIdentity]) -> None:
    _current_identity.set(identity)


def get_current_identity() -> Optional[AuthenticatedIdentity]:
    return _current_identity.get()


def set_current_actor(actor: Optional[ActorContext]) -> None:
    _current_actor.set(actor)


def get_current_actor() -> Optional[ActorContext]:
    return _current_actor.get()


def classify_invocation(
    *,
    identity: AuthenticatedIdentity,
    has_portal_session: bool = False,
) -> tuple[Initiator, RequestedBy, list[str]]:
    """Classify who initiated this agent invoke and build the starting act_chain.

    Rules:
    - Verified Cognito user (portal or JWT-bearing client) → initiator=user
    - Unverified / no token → initiator=external
    Tool calls inside the agent loop later upgrade to initiator=both via hooks.
    """
    agent_label = f"agent:{AGENT_ID}"
    if identity.verified and identity.sub:
        user_label = f"user:{identity.customer_id or identity.sub}"
        return "user", "user_prompt", [user_label, agent_label]
    if has_portal_session:
        return "user", "user_prompt", [f"user:anonymous", agent_label]
    return "external", "external_system", [agent_label]


def begin_invocation_context(
    *,
    identity: AuthenticatedIdentity,
    session_id: Optional[str],
    has_portal_session: bool = False,
) -> ActorContext:
    """Set identity + actor context for this invocation and return the actor."""
    initiator, requested_by, chain = classify_invocation(
        identity=identity,
        has_portal_session=has_portal_session,
    )
    actor = ActorContext(
        session_id=session_id,
        agent_id=AGENT_ID,
        initiator=initiator,
        requested_by=requested_by,
        act_chain=chain,
    )
    set_current_identity(identity)
    set_current_actor(actor)
    return actor


# ---------------------------------------------------------------------------
# JWT verification
# ---------------------------------------------------------------------------
_issuer_cache: dict[str, Any] = {}


def _issuer_url() -> Optional[str]:
    if not COGNITO_USER_POOL_ID:
        return None
    return f"https://cognito-idp.{COGNITO_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}"


def _get_jwk_client():
    """Return a cached PyJWKClient for the configured user pool."""
    issuer = _issuer_url()
    if not issuer:
        return None
    if issuer not in _issuer_cache:
        import jwt  # imported lazily so local dev without the dep still loads

        jwks_url = f"{issuer}/.well-known/jwks.json"
        # lifespan caches keys; PyJWKClient refetches on unknown kid rotation.
        _issuer_cache[issuer] = jwt.PyJWKClient(jwks_url, lifespan=3600)
    return _issuer_cache[issuer]


def verify_cognito_jwt(token: str) -> dict[str, Any]:
    """Verify a Cognito access/id token and return its validated claims.

    Raises ``ValueError`` if the token is missing, malformed, expired, or fails
    signature / issuer / audience validation.
    """
    if not token or not isinstance(token, str):
        raise ValueError("no token provided")

    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()

    issuer = _issuer_url()
    if not issuer:
        raise ValueError("COGNITO_USER_POOL_ID is not configured; cannot verify token")

    import jwt

    # Peek (unverified) to branch on token_use — access tokens have no `aud`.
    unverified = jwt.decode(token, options={"verify_signature": False})
    token_use = unverified.get("token_use")

    jwk_client = _get_jwk_client()
    signing_key = jwk_client.get_signing_key_from_jwt(token)

    decode_kwargs: dict[str, Any] = {
        "algorithms": ["RS256"],
        "issuer": issuer,
        "options": {"require": ["exp", "iat", "sub"]},
    }
    if token_use == "id" and COGNITO_APP_CLIENT_ID:
        decode_kwargs["audience"] = COGNITO_APP_CLIENT_ID

    claims = jwt.decode(token, signing_key.key, **decode_kwargs)

    # Access tokens carry the app client in `client_id` rather than `aud`.
    if token_use == "access" and COGNITO_APP_CLIENT_ID:
        if claims.get("client_id") != COGNITO_APP_CLIENT_ID:
            raise ValueError("token client_id does not match COGNITO_APP_CLIENT_ID")

    if token_use not in ("access", "id"):
        raise ValueError(f"unexpected token_use: {token_use!r}")

    return claims


# ---------------------------------------------------------------------------
# Customer resolution
# ---------------------------------------------------------------------------
def _resolve_customer_id(claims: dict[str, Any]) -> Optional[str]:
    """Map Cognito claims to an internal customer id.

    Priority: explicit ``custom:customer_id`` claim, then email lookup against
    the customer store.
    """
    direct = claims.get(CUSTOMER_ID_CLAIM)
    if direct:
        return str(direct).strip().upper()

    email = (claims.get("email") or "").strip().lower()
    if not email:
        return None

    try:
        from store.loader import get_customers

        for cust_id, record in get_customers().items():
            if str(record.get("email", "")).strip().lower() == email:
                return cust_id
    except Exception as exc:  # store lookup is best-effort
        logger.warning("customer resolution by email failed: %s", exc)

    return None


def build_identity_from_token(token: Optional[str]) -> AuthenticatedIdentity:
    """Verify a token (if present) and return the resolved identity.

    Never raises: on any failure an unverified/empty identity is returned so the
    caller can decide how strict to be (see ``REQUIRE_VERIFIED_IDENTITY``).
    """
    if not token:
        return AuthenticatedIdentity(verified=False)

    try:
        claims = verify_cognito_jwt(token)
    except Exception as exc:
        logger.warning("JWT verification failed: %s", exc)
        return AuthenticatedIdentity(verified=False)

    customer_id = _resolve_customer_id(claims)
    identity = AuthenticatedIdentity(
        sub=claims.get("sub"),
        email=claims.get("email"),
        name=claims.get("name") or claims.get("cognito:username"),
        customer_id=customer_id,
        token_use=claims.get("token_use"),
        verified=True,
        claims=claims,
    )
    return identity


def extract_token_from_payload(payload: dict[str, Any]) -> Optional[str]:
    """Pull the bearer token from a variety of accepted payload shapes."""
    if not isinstance(payload, dict):
        return None
    # Prefer id_token — it carries email/name claims needed to resolve customer_id.
    for key in ("id_token", "access_token", "bearer_token", "authorization", "token"):
        value = payload.get(key)
        if value:
            return str(value)
    return None


# ---------------------------------------------------------------------------
# Audit logging — records actions taken *on behalf of* the end user
# ---------------------------------------------------------------------------
def redact_sensitive(value: Any) -> Any:
    """Recursively drop token-like keys from audit payloads."""
    if isinstance(value, dict):
        return {
            k: redact_sensitive(v)
            for k, v in value.items()
            if k.lower() not in _SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [redact_sensitive(v) for v in value]
    return value


def build_audit_record(
    action: str,
    *,
    session_id: Optional[str] = None,
    decision: Optional[Decision] = None,
    tool: Optional[str] = None,
    initiator: Optional[Initiator] = None,
    requested_by: Optional[RequestedBy] = None,
    **details: Any,
) -> dict[str, Any]:
    """Build a structured audit record (does not log). Used by tests and audit()."""
    identity = get_current_identity()
    actor = get_current_actor()

    # Tool calls inside a user session are attributed to both user and agent.
    resolved_initiator: Initiator
    if initiator is not None:
        resolved_initiator = initiator
    elif tool and actor and actor.initiator == "user":
        resolved_initiator = "both"
    elif actor:
        resolved_initiator = actor.initiator
    else:
        resolved_initiator = "external"

    resolved_requested_by: RequestedBy
    if requested_by is not None:
        resolved_requested_by = requested_by
    elif tool:
        resolved_requested_by = "agent_plan"
    elif actor:
        resolved_requested_by = actor.requested_by
    else:
        resolved_requested_by = "external_system"

    record: dict[str, Any] = {
        "ts": time.time(),
        "action": action,
        "customer_id": getattr(identity, "customer_id", None),
        "sub": getattr(identity, "sub", None),
        "email": getattr(identity, "email", None),
        "verified": getattr(identity, "verified", False),
        "session_id": session_id or (actor.session_id if actor else None),
        "request_id": actor.request_id if actor else None,
        "agent_id": (actor.agent_id if actor else AGENT_ID),
        "initiator": resolved_initiator,
        "requested_by": resolved_requested_by,
        "act_chain": list(actor.act_chain) if actor else [f"agent:{AGENT_ID}"],
    }
    if decision is not None:
        record["decision"] = decision
    if tool is not None:
        record["tool"] = tool

    safe_details = redact_sensitive(details)
    if isinstance(safe_details, dict):
        record.update(safe_details)
    return record


def audit(
    action: str,
    *,
    session_id: Optional[str] = None,
    decision: Optional[Decision] = None,
    tool: Optional[str] = None,
    initiator: Optional[Initiator] = None,
    requested_by: Optional[RequestedBy] = None,
    **details: Any,
) -> dict[str, Any]:
    """Emit a structured JSON audit record for user-context propagation.

    Never logs raw tokens — only the resolved identity and action metadata.
    Returns the record for tests / callers that need to inspect it.
    """
    record = build_audit_record(
        action,
        session_id=session_id,
        decision=decision,
        tool=tool,
        initiator=initiator,
        requested_by=requested_by,
        **details,
    )
    # JSON line so CloudWatch metric filters can match reliably.
    audit_logger.info("AUDIT %s", json.dumps(record, default=str, separators=(",", ":")))
    return record
