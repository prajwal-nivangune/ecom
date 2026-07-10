import logging
import os
import re
from typing import Optional

from strands.tools.mcp.mcp_client import MCPClient

logger = logging.getLogger(__name__)

DEFAULT_GATEWAY_MCP_URL = (
    "https://bootcamp-gateway-jwodqi3x4j.gateway.bedrock-agentcore.us-west-2.amazonaws.com/mcp"
)
# Matches connection id "bootcamp-gateway" in agentcore.json.
BOOTCAMP_GATEWAY_CONNECTION_TOKEN = "BOOTCAMP_GATEWAY"

# Gateway exposes Lambda tools as TargetName___tool_name (prefix is on the server side).
STORE_GATEWAY_TOOL_FILTERS = {
    "allowed": [
        re.compile(r".*___get_order_details$"),
        re.compile(r".*___get_shipment_status$"),
    ],
}


def _resolve_gateway_mcp_url() -> str | None:
    """Resolve AgentCore Gateway MCP endpoint from connection discovery env vars."""
    for env_name in (
        f"GATEWAY_{BOOTCAMP_GATEWAY_CONNECTION_TOKEN}_URL",
        f"GATEWAY_{BOOTCAMP_GATEWAY_CONNECTION_TOKEN}_MCP_URL",
        "AGENTCORE_GATEWAY_MCP_URL",
        "STORE_GATEWAY_MCP_URL",
    ):
        url = os.getenv(env_name)
        if url:
            logger.info("Resolved gateway MCP URL from %s", env_name)
            return url.rstrip("/")

    return DEFAULT_GATEWAY_MCP_URL


def get_streamable_http_mcp_client() -> Optional[MCPClient]:
    """Return an IAM-authenticated MCP client for the AgentCore Gateway, or None if unavailable."""
    endpoint = _resolve_gateway_mcp_url()
    if not endpoint:
        logger.warning("Gateway MCP URL not configured; gateway tools disabled")
        return None

    region = os.getenv("AWS_REGION", "us-west-2")

    try:
        from mcp_proxy_for_aws.client import aws_iam_streamablehttp_client

        logger.info("AgentCore Gateway MCP enabled (region=%s, endpoint=%s)", region, endpoint)
        return MCPClient(
            lambda: aws_iam_streamablehttp_client(
                endpoint=endpoint,
                aws_region=region,
                aws_service="bedrock-agentcore",
            ),
            tool_filters=STORE_GATEWAY_TOOL_FILTERS,
        )
    except ImportError:
        logger.warning("mcp-proxy-for-aws not installed; gateway MCP tools disabled")
        return None
    except Exception as exc:
        logger.warning("Failed to initialize gateway MCP client: %s", exc)
        return None


def load_gateway_mcp_tools(client: MCPClient) -> list:
    """Return gateway MCP tool handles; caller must keep ``client`` session active."""
    tools = client.list_tools_sync()
    names = [tool.tool_name for tool in tools]
    logger.info("Loaded gateway MCP tools: %s", names)
    return tools


def discover_store_gateway_tool_names() -> list[str]:
    """Connect once to list gateway tool names exposed to the agent (includes target prefix)."""
    client = get_streamable_http_mcp_client()
    if not client:
        return []

    try:
        with client:
            tools = client.list_tools_sync()
            names = [tool.tool_name for tool in tools]
            logger.info("Discovered gateway tools: %s", names)
            return names
    except Exception as exc:
        logger.warning("Gateway tool discovery failed: %s", exc)
        return []
