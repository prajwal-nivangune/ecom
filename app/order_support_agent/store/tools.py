from strands import tool

from store.loader import get_customers, get_orders, get_shipments


def _normalize_id(value: str) -> str:
    return value.strip().upper()


@tool
def get_customer_profile(customer_id: str) -> dict:
    """Fetch a customer profile by customer ID (e.g. CUST-1001).

    Returns name, email, loyalty tier, and order IDs linked to the customer.
    """
    customers = get_customers()
    customer = customers.get(_normalize_id(customer_id))
    if not customer:
        return {"error": f"Customer not found: {customer_id}"}
    return customer


@tool
def get_customer_orders(customer_id: str) -> dict:
    """List all orders for a customer ID. Use after the customer provides their ID."""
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


@tool
def get_order_details(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch full order details by order ID. Optionally pass customer_id to verify ownership."""
    orders = get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        return {"error": f"Order not found: {order_id}"}

    if customer_id:
        if order["customer_id"] != _normalize_id(customer_id):
            return {"error": f"Order {order_id} does not belong to customer {customer_id}"}

    return order


@tool
def get_shipment_status(order_id: str, customer_id: str | None = None) -> dict:
    """Fetch shipment and tracking details for an order ID.

    Includes carrier, tracking number, promised and actual delivery dates, and status.
    """
    orders = get_orders()
    order = orders.get(_normalize_id(order_id))
    if not order:
        return {"error": f"Order not found: {order_id}"}

    if customer_id and order["customer_id"] != _normalize_id(customer_id):
        return {"error": f"Order {order_id} does not belong to customer {customer_id}"}

    shipment = get_shipments().get(_normalize_id(order_id))
    if not shipment:
        return {
            "order_id": order["order_id"],
            "status": order["status"],
            "message": "No shipment record yet (order may not have shipped).",
        }

    return shipment


STORE_TOOLS = [
    get_customer_profile,
    get_customer_orders,
    get_order_details,
    get_shipment_status,
]
