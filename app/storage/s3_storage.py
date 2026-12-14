from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import BinaryIO
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoConnectionError

from app.core.config import Settings
from app.storage.types import ObjectInfo, PresignedDownload, PresignedUpload

# MinIO could not be reached: refused or timed-out connection, or one closed mid-request.
STORAGE_UNREACHABLE_ERRORS = (BotoConnectionError, HTTPClientError)

# Without these, an unreachable host holds the request for a minute per attempt, and
# boto3 makes up to five attempts.
CONNECT_TIMEOUT_SECONDS = 3
READ_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 2


class S3ObjectStorage:
    """MinIO through the S3 API.

    The host is part of an S3 signature, so there are two clients: the internal one talks to
    MinIO from the API, the public one only signs URLs for the host the browser reaches.
    Signing is done locally, so the public client never makes a request.
    """

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket
        self._upload_expires = settings.upload_url_expires_seconds
        self._download_expires = settings.download_url_expires_seconds
        self._internal = _create_client(settings, str(settings.s3_internal_endpoint))
        self._public = _create_client(settings, str(settings.s3_public_endpoint))

    def check_available(self) -> None:
        self._internal.head_bucket(Bucket=self._bucket)

    def presign_upload(
        self, key: str, *, size_bytes: int, content_type: str
    ) -> PresignedUpload:
        post = self._public.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", size_bytes, size_bytes],
            ],
            ExpiresIn=self._upload_expires,
        )
        return PresignedUpload(
            url=post["url"],
            fields=post["fields"],
            expires_at=datetime.now(UTC) + timedelta(seconds=self._upload_expires),
        )

    def presign_download(
        self,
        key: str,
        *,
        filename: str,
        inline: bool = False,
        content_type: str | None = None,
    ) -> PresignedDownload:
        disposition = "inline" if inline else "attachment"
        params = {
            "Bucket": self._bucket,
            "Key": key,
            # filename* keeps non-ASCII names (RFC 6266).
            "ResponseContentDisposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
        }
        if content_type is not None:
            params["ResponseContentType"] = content_type
        url = self._public.generate_presigned_url(
            "get_object", Params=params, ExpiresIn=self._download_expires
        )
        return PresignedDownload(
            url=url,
            expires_at=datetime.now(UTC) + timedelta(seconds=self._download_expires),
            inline=inline,
        )

    def upload(self, key: str, content: BinaryIO, *, content_type: str) -> None:
        # upload_fileobj streams the file and switches to a multipart upload for large
        # files, so the whole file is never held in memory.
        self._internal.upload_fileobj(
            content, self._bucket, key, ExtraArgs={"ContentType": content_type}
        )

    def stat(self, key: str) -> ObjectInfo | None:
        try:
            head = self._internal.head_object(Bucket=self._bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in ("404", "NoSuchKey"):
                return None
            raise
        return ObjectInfo(
            size_bytes=head["ContentLength"], content_type=head.get("ContentType")
        )

    def read_start(self, key: str, length: int) -> bytes:
        response = self._internal.get_object(Bucket=self._bucket, Key=key)
        with closing(response["Body"]) as body:
            return body.read(length)

    def iter_chunks(self, key: str, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
        response = self._internal.get_object(Bucket=self._bucket, Key=key)
        with closing(response["Body"]) as body:
            yield from body.iter_chunks(chunk_size)

    def copy(self, source_key: str, target_key: str) -> None:
        self._internal.copy_object(
            Bucket=self._bucket,
            Key=target_key,
            CopySource={"Bucket": self._bucket, "Key": source_key},
        )

    def delete(self, key: str) -> None:
        self._internal.delete_object(Bucket=self._bucket, Key=key)

    def delete_many(self, keys: Sequence[str]) -> None:
        # One request per 1000 keys, the most S3 accepts at once. Quiet: only the keys
        # that could not be deleted come back.
        for start in range(0, len(keys), 1000):
            batch = keys[start : start + 1000]
            response = self._internal.delete_objects(
                Bucket=self._bucket,
                Delete={"Objects": [{"Key": key} for key in batch], "Quiet": True},
            )
            if response.get("Errors"):
                failed = ", ".join(error["Key"] for error in response["Errors"])
                raise RuntimeError(f"MinIO could not delete: {failed}")


def _create_client(settings: Settings, endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint.rstrip("/"),
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            # MinIO serves buckets as a path (host/bucket/key), not as a subdomain.
            s3={"addressing_style": "path"},
            # Only add checksums when S3 requires them; MinIO may not know the newer ones.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            read_timeout=READ_TIMEOUT_SECONDS,
            retries={"mode": "standard", "max_attempts": MAX_ATTEMPTS},
        ),
    )
