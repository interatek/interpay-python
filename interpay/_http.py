"""Transporte HTTP con la librería estándar (urllib)."""

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from .errors import APIConnectionError, APIError

VERSION = "0.1.0"
_RETRYABLE = (429, 500, 502, 503, 504)

# (método, url, encabezados, cuerpo, timeout) -> (estado, encabezados en minúsculas, cuerpo)
Transport = Callable[[str, str, Dict[str, str], Optional[bytes], float], Tuple[int, Dict[str, str], bytes]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def urllib_transport(method: str, url: str, headers: Dict[str, str], body: Optional[bytes], timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _opener.open(req, timeout=timeout) as res:
            return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""
    except (urllib.error.URLError, OSError) as e:
        host = urllib.parse.urlsplit(url).hostname or ""
        raise APIConnectionError("No se pudo conectar con Inter-Pay (%s): %s" % (host, getattr(e, "reason", e))) from e


def new_idempotency_key() -> str:
    return str(uuid.uuid4())


class Requestor:
    """Solicitudes JSON con reintentos (red, 429 y 5xx). Las escrituras usan
    la misma llave de idempotencia en cada intento: un reintento nunca crea un
    cobro duplicado."""

    def __init__(self, api_key: str, base_url: str, timeout: float, max_retries: int,
                 transport: Transport, sleep: Callable[[float], None]) -> None:
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._retries = max_retries
        self._transport = transport
        self._sleep = sleep

    def request(self, method: str, path: str, body: Optional[Mapping[str, Any]] = None,
                query: Optional[Mapping[str, Any]] = None, idempotency_key: Optional[str] = None,
                raw: Optional[bytes] = None, content_type: Optional[str] = None) -> Dict[str, Any]:
        """``raw`` + ``content_type`` envían bytes tal cual (por ejemplo, un logo) en vez de JSON."""
        url = self._base + path
        q = {k: v for k, v in (query or {}).items() if v is not None and v != ""}
        if q:
            url += "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
        headers = {
            "Authorization": "Bearer " + self._key,
            "Accept": "application/json",
            "User-Agent": "interpay-python/" + VERSION,
        }
        data = None
        if raw is not None:
            headers["Content-Type"] = content_type or "application/octet-stream"
            data = bytes(raw)
        elif body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(dict(body), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key

        last: Optional[Exception] = None
        for attempt in range(self._retries + 1):
            if attempt > 0:
                self._sleep(min(8.0, 0.3 * 2 ** (attempt - 1)) * (0.75 + random.random() / 2))
            try:
                status, rh, raw = self._transport(method, url, headers, data, self._timeout)
            except APIConnectionError as e:
                last = e
                continue
            parsed: Any = None
            readable = True
            if raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                    readable = isinstance(parsed, dict)
                except ValueError:
                    readable = False
            request_id = rh.get("request-id")
            if request_id is None and isinstance(parsed, dict) and isinstance(parsed.get("request_id"), str):
                request_id = parsed["request_id"]
            if 200 <= status < 300:
                if not readable:
                    # Nunca devolver un resultado vacío en silencio.
                    raise APIError("Respuesta ilegible de Inter-Pay (%d)" % status, status, "api_error", "invalid_response", None, request_id)
                return parsed or {}
            err = parsed.get("error") if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict) else {}
            exc = APIError(
                err.get("message") if isinstance(err.get("message"), str) else "Respuesta inesperada (%d)" % status,
                status,
                err.get("type") if isinstance(err.get("type"), str) else "api_error",
                err.get("code") if isinstance(err.get("code"), str) else "unexpected_response",
                err.get("param") or None,
                request_id,
            )
            if status not in _RETRYABLE or attempt == self._retries:
                raise exc
            last = exc
            try:
                ra = int(rh.get("retry-after", "0"))
            except ValueError:
                ra = 0
            if 0 < ra <= 30:
                self._sleep(float(ra))
        raise last or APIConnectionError("No se pudo conectar con Inter-Pay")


def default_sleep(seconds: float) -> None:
    time.sleep(seconds)
