from typing import Optional

from strands import tool

from store.loader import get_customers, get_orders
from identity.context import audit, get_current_identity


def _normalize_id(value: str) -> str:
    return value.strip().upper()


def _authorize(requested_id: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """Resolve and authorize the customer id for a tool call.

    Returns ``(customer_id, error)``. When a verified customer is signed in the
    request is pinned to that customer: an omitted id defaults to them, and a
    mismatched id is denied so a user can never read another account's data.
    """
    identity = get_current_identity()
    auth_id = identity.customer_id if (identity and identity.verified) else None

    if auth_id:
        target = _normalize_id(requested_id) if requested_id else auth_id
        if target != auth_id:
            audit(
                "access_denied",
                requested_customer_id=target,
                tool="store",
                decision="deny",
            )
            return None, {
                "error": "Access denied: you can only access your own account.",
                "authorized_customer_id": auth_id,
            }
        return auth_id, None

    # No verified identity (e.g. local dev): fall back to the requested id.
    if not requested_id:
        return None, {"error": "customer_id is required."}
    return _normalize_id(requested_id), None


@tool
def get_customer_profile(customer_id: Optional[str] = None) -> dict:
    """Fetch the signed-in customer's profile (name, email, loyalty tier, order IDs).

    When a customer is signed in you may omit customer_id — it defaults to their
    own account. Requests for a different customer are denied.
    """
    resolved, error = _authorize(customer_id)
    if error:
        return error

    customers = get_customers()
    customer = customers.get(resolved)
    if not customer:
        return {"error": f"Customer not found: {resolved}"}
    audit(
        "get_customer_profile",
        customer_id=resolved,
        tool="get_customer_profile",
        decision="allow",
    )
    return customer


@tool
def get_customer_orders(customer_id: Optional[str] = None) -> dict:
    """List orders for the signed-in customer (status, value, dates).

    When a customer is signed in you may omit customer_id — it defaults to their
    own account. Requests for a different customer are denied.
    """
    resolved, error = _authorize(customer_id)
    if error:
        return error

    customers = get_customers()
    orders = get_orders()
    customer = customers.get(resolved)
    if not customer:
        return {"error": f"Customer not found: {resolved}"}

    customer_orders = []
    for order_id in customer.get("order_ids", []):
        order = orders.get(order_id)
        if order:
            customer_orders.append(
                {
                    "order_id": order["order_id"],
                    "status": order["status"],
                    "order_value": order["order_value"],
                    "currency": order["currency"],
                    "placed_at": order["placed_at"],
                    "shipped_at": order["shipped_at"],
                }
            )

    audit(
        "get_customer_orders",
        customer_id=resolved,
        tool="get_customer_orders",
        decision="allow",
        order_count=len(customer_orders),
    )
    return {
        "customer_id": customer["customer_id"],
        "customer_name": customer["name"],
        "loyalty_tier": customer["loyalty_tier"],
        "orders": customer_orders,
    }


STORE_TOOLS = [
    get_customer_profile,
    get_customer_orders,
]
