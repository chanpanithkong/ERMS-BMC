from datetime import datetime, timezone
import hashlib
import hmac
from pathlib import Path
from urllib.parse import quote
import httpx

from app.core.config import get_settings

BUCKET = "erms-uploads"
REGION = "us-east-1"


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _s3_headers(method: str, host: str, path: str, payload: bytes, access_key: str, secret_key: str, content_type: str = "") -> dict[str, str]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers_map = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    if content_type:
        headers_map["content-type"] = content_type
    signed_keys = sorted(headers_map.keys())
    canonical_headers = "".join(f"{k}:{headers_map[k]}\n" for k in signed_keys)
    signed_headers = ";".join(signed_keys)

    canonical_req = f"{method}\n{path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    scope = f"{date_stamp}/{REGION}/s3/aws4_request"
    str_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canonical_req.encode('utf-8')).hexdigest()}"

    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, REGION)
    k_svc = _sign(k_region, "s3")
    k_sign = _sign(k_svc, "aws4_request")
    sig = hmac.new(k_sign, str_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers_map["Authorization"] = f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={sig}"
    return headers_map


async def store_object(object_key: str, data: bytes, content_type: str) -> str:
    """Upload bytes to MinIO via AWS SigV4 if configured, falling back to local disk."""
    s = get_settings()
    if s.MINIO_ENDPOINT and s.MINIO_ACCESS_KEY and s.MINIO_SECRET_KEY:
        scheme = "https" if s.MINIO_ENDPOINT.startswith("https://") else "http"
        host = s.MINIO_ENDPOINT.replace("http://", "").replace("https://", "").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                bucket_hdrs = _s3_headers("PUT", host, f"/{BUCKET}", b"", s.MINIO_ACCESS_KEY, s.MINIO_SECRET_KEY)
                await client.put(f"{scheme}://{host}/{BUCKET}", headers=bucket_hdrs)
                put_hdrs = _s3_headers("PUT", host, f"/{BUCKET}/{object_key}", data, s.MINIO_ACCESS_KEY, s.MINIO_SECRET_KEY, content_type)
                resp = await client.put(f"{scheme}://{host}/{BUCKET}/{object_key}", content=data, headers=put_hdrs)
                if resp.status_code in (200, 201, 204):
                    return "MINIO"
        except Exception:
            pass

    root = Path(s.UPLOAD_DIR)
    target = root / object_key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return "LOCAL"


async def load_object(object_key: str, storage_backend: str) -> bytes | None:
    s = get_settings()
    if storage_backend == "MINIO" and s.MINIO_ENDPOINT and s.MINIO_ACCESS_KEY and s.MINIO_SECRET_KEY:
        scheme = "https" if s.MINIO_ENDPOINT.startswith("https://") else "http"
        host = s.MINIO_ENDPOINT.replace("http://", "").replace("https://", "").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                hdrs = _s3_headers("GET", host, f"/{BUCKET}/{object_key}", b"", s.MINIO_ACCESS_KEY, s.MINIO_SECRET_KEY)
                resp = await client.get(f"{scheme}://{host}/{BUCKET}/{object_key}", headers=hdrs)
                if resp.status_code == 200:
                    return resp.content
        except Exception:
            pass

    path = Path(s.UPLOAD_DIR) / object_key
    if path.exists():
        return path.read_bytes()
    return None


def generate_presigned_url(object_key: str, expires_seconds: int = 900) -> str | None:
    """SEC-005: Generate a 15-minute AWS SigV4 presigned GET URL for MinIO/S3 objects."""
    s = get_settings()
    if not (s.MINIO_ENDPOINT and s.MINIO_ACCESS_KEY and s.MINIO_SECRET_KEY):
        return None
    scheme = "https" if s.MINIO_ENDPOINT.startswith("https://") else "http"
    host = s.MINIO_ENDPOINT.replace("http://", "").replace("https://", "").rstrip("/")
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    scope = f"{date_stamp}/{REGION}/s3/aws4_request"
    canonical_uri = f"/{BUCKET}/{object_key.lstrip('/')}"
    credential = f"{s.MINIO_ACCESS_KEY}/{scope}"
    query_params = [
        ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
        ("X-Amz-Credential", credential),
        ("X-Amz-Date", amz_date),
        ("X-Amz-Expires", str(expires_seconds)),
        ("X-Amz-SignedHeaders", "host"),
    ]
    canonical_qs = "&".join(f"{k}={quote(v, safe='')}" for k, v in sorted(query_params))
    canonical_headers = f"host:{host}\n"
    canonical_req = f"GET\n{canonical_uri}\n{canonical_qs}\n{canonical_headers}\nhost\nUNSIGNED-PAYLOAD"
    str_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canonical_req.encode('utf-8')).hexdigest()}"

    k_date = _sign(("AWS4" + s.MINIO_SECRET_KEY).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, REGION)
    k_svc = _sign(k_region, "s3")
    k_sign = _sign(k_svc, "aws4_request")
    sig = hmac.new(k_sign, str_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{scheme}://{host}{canonical_uri}?{canonical_qs}&X-Amz-Signature={sig}"
