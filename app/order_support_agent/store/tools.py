from strands import tool

from store.loader import get_customers, get_orders


def _normalize_id(value: str) -> str:
    return value.strip().upper()


@tool
def get_customer_profile(customer_id: str) -> dict:
    """Fetch a customer profile by customer ID (e.g. CUST-1001).

    Returns name, email, loyalty tier, and order IDs linked to the customer.
    Use when you have a customer ID and need profile or linked order IDs.
    """
    customers = get_customers()
    customer = customers.get(_normalize_id(customer_id))
    if not customer:
        return {"error": f"Customer not found: {customer_id}"}
    return customer


@tool
def get_customer_orders(customer_id: str) -> dict:
    """List all orders for a customer ID (status, value, dates).

    Use after the customer provides their ID. Pair with gateway order/shipment tools for full details.
    """
    customers = get_customers()
    orders = get_orders()
    customer = customers.get(_normalize_id(customer_id))
    if not customer:
        return {"error": f"Customer not found: {customer_id}"}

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
