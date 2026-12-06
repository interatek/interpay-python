"""Cliente de la API de Inter-Pay para comercios."""

import os
import re
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence

from ._http import Requestor, Transport, default_sleep, new_idempotency_key, urllib_transport
from urllib.parse import quote

DEFAULT_BASE_URL = "https://api.interpay.interatek.com"
_KEY = re.compile(r"^ip_(live|test)_[A-Za-z0-9_]+$")

Obj = Dict[str, Any]


def _q(id: str) -> str:
    return quote(id, safe="")


class PaymentIntents:
    """Cobros: /v1/payment_intents."""

    def __init__(self, r: Requestor) -> None:
        self._r = r

    def create(self, amount: int, *, currency: str = "VES", description: Optional[str] = None,
               merchant_reference: Optional[str] = None, metadata: Optional[Mapping[str, str]] = None,
               expires_in: Optional[int] = None, collection_account: Optional[str] = None,
               checkout_point: Optional[str] = None, return_url: Optional[str] = None,
               collection_account_external_id: Optional[str] = None,
               idempotency_key: Optional[str] = None) -> Obj:
        """Crea un cobro; la respuesta trae ``checkout_url`` para el cliente.

        ``amount`` va en céntimos de ``currency`` (USD se convierte a la tasa
        BCV). Pasa una ``idempotency_key`` propia (por ejemplo "pedido-1042")
        para que un reintento de tu lado tampoco duplique el cobro.

        ``collection_account_external_id`` cobra a la cuenta activa con tu
        ``external_id`` del vendedor, en vez de ``collection_account`` (no
        pases ambos). Si no hay ninguna, ``APIError`` 404 ``resource_missing``.
        """
        body: Dict[str, Any] = {"amount": amount, "currency": currency}
        for k, v in (("description", description), ("merchant_reference", merchant_reference),
                     ("metadata", dict(metadata) if metadata is not None else None), ("expires_in", expires_in),
                     ("collection_account", collection_account), ("checkout_point", checkout_point),
                     ("return_url", return_url), ("collection_account_external_id", collection_account_external_id)):
            if v is not None:
                body[k] = v
        return self._r.request("POST", "/v1/payment_intents", body, idempotency_key=idempotency_key or new_idempotency_key())

    def retrieve(self, id: str) -> Obj:
        return self._r.request("GET", "/v1/payment_intents/" + _q(id))

    def list(self, *, limit: Optional[int] = None, starting_after: Optional[str] = None, status: Optional[str] = None) -> Obj:
        """Una página: ``{"data": [...], "has_more": bool}``, del más reciente al más antiguo."""
        return self._r.request("GET", "/v1/payment_intents", query={"limit": limit, "starting_after": starting_after, "status": status})

    def all(self, *, limit: Optional[int] = None, status: Optional[str] = None) -> Iterator[Obj]:
        """Recorre todas las páginas."""
        after: Optional[str] = None
        while True:
            page = self.list(limit=limit, starting_after=after, status=status)
            data = page.get("data") or []
            for pi in data:
                yield pi
            if not page.get("has_more") or not data:
                return
            after = data[-1]["id"]

    def cancel(self, id: str) -> Obj:
        return self._r.request("POST", "/v1/payment_intents/" + _q(id) + "/cancel")

    def confirm(self, id: str, reason: str, reference: Optional[str] = None) -> Obj:
        """Confirmación manual (el comercio verificó el pago en su banco). Queda en la bitácora."""
        body: Dict[str, Any] = {"reason": reason}
        if reference is not None:
            body["reference"] = reference
        return self._r.request("POST", "/v1/payment_intents/" + _q(id) + "/confirm", body)

    def simulate_transfer(self, id: str) -> Obj:
        """Solo modo prueba (ip_test_…): el banco simulado recibe una transferencia por el monto
        exacto del cobro, que se confirma sin referencia, como en producción con la validación
        del banco del comercio. Con una llave de producción responde test_mode_only."""
        return self._r.request("POST", "/v1/payment_intents/" + _q(id) + "/simulate_transfer")


class CheckoutPoints:
    """Cajas (QR/NFC fijo). Se administran desde el panel."""

    def __init__(self, r: Requestor) -> None:
        self._r = r

    def list(self) -> List[Obj]:
        return self._r.request("GET", "/v1/checkout_points").get("data") or []


LOGO_TYPES = ("image/png", "image/jpeg", "image/gif")
LOGO_MAX_BYTES = 2 * 1024 * 1024


def _sniff_logo(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


class CollectionAccounts:
    """Cuentas recaudadoras: a dónde llega el Pago Móvil de cada cobro. Un
    marketplace crea una por vendedor (con su ``external_id``) y cobra con
    ``collection_account`` o ``collection_account_external_id``.

    ``list`` funciona en todos los planes con API. ``create``, ``update``,
    ``upload_logo`` y ``remove_logo`` solo en los planes Plataformas y
    Corporativo (si no, ``APIError`` 403 ``plan_feature_unavailable``). Con una
    llave no se puede marcar ``is_default=True`` (403 ``forbidden``, param
    ``is_default``): la cuenta predeterminada se cambia desde el panel.
    """

    def __init__(self, r: Requestor) -> None:
        self._r = r

    def list(self, *, external_id: Optional[str] = None) -> List[Obj]:
        """Todas las cuentas, o solo la de ``external_id`` (0 o 1)."""
        return self._r.request("GET", "/v1/collection_accounts", query={"external_id": external_id}).get("data") or []

    def retrieve(self, id: str) -> Obj:
        return self._r.request("GET", "/v1/collection_accounts/" + _q(id))

    def retrieve_by_external_id(self, external_id: str) -> Optional[Obj]:
        """La cuenta con tu ``external_id``, o ``None`` si no existe."""
        if not external_id:
            # Vacío listaría todas las cuentas: nunca es un external_id válido.
            raise ValueError("Inter-Pay: external_id vacío")
        data = self.list(external_id=external_id)
        return data[0] if data else None

    def create(self, *, bank_code: str, phone: str, id_doc_type: str, id_doc_number: str,
               label: Optional[str] = None, is_default: Optional[bool] = None, holder_name: Optional[str] = None,
               display_name: Optional[str] = None, external_id: Optional[str] = None,
               metadata: Optional[Mapping[str, str]] = None, idempotency_key: Optional[str] = None) -> Obj:
        """Crea una cuenta. ``id_doc_type``: V o E (cédula de una persona
        natural), J o G (RIF de una empresa o ente público), P (pasaporte).

        ``external_id``: tu id del vendedor (1 a 64 caracteres de
        ``[A-Za-z0-9._:@-]``, único por comercio; si ya existe, ``APIError``
        409 ``external_id_exists``). ``metadata``: hasta 20 claves de texto.
        """
        body = {k: v for k, v in (("label", label), ("bank_code", bank_code), ("phone", phone),
                                  ("id_doc_type", id_doc_type), ("id_doc_number", id_doc_number),
                                  ("is_default", is_default), ("holder_name", holder_name),
                                  ("display_name", display_name), ("external_id", external_id),
                                  ("metadata", dict(metadata) if metadata is not None else None)) if v is not None}
        return self._r.request("POST", "/v1/collection_accounts", body,
                               idempotency_key=idempotency_key or new_idempotency_key())

    def update(self, id: str, *, label: Optional[str] = None, status: Optional[str] = None,
               is_default: Optional[bool] = None, holder_name: Optional[str] = None,
               display_name: Optional[str] = None, external_id: Optional[str] = None,
               metadata: Optional[Mapping[str, str]] = None) -> Obj:
        """Cambia solo los campos que pases. ``status``: "active" o "disabled".
        ``external_id=""`` lo borra; ``metadata`` reemplaza el objeto completo
        (``{}`` lo vacía)."""
        body = {k: v for k, v in (("label", label), ("status", status), ("is_default", is_default),
                                  ("holder_name", holder_name), ("display_name", display_name),
                                  ("external_id", external_id),
                                  ("metadata", dict(metadata) if metadata is not None else None)) if v is not None}
        return self._r.request("POST", "/v1/collection_accounts/" + _q(id), body)

    def upload_logo(self, id: str, file: Any, *, content_type: Optional[str] = None) -> Obj:
        """Sube el logo de la cuenta (PNG, JPEG o GIF, máximo 2 MB). Devuelve la
        cuenta completa, con ``logo`` (huella) y ``logo_url``.

        ``file``: los bytes, una ruta (``pathlib.Path``) o algo con ``read()``
        (un archivo abierto en "rb", el ``UploadedFile`` de Django o el
        ``FileStorage`` de Flask). El tipo se detecta por el contenido;
        ``content_type`` lo fija a mano.
        """
        if isinstance(file, os.PathLike):
            with open(file, "rb") as f:
                data: Any = f.read()
        elif hasattr(file, "read"):
            data = file.read()
        else:
            data = file
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Inter-Pay: el logo deben ser bytes, una ruta o un archivo abierto en modo binario")
        data = bytes(data)
        if not data:
            raise ValueError("Inter-Pay: el logo está vacío")
        if len(data) > LOGO_MAX_BYTES:
            raise ValueError("Inter-Pay: el logo pesa %d bytes; el máximo es 2 MB" % len(data))
        kind = content_type or _sniff_logo(data) or getattr(file, "content_type", None) or ""
        kind = str(kind).split(";")[0].strip().lower()
        if kind not in LOGO_TYPES:
            raise ValueError("Inter-Pay: el logo debe ser PNG, JPEG o GIF (recibido: %s)" % (kind or "desconocido"))
        return self._r.request("POST", "/v1/collection_accounts/" + _q(id) + "/logo", raw=data, content_type=kind)

    def remove_logo(self, id: str) -> Obj:
        return self._r.request("DELETE", "/v1/collection_accounts/" + _q(id) + "/logo")


class WebhookEndpoints:
    """Endpoints de webhooks."""

    def __init__(self, r: Requestor) -> None:
        self._r = r

    def create(self, url: str, enabled_events: Optional[Sequence[str]] = None) -> Obj:
        """El ``secret`` de la respuesta se muestra una sola vez."""
        body: Dict[str, Any] = {"url": url}
        if enabled_events is not None:
            body["enabled_events"] = list(enabled_events)
        return self._r.request("POST", "/v1/webhook_endpoints", body)

    def list(self) -> List[Obj]:
        return self._r.request("GET", "/v1/webhook_endpoints").get("data") or []

    def delete(self, id: str) -> Obj:
        return self._r.request("DELETE", "/v1/webhook_endpoints/" + _q(id))


class WebhookDeliveries:
    """Entregas de webhooks."""

    def __init__(self, r: Requestor) -> None:
        self._r = r

    def retry(self, id: str) -> Obj:
        return self._r.request("POST", "/v1/webhook_deliveries/" + _q(id) + "/retry")


class InterPay:
    """Cliente de Inter-Pay. Usa la llave secreta SOLO en tu servidor.

    >>> ip = InterPay(os.environ["INTERPAY_API_KEY"])
    >>> pi = ip.payment_intents.create(125000, description="Pedido 1042", idempotency_key="pedido-1042")
    >>> pi["checkout_url"]
    """

    def __init__(self, api_key: str, *, base_url: str = DEFAULT_BASE_URL, timeout: float = 20.0,
                 max_retries: int = 2, transport: Optional[Transport] = None,
                 sleep: Optional[Callable[[float], None]] = None) -> None:
        if not isinstance(api_key, str) or not _KEY.match(api_key):
            raise ValueError("Inter-Pay: la llave debe empezar con ip_live_ o ip_test_")
        self.livemode = api_key.startswith("ip_live_")
        r = Requestor(api_key, base_url, timeout, max_retries, transport or urllib_transport, sleep or default_sleep)
        self.payment_intents = PaymentIntents(r)
        self.checkout_points = CheckoutPoints(r)
        self.collection_accounts = CollectionAccounts(r)
        self.webhook_endpoints = WebhookEndpoints(r)
        self.webhook_deliveries = WebhookDeliveries(r)


def is_paid(status: str) -> bool:
    """Pagado por el banco o confirmado por el cajero."""
    return status in ("paid", "paid_manual")


def is_final(status: str) -> bool:
    """Ya no espera un pago (un pagado todavía puede pasar a reversed)."""
    return status in ("paid", "paid_manual", "expired", "canceled", "reversed")
