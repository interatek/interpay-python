# Inter-Pay para Python

SDK oficial de Inter-Pay para el **servidor** de un comercio: cobros con Pago
Móvil desde Django, Flask, FastAPI o un script.

- **Python 3.9 o superior, sin dependencias:** solo usa la librería estándar.
- Reintenta ante errores de red, `429` y `5xx` con la **misma llave de
  idempotencia**: un reintento nunca crea un cobro duplicado.
- Verifica la firma de los webhooks, también durante una rotación del secreto.
- Administra las **cuentas recaudadoras** por API: un marketplace da de alta
  a sus vendedores y cobra a nombre de cada uno.

> **La llave secreta (`ip_live_…`, `ip_test_…`) va solo en tu servidor.**

## Instalación

```
pip install interpay
```

## Cobrar

```python
import os
import interpay

ip = interpay.InterPay(os.environ["INTERPAY_API_KEY"])

pi = ip.payment_intents.create(
    125000,                                   # céntimos: Bs. 1.250,00
    description="Pedido 1042",
    merchant_reference="1042",
    metadata={"pedido": "1042"},
    return_url="https://mitienda.com/pedido/1042",
    idempotency_key="pedido-1042",            # un pedido, un cobro
)
# redirige al cliente a pi["checkout_url"] (o muestra el enlace o un QR)
```

- **Precio en dólares:** `currency="USD"` con el monto en céntimos de dólar;
  se convierte a bolívares a la tasa del BCV.
- **Otras operaciones:**
  - `retrieve(id)`;
  - `list(status="paid", limit=50)`;
  - `all(...)`, un generador que recorre todas las páginas;
  - `cancel(id)`;
  - `confirm(id, "Verificado en el banco", "12345678")`: confirmación manual;
  - `simulate_transfer(id)`: solo modo prueba; el banco simulado recibe el pago por el monto exacto y el cobro se confirma sin referencia;
  - `ip.checkout_points.list()` y `ip.collection_accounts.list()`.

## Plataformas y marketplaces: una cuenta recaudadora por vendedor

Cada cobro se paga por Pago Móvil a una **cuenta recaudadora**. Un marketplace
crea una por vendedor y, en cada pedido, cobra con la cuenta de ese vendedor:
el dinero llega directo a él.

```python
# 1. Alta del vendedor (una vez), con tu propio id del vendedor.
cuenta = ip.collection_accounts.create(
    label="Vendedor 1042",
    bank_code="0102",                 # banco del vendedor
    phone="04141234567",              # su teléfono de Pago Móvil
    id_doc_type="V",                  # V o E: cédula; J o G: RIF; P: pasaporte
    id_doc_number="12345678",
    holder_name="María Pérez",        # titular, como aparece en el banco
    display_name="Tienda de María",   # lo que ve el cliente al pagar
    external_id="seller-1042",        # tu id del vendedor
    metadata={"plan": "gold"},        # opcional: texto → texto
    idempotency_key="vendedor-1042",
)
with open("logo.png", "rb") as f:
    ip.collection_accounts.upload_logo(cuenta["id"], f)

# 2. Un cobro por pedido, a la cuenta del vendedor: con tu id, sin guardar el acc_….
pi = ip.payment_intents.create(
    45000,
    description="Pedido 9001 · Tienda de María",
    collection_account_external_id="seller-1042",
    merchant_reference="9001",
    metadata={"vendedor": "1042", "pedido": "9001"},
    idempotency_key="pedido-9001",
)

# 3. Buscar la cuenta por tu id (None si no existe).
del_vendedor = ip.collection_accounts.retrieve_by_external_id("seller-1042")
```

- **Tu id del vendedor (`external_id`):** 1 a 64 caracteres de
  `A-Z a-z 0-9 . _ : @ -`, único en tu comercio. Si ya existe, la API responde
  `409` con el código `external_id_exists` (`param` `external_id`).
  `collection_account_external_id` y `collection_account` no van juntos
  (`400` `parameter_invalid`); si ninguna cuenta activa tiene ese id, `404`
  `resource_missing`. También: `retrieve(id)` y `list(external_id="…")`.
- **`metadata`:** hasta 20 claves (1 a 40 caracteres), valores de texto de
  hasta 500 caracteres.
- **Los vendedores pueden ser personas naturales:** usa `V` o `E` con su
  cédula. No supongas que todos tienen RIF.
- **Planes:** `list()` funciona en todos los planes con API. `create`, `update`,
  `upload_logo` y `remove_logo` solo en los planes **Plataformas** y
  **Corporativo**; en los demás, la API responde `403` con el código
  `plan_feature_unavailable` (`interpay.APIError`).
- **Cuenta predeterminada:** con una llave no se puede marcar
  `is_default=True` (`403`, código `forbidden`, `param` `is_default`). La
  cuenta predeterminada del comercio se cambia desde el panel.
- **Cambios:** `update(id, display_name="…")` cambia solo lo que pases
  (`label`, `status`, `holder_name`, `display_name`, `external_id`,
  `metadata`). `external_id=""` lo borra; `metadata` reemplaza el objeto
  completo (`{}` lo vacía). Para pausar a un vendedor:
  `update(id, status="disabled")`; para reactivarlo, `status="active"`.
- **Logo:** `upload_logo(id, archivo)` acepta los bytes, una ruta
  (`pathlib.Path`), un archivo abierto en `"rb"`, el `UploadedFile` de Django o
  el `FileStorage` de Flask. PNG, JPEG o GIF, máximo 2 MB; el tipo se detecta
  por el contenido (o fíjalo con `content_type="image/png"`). Devuelve la
  cuenta con `logo` y `logo_url`. `remove_logo(id)` lo quita.

## Webhooks: entregar el pedido

```python
# Django
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def interpay_webhook(request):
    try:
        event = interpay.construct_event(request.body, request.headers.get("InterPay-Signature"),
                                         os.environ["INTERPAY_WEBHOOK_SECRET"])
    except interpay.SignatureError:
        return HttpResponse(status=400)
    pi = event["data"]["object"]
    if event["type"] in ("payment_intent.paid", "payment_intent.paid_manual"):
        marcar_pagado(pi["merchant_reference"], pi["amount_received"], pi["payment_reference"])
    elif event["type"] == "payment_intent.reversed":   # el banco del cliente reversó el pago
        poner_en_espera(pi["merchant_reference"])
    return HttpResponse(status=200)
```

- **Flask:** `request.get_data()` y `request.headers.get("InterPay-Signature")`.
- **FastAPI:** `await request.body()`.
- **Siempre el cuerpo crudo**, nunca un JSON ya decodificado.
- **Repeticiones:** un evento puede llegar más de una vez. Guarda `event["id"]`
  e ignora los repetidos.
- **Rotación:** `construct_event(body, header, [nuevo, anterior])`.
- **Pruebas de tu endpoint:** `interpay.sign(cuerpo, secreto)` genera un encabezado válido.

## Errores

| Excepción | Cuándo |
|---|---|
| `interpay.APIError` | La API respondió con error. Trae `status`, `code` (`parameter_invalid`, `merchant_not_verified`, `idempotency_key_reused`…), `param` y `request_id` |
| `interpay.APIConnectionError` | No hubo respuesta después de los reintentos. Repite con la misma `idempotency_key` |
| `interpay.SignatureError` | Webhook con firma inválida o vieja |

El SDK es síncrono. En FastAPI u otro framework asíncrono, llámalo con
`await asyncio.to_thread(ip.payment_intents.create, ...)` o desde una función
`def` normal.

## Opciones

```python
interpay.InterPay(llave, timeout=20, max_retries=2, transport=mi_transporte)
```

`transport` sirve para un proxy o para pruebas: es una función
`(método, url, encabezados, cuerpo, timeout)` que devuelve
`(estado, encabezados, cuerpo)`.

## Pruebas

`python -m unittest discover -s tests` cubre los reintentos con idempotencia,
`Retry-After`, los errores, la paginación y los webhooks, con una firma hecha
por el servidor de Inter-Pay. La CI también corre el SDK contra el servidor
real, en Python 3.9, 3.12 y 3.13.
