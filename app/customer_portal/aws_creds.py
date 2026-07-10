"""AWS IAM credential checks for the portal (separate from Cognito JWT)."""

from __future__ import annotations

import os

import boto3
from botocore.exceptions import ClientError, NoCredentialsError


def _aws_session():
    """Build a boto3 session that prefers ~/.aws/credentials over stale env vars.

    Cursor/IDE shells often export expired ``AWS_SESSION_TOKEN`` values that
    override the fresh tokens written by ``aws-mfa`` into the credentials file.
    """
    profile = os.environ.get("AWS_PROFILE", "default")
    # Drop exported session creds so the shared credentials file wins.
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ.pop(key, None)
    return boto3.Session(profile_name=profile)


def check_aws_credentials(region: str) -> tuple[bool, str]:
    """Return whether local AWS creds can call STS (SigV4 inbound invoke)."""
    try:
        _aws_session().client("sts").get_caller_identity()
        return True, ""
    except NoCredentialsError:
        return False, (
            "No AWS credentials found. Run `aws-mfa` (or `aws configure`) in this "
            "terminal, then restart Streamlit."
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        if code in ("ExpiredToken", "InvalidClientTokenId") or (
            "security token included in the request is expired" in msg
        ):
            return False, (
                "Your **AWS IAM session token** has expired (this is not your "
                "Cognito login). Run `aws-mfa` in the terminal, then restart "
                "Streamlit with `streamlit run app.py`."
            )
        return False, f"AWS credential check failed: {code}: {msg}"
    except Exception as exc:  # noqa: BLE001
        return False, f"AWS credential check failed: {exc}"


def format_invoke_error(exc: Exception) -> str:
    """Turn boto3/botocore errors into actionable portal messages."""
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        if code in ("ExpiredToken", "AccessDeniedException") and "expired" in msg.lower():
            return (
                "Could not reach the assistant because your **AWS IAM session** "
                "expired (SigV4 inbound auth). This is separate from your Cognito "
                "login.\n\n"
                "**Fix:** run `aws-mfa` in PowerShell, then stop and restart "
                "Streamlit (`Ctrl+C`, then `streamlit run app.py`)."
            )
    text = str(exc)
    if "security token included in the request is expired" in text:
        return (
            "Could not reach the assistant because your **AWS IAM session** "
            "expired. Run `aws-mfa`, then restart Streamlit."
        )
    return f"Sorry — I couldn't reach the assistant. ({exc})"
