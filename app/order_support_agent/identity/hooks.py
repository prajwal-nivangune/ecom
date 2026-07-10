"""Strands hooks: universal tool audit + pin verified customer_id into gateway tools."""

from __future__ import annotations

import logging
import re
from typing import Any

from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent, HookProvider, HookRegistry

from identity.context import (
    audit,
    get_current_actor,
    get_current_identity,
)

logger = logging.getLogger(__name__)

# Gateway Lambda tools that must receive the verified customer_id (fail-closed downstream).
_GATEWAY_CUSTOMER_PIN_PATTERNS = (
    re.compile(r"(^|___)get_order_details$"),
    re.compile(r"(^|___)get_shipment_status$"),
)


def _tool_name(tool_use: dict[str, Any]) -> str:
    return str(tool_use.get("name") or "")


def _needs_customer_pin(tool_name: str) -> bool:
    return any(p.search(tool_name) for p in _GATEWAY_CUSTOMER_PIN_PATTERNS)


def _pin_customer_id(tool_use: dict[str, Any]) -> tuple[dict[str, Any], str | None, str | None]:
    """Rewrite tool input so customer_id is the verified identity.

    Returns (mutated_tool_use, deny_message_or_None, verified_customer_id).
    """
    identity = get_current_identity()
    auth_id = identity.customer_id if (identity and identity.verified) else None
    if not auth_id:
        return tool_use, "Access denied: verified customer_id is required for this tool.", None

    # tool_use may be a TypedDict-like mapping; mutate a shallow copy of input.
    raw_input = tool_use.get("input")
    if not isinstance(raw_input, dict):
        raw_input = {}
    else:
        raw_input = dict(raw_input)

    requested = raw_input.get("customer_id")
    if requested and str(requested).strip().upper() != auth_id:
        audit(
            "access_denied",
            tool=_tool_name(tool_use),
            decision="deny",
            requested_customer_id=str(requested).strip().upper(),
            authorized_customer_id=auth_id,
        )
        return tool_use, "Access denied: you can only access your own account.", auth_id

    raw_input["customer_id"] = auth_id
    tool_use = dict(tool_use)
    tool_use["input"] = raw_input
    return tool_use, None, auth_id


def _result_status(result: Any) -> str:
    if isinstance(result, dict):
        status = result.get("status")
        if status:
            return str(status)
        # ToolResult-shaped content may nest an error payload.
        content = result.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and "json" in block:
                    payload = block["json"]
                    if isinstance(payload, dict) and payload.get("error"):
                        return "error"
        if result.get("error"):
            return "error"
    return "success"


class IdentityAuditHook(HookProvider):
    """Paved-path audit + auth for every tool call (store, MCP, browser, code interpreter)."""

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self.on_before_tool)
        registry.add_callback(AfterToolCallEvent, self.on_after_tool)

    def on_before_tool(self, event: BeforeToolCallEvent) -> None:
        name = _tool_name(event.tool_use)
        actor = get_current_actor()

        if _needs_customer_pin(name):
            pinned, deny_msg, _auth_id = _pin_customer_id(dict(event.tool_use))
            if deny_msg:
                event.cancel_tool = deny_msg
                audit(
                    "tool_called",
                    tool=name,
                    decision="deny",
                    reason=deny_msg,
                    initiator="both" if actor and actor.initiator == "user" else None,
                )
                return
            event.tool_use = pinned  # type: ignore[assignment]

        audit(
            "tool_called",
            tool=name,
            decision="allow",
            phase="before",
            initiator="both" if actor and actor.initiator == "user" else None,
            tool_input_keys=sorted((event.tool_use.get("input") or {}).keys())
            if isinstance(event.tool_use.get("input"), dict)
            else [],
        )

    def on_after_tool(self, event: AfterToolCallEvent) -> None:
        name = _tool_name(event.tool_use)
        actor = get_current_actor()
        if event.cancel_message:
            decision = "deny"
            status = "cancelled"
        elif event.exception is not None:
            decision = "deny"
            status = "error"
        else:
            status = _result_status(event.result)
            decision = "deny" if status == "error" else "allow"

        audit(
            "tool_result",
            tool=name,
            decision=decision,  # type: ignore[arg-type]
            status=status,
            phase="after",
            initiator="both" if actor and actor.initiator == "user" else None,
            error=str(event.exception) if event.exception else None,
            cancel_message=event.cancel_message,
        )
