"""Create-only upload of a page (ported from eggd_publish_html)."""

from .aws import aws_error_code
from .errors import OverwriteRefused, UploadError

CONTENT_TYPE = "text/html; charset=utf-8"


def upload(s3_client, body: bytes, bucket: str, key: str, cache_control: str) -> None:
    """Upload ``body`` to ``s3://<bucket>/<key>`` unless an object with that key exists.

    Send one ``PutObject`` with ``If-None-Match: *``, ``Content-Type: text/html;
    charset=utf-8`` and ``cache_control``. Raise :class:`OverwriteRefused` if the key exists (or
    a concurrent write to it wins), and :class:`UploadError` for any other failure; its message has
    only the summary from :func:`aws_error_code`, never the AWS message.
    """
    try:
        s3_client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=CONTENT_TYPE,
                             CacheControl=cache_control, IfNoneMatch="*")
    except Exception as err:  # noqa: BLE001 - botocore raises several unrelated classes; only the code is used
        code = (getattr(err, "response", None) or {}).get("Error", {}).get("Code", "")
        if code in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise OverwriteRefused(f"s3://{bucket}/{key} already exists; refusing to overwrite it") from err
        raise UploadError(f"s3:PutObject to s3://{bucket}/{key} failed: {aws_error_code(err)}") from err
