import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_CODE_INTERPRETER_ID = "aws.codeinterpreter.v1"
# Matches connection id "managed-code-interpreter" in agentcore.json.
MANAGED_CODE_INTERPRETER_CONNECTION_TOKEN = "MANAGED_CODE_INTERPRETER"


def _code_interpreter_id_from_arn(arn: str) -> str:
    """Extract code interpreter identifier from an AgentCore ARN."""
    return arn.rsplit("/", 1)[-1]


def _resolve_code_interpreter_identifier() -> str:
    """Resolve code interpreter identifier from connection discovery env vars or ARN."""
    conn_id = os.getenv(f"CODE_INTERPRETER_{MANAGED_CODE_INTERPRETER_CONNECTION_TOKEN}_ID")
    if conn_id:
        return conn_id

    for env_name in (
        f"CODE_INTERPRETER_{MANAGED_CODE_INTERPRETER_CONNECTION_TOKEN}_ARN",
        "AGENTCORE_CODE_INTERPRETER_ARN",
    ):
        arn = os.getenv(env_name)
        if arn:
            interpreter_id = _code_interpreter_id_from_arn(arn)
            logger.info("Resolved code interpreter id %s from %s", interpreter_id, env_name)
            return interpreter_id

    return os.getenv("AGENTCORE_CODE_INTERPRETER_ID", DEFAULT_CODE_INTERPRETER_ID)


def get_code_interpreter_tools(session_id: Optional[str] = None) -> list:
    """Return AgentCore Code Interpreter tools for the Strands agent, or [] if unavailable."""
    region = os.getenv("AWS_REGION", "us-west-2")
    interpreter_id = _resolve_code_interpreter_identifier()

    try:
        from strands_tools.code_interpreter import AgentCoreCodeInterpreter

        interpreter = AgentCoreCodeInterpreter(
            region=region,
            identifier=interpreter_id,
            session_name=session_id,
            auto_create=True,
            persist_sessions=True,
        )
        logger.info(
            "AgentCore Code Interpreter enabled (region=%s, identifier=%s, session=%s)",
            region,
            interpreter_id,
            session_id or interpreter.default_session,
        )
        return [interpreter.code_interpreter]
    except ImportError:
        logger.warning("strands-agents-tools not installed; Code Interpreter tool disabled")
        return []
    except Exception as exc:
        logger.warning("Failed to initialize AgentCore Code Interpreter: %s", exc)
        return []
