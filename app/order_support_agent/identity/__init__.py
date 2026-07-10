"""User-identity propagation package for the Order Support Agent."""

from identity.context import (
    AGENT_ID,
    ActorContext,
    AuthenticatedIdentity,
    audit,
    begin_invocation_context,
    build_audit_record,
    build_identity_from_token,
    classify_invocation,
    extract_token_from_payload,
    get_current_actor,
    get_current_identity,
    redact_sensitive,
    set_current_actor,
    set_current_identity,
    verify_cognito_jwt,
    REQUIRE_VERIFIED_IDENTITY,
)
from identity.hooks import IdentityAuditHook

__all__ = [
    "AGENT_ID",
    "ActorContext",
    "AuthenticatedIdentity",
    "IdentityAuditHook",
    "audit",
    "begin_invocation_context",
    "build_audit_record",
    "build_identity_from_token",
    "classify_invocation",
    "extract_token_from_payload",
    "get_current_actor",
    "get_current_identity",
    "redact_sensitive",
    "set_current_actor",
    "set_current_identity",
    "verify_cognito_jwt",
    "REQUIRE_VERIFIED_IDENTITY",
]
