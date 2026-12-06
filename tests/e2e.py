"""Prueba de punta a punta contra el servidor real (variables INTERPAY_E2E_*).

La lanza internal/httpapi/merchantsdk_e2e_test.go con: python3 sdk/python/tests/e2e.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import interpay  # noqa: E402


def env(k):
    v = os.environ.get("INTERPAY_E2E_" + k)
    if not v:
        raise SystemExit("missing INTERPAY_E2E_" + k)
    return v


def must(ok, what):
    if not ok:
        raise SystemExit("E2E: " + what)


ip = interpay.InterPay(env("API_KEY"), base_url=env("BASE"))
kw = dict(description="Pedido 1042 · Café Ñandú", metadata={"pedido": "1042"},
          return_url="https://tienda.example/pedido/1042", idempotency_key="e2e-pedido-1042")
a = ip.payment_intents.create(125000, **kw)
again = ip.payment_intents.create(125000, **kw)
must(a["status"] == "open" and a["checkout_url"] and a["metadata"]["pedido"] == "1042", "create")
must(ip.payment_intents.retrieve(a["id"])["description"] == "Pedido 1042 · Café Ñandú", "retrieve")
b = ip.payment_intents.create(5000)
ids = [p["id"] for p in ip.payment_intents.all(limit=1, status="open")]
must(a["id"] in ids and b["id"] in ids, "list all")
paid = ip.payment_intents.confirm(a["id"], "Verificado en el banco", "12345678")
must(paid["status"] == "paid_manual" and interpay.is_paid(paid["status"]), "confirm")
must(ip.payment_intents.cancel(b["id"])["status"] == "canceled", "cancel")
accounts = ip.collection_accounts.list()
ip.checkout_points.list()
we = ip.webhook_endpoints.create("https://tienda.example/webhooks/interpay", ["payment_intent.paid", "payment_intent.reversed"])
must(we["secret"].startswith("whsec_"), "webhook create")
must(any(x["id"] == we["id"] for x in ip.webhook_endpoints.list()), "webhook list")
must(ip.webhook_endpoints.delete(we["id"])["deleted"] is True, "webhook delete")
ev = interpay.construct_event(env("WEBHOOK_BODY").encode("utf-8"), env("WEBHOOK_HEADER"), env("WEBHOOK_SECRET"))
try:
    ip.payment_intents.create(-1)
    must(False, "validation error expected")
except interpay.APIError as e:
    must(e.status == 400 and e.param == "amount" and e.request_id, "api error")
print(json.dumps({"paid": a["id"], "canceled": b["id"], "idempotent": again["id"] == a["id"],
                  "accounts": len(accounts), "webhook": ev["id"] == "evt_e2e"}))
