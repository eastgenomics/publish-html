# src/publish_html/uploader.py
from .aws import aws_error_code
from .errors import OverwriteRefused, UploadError

CONTENT_TYPE = "text/html; charset=utf-8"


def upload(s3_client, body: bytes, bucket: str, key: str, cache_control: str) -> None:
    """PutObject that never replaces an existing object (If-None-Match: *)."""
    try:
        s3_client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=CONTENT_TYPE,
                             CacheControl=cache_control, IfNoneMatch="*")
    except Exception as err:  # noqa: BLE001 - botocore raises several unrelated classes; only the code is used
        code = (getattr(err, "response", None) or {}).get("Error", {}).get("Code", "")
        if code in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise OverwriteRefused(f"s3://{bucket}/{key} already exists; refusing to overwrite it") from err
        raise UploadError(f"s3:PutObject to s3://{bucket}/{key} failed: {aws_error_code(err)}") from err
