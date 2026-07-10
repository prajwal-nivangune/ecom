"""Regression tests for identity audit redaction and actor-chain schema."""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from identity.context import (  # noqa: E402
    AuthenticatedIdentity,
    audit,
    begin_invocation_context,
    build_audit_record,
    classify_invocation,
    redact_sensitive,
    set_current_actor,
    set_current_identity,
)


SENSITIVE = ("id_token", "access_token", "refresh_token", "bearer_token", "authorization", "token")


def _load_lambda_module():
    path = ROOT / "lambda" / "lambda_function.py"
    spec = importlib.util.spec_from_file_location("order_support_lambda_function", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _clear_context():
    set_current_identity(None)
    set_current_actor(None)
    yield
    set_current_identity(None)
    set_current_actor(None)


def test_redact_sensitive_drops_token_keys():
    payload = {
        "action": "agent_invoked",
        "id_token": "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb",
        "access_token": "secret-access",
        "refresh_token": "secret-refresh",
        "nested": {"token": "should-go", "customer_id": "CUST-1001"},
        "prompt": "Where is my order?",
    }
    cleaned = redact_sensitive(payload)
    for key in SENSITIVE:
        assert key not in cleaned
    assert "token" not in cleaned["nested"]
    assert cleaned["nested"]["customer_id"] == "CUST-1001"
    assert cleaned["prompt"] == "Where is my order?"


def test_build_audit_record_never_includes_tokens():
    identity = AuthenticatedIdentity(
        sub="sub-123",
        email="priya.sharma@example.com",
        customer_id="CUST-1001",
        verified=True,
    )
    begin_invocation_context(identity=identity, session_id="portal-abc")

    record = build_audit_record(
        "agent_invoked",
        decision="allow",
        id_token="leak-me",
        access_token="leak-me-too",
        refresh_token="also-leak",
        bearer_token="nope",
    )
    serialized = json.dumps(record)
    for key in SENSITIVE:
        assert key not in record
        assert f'"{key}"' not in serialized
    assert "leak-me" not in serialized
    assert record["initiator"] == "user"
    assert record["act_chain"][0].startswith("user:")
    assert any(x.startswith("agent:") for x in record["act_chain"])
    assert record["customer_id"] == "CUST-1001"


def test_audit_emits_json_line(caplog):
    identity = AuthenticatedIdentity(sub="sub-1", customer_id="CUST-1001", verified=True)
    begin_invocation_context(identity=identity, session_id="s1")

    with caplog.at_level(logging.INFO, logger="order_support_agent.audit"):
        record = audit("tool_called", tool="get_customer_profile", decision="allow")

    assert record["initiator"] == "both"
    assert any("AUDIT {" in r.message for r in caplog.records)
    for r in caplog.records:
        if "AUDIT {" in r.message:
            payload = json.loads(r.message.split("AUDIT ", 1)[1])
            assert "id_token" not in payload
            assert payload["action"] == "tool_called"


def test_classify_external_without_token():
    identity = AuthenticatedIdentity(verified=False)
    initiator, requested_by, chain = classify_invocation(identity=identity)
    assert initiator == "external"
    assert requested_by == "external_system"
    assert chain == ["agent:order_support_agent"]


def test_classify_user_with_verified_identity():
    identity = AuthenticatedIdentity(sub="abc", customer_id="CUST-1001", verified=True)
    initiator, requested_by, chain = classify_invocation(identity=identity)
    assert initiator == "user"
    assert requested_by == "user_prompt"
    assert chain[0] == "user:CUST-1001"


def test_lambda_fail_closed_without_customer_id():
    mod = _load_lambda_module()
    # Use a plausible order id; missing customer_id must deny before lookup.
    result = mod.get_order_details("ORD-2001", customer_id=None)
    assert "error" in result
    assert "customer_id" in result["error"].lower()


def test_lambda_denies_ownership_mismatch():
    mod = _load_lambda_module()
    orders = mod._get_orders()
    order_id, order = next(iter(orders.items()))
    wrong_customer = "CUST-DOES-NOT-OWN"
    assert order["customer_id"] != wrong_customer
    result = mod.get_order_details(order_id, customer_id=wrong_customer)
    assert "error" in result
    assert "does not belong" in result["error"].lower()


def test_gateway_pin_injects_verified_customer_id():
    from identity.hooks import _pin_customer_id

    begin_invocation_context(
        identity=AuthenticatedIdentity(sub="s", customer_id="CUST-1001", verified=True),
        session_id="s1",
    )
    tool_use, deny, auth = _pin_customer_id(
        {
            "name": "StoreTarget___get_order_details",
            "toolUseId": "t1",
            "input": {"order_id": "ORD-5501"},
        }
    )
    assert deny is None
    assert auth == "CUST-1001"
    assert tool_use["input"]["customer_id"] == "CUST-1001"
