import os

from strands.models.bedrock import BedrockModel

GUARDRAIL_ID = os.getenv("GUARDRAIL_ID")
GUARDRAIL_VERSION = os.getenv("GUARDRAIL_VERSION")


def load_model() -> BedrockModel:
    """Get Bedrock model client using IAM credentials and Bedrock Guardrails."""
    model_kwargs = {
        "model_id": "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
    }
    if GUARDRAIL_ID and GUARDRAIL_VERSION:
        model_kwargs.update(
            {
                "guardrail_id": GUARDRAIL_ID,
                "guardrail_version": GUARDRAIL_VERSION,
                "guardrail_trace": "enabled",
            }
        )
    return BedrockModel(**model_kwargs)
