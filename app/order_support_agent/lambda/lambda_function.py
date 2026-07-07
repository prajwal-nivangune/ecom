"""AgentCore Gateway Lambda target — order and shipment tools.

Exposes:
  - get_order_details
  - get_shipment_status

Tool name is passed via context.client_context.custom['bedrockAgentCoreToolName']
with a target prefix separated by '___'. Arguments arrive directly on `event`.
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

TOOL_NAME_DELIMITER = "___"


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


def get_order_details(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch full order details by order ID. Optionally pass customer_id to verify ownership."""
    orders = _get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        return {"error": f"Order not found: {order_id}"}

    if customer_id and order["customer_id"] != _normalize_id(customer_id):
        return {"error": f"Order {order_id} does not belong to customer {customer_id}"}

    return order


def get_shipment_status(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch shipment and tracking details for an order ID. Pass customer_id to verify ownership."""
    orders = _get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        return {"error": f"Order not found: {order_id}"}

    if customer_id and order["customer_id"] != _normalize_id(customer_id):
        return {"error": f"Order {order_id} does not belong to customer {customer_id}"}

    shipment = _get_shipments().get(_normalize_id(order_id))
    if not shipment:
        return {
            "order_id": order["order_id"],
            "status": order["status"],
            "message": "No shipment record yet (order may not have shipped).",
        }

    return shipment


def _resolve_tool_name(context: Any) -> str:
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    raw_name = custom.get("bedrockAgentCoreToolName", "")
    if TOOL_NAME_DELIMITER in raw_name:
        return raw_name[raw_name.index(TOOL_NAME_DELIMITER) + len(TOOL_NAME_DELIMITER) :]
    return raw_name


def handler(event: dict, context: Any) -> dict:
    tool_name = _resolve_tool_name(context)
    logger.info("Tool=%s event=%s", tool_name, json.dumps(event))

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

    return {"error": f"Unknown tool: {tool_name}"}


lambda_handler = handler
