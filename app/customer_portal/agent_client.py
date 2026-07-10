"""Client for invoking the deployed AgentCore Runtime with user identity.

The end-user's Cognito token is passed *inside* the invocation payload so the
agent can cryptographically verify it and propagate the customer identity into
the session. The runtime itself is reached via SigV4 (the portal's AWS creds).
"""

from __future__ import annotations

import json
from typing import Iterator, Optional

import boto3
from botocore.config import Config

from aws_creds import _aws_session


def _client(region: str):
    # Long read timeout: agent turns can take a while (tool calls, browser, etc.).
    config = Config(read_timeout=300, connect_timeout=15, retries={"max_attempts": 2})
    return _aws_session().client("bedrock-agentcore", region_name=region, config=config)


def _extract_error(event: dict) -> Optional[str]:
    """Pull a user-visible error from runtime stream error events."""
    if not isinstance(event, dict):
        return None

    err = event.get("error")
    if isinstance(err, str) and err:
        # Prefer the detailed Bedrock message over the generic wrapper text.
        generic = "An error occurred during streaming"
        if err != generic:
            return err
        if isinstance(event.get("message"), str) and event["message"] != generic:
            return event["message"]
        return err

    inner = event.get("event", event)
    if isinstance(inner.get("internalServerException"), dict):
        msg = inner["internalServerException"].get("message")
        if isinstance(msg, str) and msg:
            return msg

    return None


def _extract_text(event: dict) -> Optional[str]:
    """Pull assistant text from Strands / Bedrock stream event shapes."""
    if not isinstance(event, dict):
        return None

    # Strands high-level stream events.
    data = event.get("data")
    if isinstance(data, str) and data:
        return data

    delta = event.get("delta")
    if isinstance(delta, dict):
        text = delta.get("text")
        if text:
            return text

    inner = event.get("event", event)

    delta = inner.get("contentBlockDelta", {}).get("delta", {})
    text = delta.get("text")
    if text:
        return text

    if isinstance(inner.get("data"), str):
        return inner["data"]

    message = inner.get("message") or event.get("message")
    if isinstance(message, str):
        return message

    result = event.get("result")
    if result is not None and hasattr(result, "message"):
        msg = result.message
        if isinstance(msg, str):
            return msg

    return None


def _parse_stream_line(line: str) -> Optional[dict]:
    """Parse one SSE or NDJSON line into an event dict."""
    line = line.strip()
    if not line or line.startswith(":"):
        return None
    if line.startswith("data: "):
        line = line[6:]
    try:
        parsed = json.loads(line)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def stream_agent_reply(
    prompt: str,
    *,
    id_token: str,
    access_token: str,
    session_id: str,
    user_sub: Optional[str],
    runtime_arn: str,
    region: str,
    qualifier: str = "DEFAULT",
) -> Iterator[str]:
    """Invoke the agent and yield response text chunks as they stream in.

    ``session_id`` must be stable across a conversation and >= 33 chars. The
    identity token travels in the payload; ``user_sub`` is echoed as the runtime
    user id for session isolation.
    """
    client = _client(region)
    payload = json.dumps(
        {
            "prompt": prompt,
            # id_token first in payload so agent-side verification prefers
            # claims that include email/name for customer resolution.
            "id_token": id_token,
            "access_token": access_token,
        }
    ).encode("utf-8")

    kwargs = {
        "agentRuntimeArn": runtime_arn,
        "runtimeSessionId": session_id,
        "payload": payload,
        "qualifier": qualifier,
    }
    if user_sub:
        kwargs["runtimeUserId"] = user_sub

    response = client.invoke_agent_runtime(**kwargs)

    content_type = response.get("contentType", "")
    body = response["response"]

    if "text/event-stream" in content_type or "application/x-ndjson" in content_type:
        for raw in body.iter_lines(chunk_size=1):
            if not raw:
                continue
            line = raw.decode("utf-8")
            event = _parse_stream_line(line)
            if event is None:
                # Skip unparseable SSE payloads (e.g. Python repr of Strands events).
                if line and not line.startswith("data:") and not line.startswith("{"):
                    yield line
                continue
            err = _extract_error(event)
            if err:
                yield f"Sorry — the assistant hit an error: {err}"
                return
            text = _extract_text(event)
            if text:
                yield text
        return

    # Non-streaming JSON response.
    raw_body = body.read()
    if not raw_body:
        return
    try:
        data = json.loads(raw_body)
    except (json.JSONDecodeError, TypeError):
        yield raw_body.decode("utf-8", errors="replace")
        return

    if isinstance(data, dict):
        text = _extract_text(data)
        if text:
            yield text
            return
        message = (
            data.get("output", {}).get("message")
            or data.get("message")
            or data.get("result")
        )
        yield message if isinstance(message, str) else json.dumps(data, indent=2)
    else:
        yield str(data)
