"""Private Cloudflare R2 object storage using its S3-compatible API."""
from __future__ import annotations

import os
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv()


class ObjectStorageError(RuntimeError):
    """Raised when an R2 operation fails."""


class ObjectStorageConfigurationError(ObjectStorageError):
    """Raised when R2 credentials or bucket configuration are missing."""


def _required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ObjectStorageConfigurationError(
            f"{name} is required for Cloudflare R2 document storage."
        )
    return value


@lru_cache(maxsize=1)
def get_r2_client():
    account_id = _required_env("R2_ACCOUNT_ID")
    access_key_id = _required_env("R2_ACCESS_KEY_ID")
    secret_access_key = _required_env("R2_SECRET_ACCESS_KEY")
    endpoint_url = os.getenv(
        "R2_ENDPOINT_URL", f"https://{account_id}.r2.cloudflarestorage.com"
    ).strip()
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
    )


def get_bucket_name() -> str:
    return _required_env("R2_BUCKET_NAME")


def upload_object(key: str, contents: bytes, content_type: str, checksum_sha256: str) -> None:
    try:
        get_r2_client().put_object(
            Bucket=get_bucket_name(),
            Key=key,
            Body=contents,
            ContentLength=len(contents),
            ContentType=content_type or "application/octet-stream",
            Metadata={"sha256": checksum_sha256},
        )
    except (BotoCoreError, ClientError) as exc:
        raise ObjectStorageError("Could not upload the document to Cloudflare R2.") from exc


def download_object(key: str) -> tuple[bytes, str]:
    try:
        response = get_r2_client().get_object(Bucket=get_bucket_name(), Key=key)
        body = response["Body"]
        try:
            contents = body.read()
        finally:
            body.close()
        return contents, response.get("ContentType", "application/octet-stream")
    except (BotoCoreError, ClientError, KeyError) as exc:
        raise ObjectStorageError("Could not download the document from Cloudflare R2.") from exc


def delete_object(key: str) -> None:
    try:
        get_r2_client().delete_object(Bucket=get_bucket_name(), Key=key)
    except (BotoCoreError, ClientError) as exc:
        raise ObjectStorageError("Could not delete the document from Cloudflare R2.") from exc


def check_r2_configuration() -> dict[str, str]:
    """Validate all required R2 settings without making a network request."""
    account_id = _required_env("R2_ACCOUNT_ID")
    _required_env("R2_ACCESS_KEY_ID")
    _required_env("R2_SECRET_ACCESS_KEY")
    bucket = get_bucket_name()
    endpoint = os.getenv(
        "R2_ENDPOINT_URL", f"https://{account_id}.r2.cloudflarestorage.com"
    ).strip()
    if not endpoint.startswith("https://"):
        raise ObjectStorageConfigurationError("R2_ENDPOINT_URL must use HTTPS.")
    return {"bucket": bucket, "endpoint": endpoint}
