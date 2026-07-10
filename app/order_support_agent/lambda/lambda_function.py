"""AgentCore Gateway Lambda target — order and shipment tools.

Exposes:
  - get_order_details
  - get_shipment_status

Tool name is passed via context.client_context.custom['bedrockAgentCoreToolName']
with a target prefix separated by '___'. Arguments arrive directly on `event`.

Authorization is fail-closed: ``customer_id`` is required and must own the order.
Structured AUDIT JSON lines mirror the agent runtime audit schema so CloudWatch
can attribute allow/deny decisions at the gateway hop.
"""

from __future__ import annotations

import json
import logging
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
audit_logger = logging.getLogger("order_support_agent.audit")
audit_logger.setLevel(logging.INFO)

TOOL_NAME_DELIMITER = "___"
AGENT_ID = os.getenv("AGENT_ID", "order_support_agent")


def _normalize_id(value: str) -> str:
    return value.strip().upper()


def _data_dir() -> Path:
    if override := os.getenv("MOCK_DATA_DIR"):
        return Path(override)

    bundled = Path(__file__).resolve().parent / "mock_data"
    if bundled.is_dir():
        return bundled

    return Path(__file__).resolve().parent.parent / "mock_data"


@lru_cache(maxsize=1)
def _load_json(filename: str) -> dict[str, Any]:
    path = _data_dir() / filename
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _get_orders() -> dict[str, Any]:
    return _load_json("orders.json")


def _get_shipments() -> dict[str, Any]:
    return _load_json("shipments.json")


def _audit(
    action: str,
    *,
    tool: str,
    decision: str,
    customer_id: str | None = None,
    order_id: str | None = None,
    **details: Any,
) -> None:
    """Emit a structured AUDIT JSON line (never includes tokens)."""
    record = {
        "ts": time.time(),
        "action": action,
        "tool": tool,
        "decision": decision,
        "customer_id": customer_id,
        "order_id": order_id,
        "agent_id": AGENT_ID,
        "initiator": "both",
        "requested_by": "agent_plan",
        "act_chain": [f"agent:{AGENT_ID}", f"tool:{tool}"],
        "source": "gateway_lambda",
    }
    record.update(details)
    audit_logger.info("AUDIT %s", json.dumps(record, default=str, separators=(",", ":")))


def _require_customer_id(customer_id: str | None, *, tool: str, order_id: str) -> str | dict:
    """Fail closed when customer_id is missing."""
    if not customer_id or not str(customer_id).strip():
        _audit(
            "access_denied",
            tool=tool,
            decision="deny",
            customer_id=None,
            order_id=order_id,
            reason="customer_id_required",
        )
        return {"error": "customer_id is required."}
    return _normalize_id(customer_id)


def get_order_details(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch full order details by order ID. Requires customer_id ownership check."""
    tool = "get_order_details"
    required = _require_customer_id(customer_id, tool=tool, order_id=order_id)
    if isinstance(required, dict):
        return required
    auth_customer = required

    orders = _get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        _audit(
            "tool_result",
            tool=tool,
            decision="deny",
            customer_id=auth_customer,
            order_id=order_id,
            reason="not_found",
        )
        return {"error": f"Order not found: {order_id}"}

    if order["customer_id"] != auth_customer:
        _audit(
            "access_denied",
            tool=tool,
            decision="deny",
            customer_id=auth_customer,
            order_id=order_id,
            owner_customer_id=order["customer_id"],
            reason="ownership_mismatch",
        )
        return {
            "error": f"Order {order_id} does not belong to customer {auth_customer}",
        }

    _audit(
        "tool_result",
        tool=tool,
        decision="allow",
        customer_id=auth_customer,
        order_id=order_id,
    )
    return order


def get_shipment_status(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch shipment details. Requires customer_id ownership check."""
    tool = "get_shipment_status"
    required = _require_customer_id(customer_id, tool=tool, order_id=order_id)
    if isinstance(required, dict):
        return required
    auth_customer = required

    orders = _get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        _audit(
            "tool_result",
            tool=tool,
            decision="deny",
            customer_id=auth_customer,
            order_id=order_id,
            reason="not_found",
        )
        return {"error": f"Order not found: {order_id}"}

    if order["customer_id"] != auth_customer:
        _audit(
            "access_denied",
            tool=tool,
            decision="deny",
            customer_id=auth_customer,
            order_id=order_id,
            owner_customer_id=order["customer_id"],
            reason="ownership_mismatch",
        )
        return {
            "error": f"Order {order_id} does not belong to customer {auth_customer}",
        }

    shipment = _get_shipments().get(_normalize_id(order_id))
    if not shipment:
        _audit(
            "tool_result",
            tool=tool,
            decision="allow",
            customer_id=auth_customer,
            order_id=order_id,
            note="no_shipment_record",
        )
        return {
            "order_id": order["order_id"],
            "status": order["status"],
            "message": "No shipment record yet (order may not have shipped).",
        }

    _audit(
        "tool_result",
        tool=tool,
        decision="allow",
        customer_id=auth_customer,
        order_id=order_id,
    )
    return shipment


def _resolve_tool_name(context: Any) -> str:
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    raw_name = custom.get("bedrockAgentCoreToolName", "")
    if TOOL_NAME_DELIMITER in raw_name:
        return raw_name[raw_name.index(TOOL_NAME_DELIMITER) + len(TOOL_NAME_DELIMITER) :]
    return raw_name


def handler(event: dict, context: Any) -> dict:
    tool_name = _resolve_tool_name(context)
    # Do not log full event payloads that might carry secrets; log keys only.
    logger.info("Tool=%s event_keys=%s", tool_name, sorted(event.keys()) if isinstance(event, dict) else type(event))

    if tool_name == "get_order_details":
        return get_order_details(
            order_id=event["order_id"],
            customer_id=event.get("customer_id"),
        )

    if tool_name == "get_shipment_status":
        return get_shipment_status(
            order_id=event["order_id"],
            customer_id=event.get("customer_id"),
        )

    _audit(
        "tool_result",
        tool=tool_name or "unknown",
        decision="deny",
        reason="unknown_tool",
    )
    return {"error": f"Unknown tool: {tool_name}"}


lambda_handler = handler
