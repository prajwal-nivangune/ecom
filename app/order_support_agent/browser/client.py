import logging
import os

logger = logging.getLogger(__name__)

DEFAULT_BROWSER_ID = "aws.browser.v1"
# Matches connection id "managed-browser" in agentcore.json (see connectionEnvToken in @aws/agentcore-cdk).
MANAGED_BROWSER_CONNECTION_TOKEN = "MANAGED_BROWSER"


def _browser_id_from_arn(arn: str) -> str:
    """Extract browser identifier from an AgentCore browser ARN."""
    return arn.rsplit("/", 1)[-1]


def _resolve_browser_identifier() -> str:
    """Resolve browser identifier from connection discovery env vars or ARN."""
    conn_id = os.getenv(f"BROWSER_{MANAGED_BROWSER_CONNECTION_TOKEN}_ID")
    if conn_id:
        return conn_id

    for env_name in (
        f"BROWSER_{MANAGED_BROWSER_CONNECTION_TOKEN}_ARN",
        "AGENTCORE_BROWSER_ARN",
    ):
        arn = os.getenv(env_name)
        if arn:
            browser_id = _browser_id_from_arn(arn)
            logger.info("Resolved browser id %s from %s", browser_id, env_name)
            return browser_id

    return os.getenv("AGENTCORE_BROWSER_ID", DEFAULT_BROWSER_ID)


def get_browser_tools() -> list:
    """Return AgentCore Browser tools for the Strands agent, or [] if unavailable."""
    region = os.getenv("AWS_REGION", "us-west-2")
    browser_id = _resolve_browser_identifier()

    try:
        from strands_tools.browser import AgentCoreBrowser

        browser = AgentCoreBrowser(region=region, identifier=browser_id)
        logger.info(
            "AgentCore Browser enabled (region=%s, identifier=%s)",
            region,
            browser_id,
        )
        return [browser.browser]
    except ImportError:
        logger.warning("strands-agents-tools not installed; Browser tool disabled")
        return []
    except Exception as exc:
        logger.warning("Failed to initialize AgentCore Browser: %s", exc)
        return []
