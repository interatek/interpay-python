"""Verificación de webhooks.

Encabezado: InterPay-Signature: t=<unix>,v1=<hex(HMAC-SHA256(secreto, "<t>.<cuerpo>"))>
"""

import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Optional, Sequence, Union

from .errors import SignatureError

SIGNATURE_HEADER = "InterPay-Signature"
DEFAULT_TOLERANCE = 300

_TS = re.compile(r"^\d{1,12}$")


def construct_event(
    payload: Union[bytes, str],
    signature_header: Optional[str],
    secrets: Union[str, Sequence[str]],
    tolerance: int = DEFAULT_TOLERANCE,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Verifica la firma y devuelve el evento.

    Usa el cuerpo CRUDO tal como llegó: ``request.body`` en Django,
    ``request.get_data()`` en Flask, ``await request.body()`` en FastAPI.
    Durante una rotación, pasa los dos secretos: ``[nuevo, anterior]``.
    """
    if isinstance(secrets, str):
        secrets = [secrets]
    keys = [s for s in secrets if isinstance(s, str) and s]
    if not keys:
        raise SignatureError("No hay secreto de firma configurado")
    if not signature_header or not signature_header.strip():
        raise SignatureError("Falta el encabezado " + SIGNATURE_HEADER)
    body = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)

    ts = 0
    sigs = []
    for part in signature_header.split(","):
        kv = part.strip().split("=", 1)
        if len(kv) != 2:
            raise SignatureError("Encabezado de firma mal formado")
        k, v = kv
        if k == "t":
            if not _TS.match(v):
                raise SignatureError("Encabezado de firma mal formado")
            ts = int(v)
        elif k == "v1":
            sigs.append(v)
    if ts <= 0 or not sigs:
        raise SignatureError("Encabezado de firma mal formado")
    current = int(time.time()) if now is None else now
    if abs(current - ts) > tolerance:
        raise SignatureError("La firma está fuera de la tolerancia de tiempo")

    signed = str(ts).encode("ascii") + b"." + body
    ok = False
    for key in keys:
        expected = hmac.new(key.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        # Acepta cualquiera de las firmas v1 (durante la rotación llegan dos).
        for s in sigs:
            if hmac.compare_digest(expected, s):
                ok = True
    if not ok:
        raise SignatureError("La firma no coincide")
    try:
        event = json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise SignatureError("El cuerpo del webhook no es JSON válido") from e
    if not isinstance(event, dict):
        raise SignatureError("El cuerpo del webhook no es un objeto JSON")
    return event


def sign(payload: Union[bytes, str], secret: str, timestamp: Optional[int] = None) -> str:
    """Encabezado de firma para un cuerpo dado (para probar tu endpoint)."""
    body = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
    ts = int(time.time()) if timestamp is None else timestamp
    mac = hmac.new(secret.encode("utf-8"), str(ts).encode("ascii") + b"." + body, hashlib.sha256).hexdigest()
    return "t=%d,v1=%s" % (ts, mac)
