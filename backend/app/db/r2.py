"""Minimal Cloudflare R2 object listing and deletion (S3 API, SigV4).

DuckDB reads and writes the lake through its R2 secret but cannot delete objects, which the
30-day Bronze retention and the blocklist purge need. This signs list and delete requests with
the same credentials from ``Settings``; the keys are never logged.
"""

import hashlib
import hmac
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx

from app.config import Settings

REGION = "auto"
SERVICE = "s3"
NAMESPACE = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


class R2Client:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None):
        self.bucket = settings.r2_bucket
        self.key_id = settings.r2_access_key_id.get_secret_value()
        self._secret = settings.r2_secret_access_key.get_secret_value()
        endpoint = str(
            settings.r2_endpoint_url or f"https://{settings.r2_account_id}.r2.cloudflarestorage.com"
        )
        self.base = endpoint.rstrip("/")
        self.host = urlsplit(self.base).netloc
        self.client = httpx.Client(timeout=30, transport=transport, trust_env=False)

    def close(self) -> None:
        self.client.close()

    def _request(self, method: str, key: str = "", params: dict[str, str] | None = None):
        path = quote(f"/{self.bucket}/{key}" if key else f"/{self.bucket}", safe="/~")
        query = "&".join(
            f"{quote(name, safe='~')}={quote(value, safe='~')}"
            for name, value in sorted((params or {}).items())
        )
        now = datetime.now(UTC)
        stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        payload = hashlib.sha256(b"").hexdigest()
        headers = {"host": self.host, "x-amz-content-sha256": payload, "x-amz-date": stamp}
        signed = ";".join(headers)
        canonical = "\n".join((
            method, path, query,
            "".join(f"{name}:{value}\n" for name, value in headers.items()), signed, payload,
        ))
        scope = f"{day}/{REGION}/{SERVICE}/aws4_request"
        to_sign = "\n".join((
            "AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest(),
        ))
        signing = _hmac(
            _hmac(_hmac(_hmac(f"AWS4{self._secret}".encode(), day), REGION), SERVICE),
            "aws4_request",
        )
        signature = hmac.new(signing, to_sign.encode(), hashlib.sha256).hexdigest()
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, "
            f"SignedHeaders={signed}, Signature={signature}"
        )
        response = self.client.request(
            method, f"{self.base}{path}" + (f"?{query}" if query else ""), headers=headers
        )
        response.raise_for_status()
        return response

    def list(self, prefix: str) -> list[str]:
        keys, token = [], None
        while True:
            params = {"list-type": "2", "prefix": prefix}
            if token:
                params["continuation-token"] = token
            root = ET.fromstring(self._request("GET", params=params).content)
            keys += [node.findtext(f"{NAMESPACE}Key") for node in root.iter(f"{NAMESPACE}Contents")]
            if root.findtext(f"{NAMESPACE}IsTruncated") != "true":
                return keys
            token = root.findtext(f"{NAMESPACE}NextContinuationToken")

    def delete(self, key: str) -> None:
        self._request("DELETE", key)
