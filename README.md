<p align="center">
  <a href="https://interpay.interatek.com">
    <img src="https://raw.githubusercontent.com/interatek/interpay-python/main/.github/banner.webp" alt="Inter-Pay · SDK oficial para Python" width="100%">
  </a>
</p>

<p align="center">
  <a href="https://pypi.org/project/interpay/"><img src="https://img.shields.io/pypi/v/interpay?color=1F74C9&label=PyPI" alt="Versión en PyPI"></a>
  <a href="https://github.com/interatek/interpay-python/actions/workflows/ci.yml"><img src="https://github.com/interatek/interpay-python/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B-0B2F5C" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/dependencias-ninguna-1F9E96" alt="Sin dependencias">
  <img src="https://img.shields.io/badge/tipos-incluidos-1F9E96" alt="Tipos incluidos">
  <a href="https://github.com/interatek/interpay-python/blob/main/LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-1F74C9" alt="Licencia MIT"></a>
</p>

<p align="center">
  <a href="https://interpay.interatek.com/docs"><b>Documentación de la API</b></a>
  &nbsp;·&nbsp;
  <a href="https://interpay.interatek.com/docs#9-sdk">Otros lenguajes</a>
  &nbsp;·&nbsp;
  <a href="https://interpay.interatek.com">Inter-Pay</a>
  &nbsp;·&nbsp;
  <a href="mailto:support@interatek.com">Soporte</a>
</p>

---

**Inter-Pay** convierte Pago Móvil en un cobro como cualquier otro medio de
pago: tu sistema crea el cobro, el cliente paga desde la app de su banco y tu
servidor recibe un webhook firmado con el resultado.

Este es el SDK oficial para el **servidor** de un comercio en Python: Django,
Flask, FastAPI o un script.

- **Sin dependencias.** Solo la librería estándar.
- **Reintentos seguros.** Ante errores de red, `429` y `5xx` reintenta con la
  misma llave de idempotencia: nunca crea un cobro duplicado.
- **Webhooks verificados**, también durante la rotación del secreto.
- **Marketplaces:** una cuenta recaudadora por vendedor, para que el dinero de
  cada pedido llegue directo a quien vende.

## Contenido

- [Instalación](#instalación)
- [Cómo funciona](#cómo-funciona)
- [Inicio rápido](#inicio-rápido)
- [Cobros](#cobros)
- [Plataformas y marketplaces](#plataformas-y-marketplaces)
- [Webhooks](#webhooks)
- [Errores](#errores)
- [Modo prueba](#modo-prueba)
- [Configuración](#configuración)
- [Seguridad](#seguridad)
- [Desarrollo](#desarrollo)
- [Soporte y licencia](#soporte-y-licencia)

## Instalación

```bash
pip install interpay
```

Requiere **Python 3.9 o superior**.

## Cómo funciona

1. Tu servidor crea el cobro con tu **llave secreta** y recibe su `checkout_url`.
2. El cliente abre la página de pago (enlace, QR o redirección), elige su
   banco y paga por Pago Móvil.
3. Cuando el pago se confirma, Inter-Pay envía a tu servidor el webhook
   `payment_intent.paid`, firmado.
4. Tu servidor verifica la firma y entrega el pedido.

El dinero va directo de la cuenta del cliente a la tuya: Inter-Pay no lo custodia.

## Inicio rápido

Crea una cuenta en [Inter-Pay](https://interpay.interatek.com) y copia tu
llave de prueba (`ip_test_…`) desde el panel.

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

Después, [recibe el webhook](#webhooks) para entregar el pedido.

## Cobros

**Precio en dólares:** `currency="USD"` con el monto en céntimos de dólar; se
convierte a bolívares a la tasa del BCV del día.

**Cajas con QR fijo:** `checkout_point="pos_..."`. Las cajas están en
`ip.checkout_points.list()`.

| Método | Qué hace |
|---|---|
| `create(amount, ...)` | Crea un cobro |
| `retrieve(id)` | Consulta un cobro |
| `list(status="paid", limit=50)` | Lista una página |
| `all(...)` | Generador que recorre todas las páginas |
| `cancel(id)` | Cancela un cobro pendiente |
| `confirm(id, "Verificado en el banco", "12345678")` | Confirmación manual |
| `simulate_transfer(id)` | Solo modo prueba: simula el Pago Móvil recibido |

## Plataformas y marketplaces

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

<details>
<summary><b>Reglas y detalles de las cuentas recaudadoras</b></summary>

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

</details>

## Webhooks

Entrega el pedido solo cuando llegue el webhook firmado, y no por lo que diga
el navegador del cliente.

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
- **Rotación del secreto:** `construct_event(body, header, [nuevo, anterior])`.
- **Pruebas de tu endpoint:** `interpay.sign(cuerpo, secreto)` genera un encabezado válido.

Eventos, reintentos y orden de entrega:
[documentación de webhooks](https://interpay.interatek.com/docs#8-webhooks).

## Errores

| Excepción | Cuándo |
|---|---|
| `interpay.APIError` | La API respondió con error. Trae `status`, `code` (`parameter_invalid`, `merchant_not_verified`, `idempotency_key_reused`…), `param` y `request_id` |
| `interpay.APIConnectionError` | No hubo respuesta después de los reintentos. Repite con la misma `idempotency_key` |
| `interpay.SignatureError` | Webhook con firma inválida o vieja |

Lista completa de códigos:
[apéndice A](https://interpay.interatek.com/docs#apendice-a-codigos-de-error).

El SDK es síncrono. En FastAPI u otro framework asíncrono, llámalo con
`await asyncio.to_thread(ip.payment_intents.create, ...)` o desde una función
`def` normal.

## Modo prueba

Con una llave `ip_test_…`, los cobros son de prueba. Están disponibles desde el
registro, aunque tu comercio aún esté en verificación.

- `simulate_transfer(id)` simula que el banco recibe el pago por el monto
  exacto, y el cobro se confirma sin referencia.
- En la página de pago, el final de la referencia reportada decide el
  resultado (pagado, en revisión, sobrepago…). Ver
  [cómo funciona el modo prueba](https://interpay.interatek.com/docs#2-2-como-funciona-el-modo-prueba).
- `return_url` puede ser `http://` para una tienda local.

## Configuración

```python
interpay.InterPay(llave, timeout=20, max_retries=2, transport=mi_transporte)
```

`transport` sirve para un proxy o para pruebas: es una función
`(método, url, encabezados, cuerpo, timeout)` que devuelve
`(estado, encabezados, cuerpo)`.

## Seguridad

- **La llave secreta (`ip_live_…`, `ip_test_…`) va solo en tu servidor**, en
  una variable de entorno. Nunca en JavaScript del navegador, en una app
  móvil ni en el repositorio.
- **Entrega con el webhook**, verificado con el cuerpo crudo, y no con la
  redirección del cliente.
- ¿Encontraste una vulnerabilidad? Escríbenos de forma privada; ver
  [SECURITY.md](https://github.com/interatek/interpay-python/blob/main/SECURITY.md).

## Desarrollo

```bash
python -m unittest discover -s tests
```

Las pruebas cubren los reintentos con idempotencia, `Retry-After`, los
errores, la paginación y los webhooks, con una firma hecha por el servidor de
Inter-Pay. El CI las corre en Python 3.9, 3.11 y 3.13.

## Soporte y licencia

- **Documentación:** [interpay.interatek.com/docs](https://interpay.interatek.com/docs)
- **Soporte:** [support@interatek.com](mailto:support@interatek.com)
- **Errores del SDK:** [issues de este repositorio](https://github.com/interatek/interpay-python/issues)

Licencia [MIT](https://github.com/interatek/interpay-python/blob/main/LICENSE).
© 2026 Interatek Digitales, C.A.
