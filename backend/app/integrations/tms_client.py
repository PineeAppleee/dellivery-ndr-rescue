from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Any
from urllib.parse import quote

import httpx

from app.domain.rules import is_valid_awb, is_valid_pincode_format
from app.domain.types import RequestPriority
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.security import hash_secret

logger = logging.getLogger(__name__)
_WRITE_ENDPOINT_RE = re.compile(
    r"^/v1/shipments/[A-Za-z0-9_-]{1,64}/(?:reattempt|address|payment-mode|rto|opt-out)$"
)


class TmsError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retry_after = retry_after


class TmsPermanentError(TmsError):
    """4xx validation/domain error that should not be retried blindly."""


class TmsRetryableError(TmsError):
    """Transient error on a read call."""


class TmsAmbiguousWriteError(TmsError):
    """Write outcome is unknown; must retry with the SAME idempotency key."""


def _parse_retry_after(header: str | None) -> float:
    if not header:
        return 2.0
    try:
        return max(0.5, min(float(header), 60.0))
    except ValueError:
        return 2.0


def _extract_error(resp: httpx.Response) -> tuple[str | None, str]:
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            return err.get("code"), str(err.get("message", resp.text))
        return None, str(body)
    except Exception:
        return None, resp.text[:300]


class TmsClient:
    def __init__(
        self,
        base_url: str,
        limiter: KeyedPriorityRateLimiter,
        *,
        timeout_seconds: float = 15.0,
        max_retries: int = 4,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        api_key: str,
        *,
        priority: int,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        is_write = method.upper() != "GET"
        key_hash = hash_secret(api_key)
        headers = {"Authorization": f"Bearer {api_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        last_status: int | None = None
        last_code: str | None = None

        for attempt in range(1, self.max_retries + 1):
            await self.limiter.acquire(key_hash, priority=priority)
            try:
                resp = await self._client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    params=params,
                    timeout=self.timeout_seconds,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                logger.warning(
                    "tms_transport_error method=%s path=%s attempt=%s err=%s",
                    method,
                    path,
                    attempt,
                    type(exc).__name__,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(
                        min(8.0, 0.4 * (2 ** (attempt - 1)) + random.uniform(0, 0.3))
                    )
                    continue
                if is_write:
                    raise TmsAmbiguousWriteError(
                        f"Write outcome unknown after {attempt} attempts ({type(exc).__name__})",
                        status_code=None,
                    ) from exc
                raise TmsRetryableError(
                    f"TMS transport error: {type(exc).__name__}", status_code=None
                ) from exc

            last_status = resp.status_code
            if 200 <= resp.status_code < 300:
                return resp.json() if resp.content else {}

            code, msg = _extract_error(resp)
            last_code = code

            if resp.status_code == 429:
                retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                self.limiter.penalize(key_hash, retry_after)
                logger.warning(
                    "tms_rate_limited method=%s path=%s retry_after=%.1f attempt=%s",
                    method,
                    path,
                    retry_after,
                    attempt,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(retry_after + random.uniform(0, 0.25))
                    continue
                exc_cls = TmsAmbiguousWriteError if is_write else TmsRetryableError
                raise exc_cls(
                    f"TMS 429 rate limited: {msg}",
                    status_code=429,
                    code=code,
                    retry_after=retry_after,
                )

            if resp.status_code >= 500:
                logger.warning(
                    "tms_server_error method=%s path=%s status=%s attempt=%s",
                    method,
                    path,
                    resp.status_code,
                    attempt,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(
                        min(8.0, 0.4 * (2 ** (attempt - 1)) + random.uniform(0, 0.3))
                    )
                    continue
                exc_cls = TmsAmbiguousWriteError if is_write else TmsRetryableError
                raise exc_cls(
                    f"TMS {resp.status_code}: {msg}",
                    status_code=resp.status_code,
                    code=code,
                )

            raise TmsPermanentError(
                f"TMS {resp.status_code}: {msg}",
                status_code=resp.status_code,
                code=code,
            )

        exc_cls = TmsAmbiguousWriteError if is_write else TmsRetryableError
        raise exc_cls(
            f"TMS call failed after retries: {last_exc or last_status}",
            status_code=last_status,
            code=last_code,
        )

    async def list_ndrs(
        self,
        api_key: str,
        *,
        status: str = "open",
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/v1/ndr",
            api_key,
            priority=RequestPriority.POLL,
            params={"status": status, "page": page, "per_page": per_page},
        )

    async def get_ndr_by_awb(self, api_key: str, awb: str) -> dict[str, Any] | None:
        resp = await self._request(
            "GET",
            "/v1/ndr",
            api_key,
            priority=RequestPriority.CHAT,
            params={"awb": awb},
        )
        data = resp.get("data") or []
        return data[0] if data else None

    async def get_shipment(self, api_key: str, awb: str) -> dict[str, Any]:
        clean_awb = (awb or "").strip()
        if not is_valid_awb(clean_awb):
            raise ValueError("Invalid AWB format")
        return await self._request(
            "GET",
            f"/v1/shipments/{quote(clean_awb, safe='')}",
            api_key,
            priority=RequestPriority.CHAT,
        )

    async def check_pincode(self, api_key: str, pincode: str) -> dict[str, Any]:
        clean_pin = (pincode or "").strip()
        if not is_valid_pincode_format(clean_pin):
            raise ValueError("Invalid pincode format")
        return await self._request(
            "GET",
            f"/v1/pincodes/{clean_pin}",
            api_key,
            priority=RequestPriority.CHAT,
        )

    async def execute_write(
        self,
        api_key: str,
        *,
        method: str,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not _WRITE_ENDPOINT_RE.match(endpoint or ""):
            raise ValueError("Invalid TMS write endpoint")
        return await self._request(
            method,
            endpoint,
            api_key,
            priority=RequestPriority.WRITE,
            json_body=payload,
            idempotency_key=idempotency_key,
        )

    async def register_webhook(self, api_key: str, url: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/webhooks",
            api_key,
            priority=RequestPriority.POLL,
            json_body={"url": url},
        )
