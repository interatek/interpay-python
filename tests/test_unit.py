"""Pruebas sin dependencias: python -m unittest discover -s tests"""

import io
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import interpay  # noqa: E402
from interpay import APIConnectionError, APIError, InterPay, SignatureError  # noqa: E402

# testdata/ dentro del paquete (repositorio público) o sdk/testdata (monorepo).
TESTDATA = next(p for p in (os.path.join(os.path.dirname(__file__), "..", "testdata"),
                            os.path.join(os.path.dirname(__file__), "..", "..", "testdata")) if os.path.isdir(p))


class Fake:
    """Transporte falso: cola de respuestas y registro de solicitudes."""

    def __init__(self):
        self.queue = []
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": body})
        nxt = self.queue.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        status, rh, b = nxt
        return status, rh, b.encode("utf-8") if isinstance(b, str) else b


def intent(id, status="open"):
    return json.dumps({"id": id, "object": "payment_intent", "status": status, "amount": 125001, "checkout_url": "https://pay.test/p/" + id})


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.http = Fake()
        self.sleeps = []
        self.ip = InterPay("ip_test_abc123", base_url="https://api.test/", transport=self.http, sleep=self.sleeps.append)

    def test_key(self):
        self.assertFalse(self.ip.livemode)
        self.assertTrue(InterPay("ip_live_x", transport=self.http).livemode)
        with self.assertRaises(ValueError):
            InterPay("sk_test_1")

    def test_create_retries_with_same_idempotency_key(self):
        self.http.queue = [
            APIConnectionError("timeout"),
            (503, {"retry-after": "2"}, '{"error":{"type":"api_error","code":"unavailable","message":"later"}}'),
            (201, {"request-id": "req_1"}, intent("pi_1")),
        ]
        pi = self.ip.payment_intents.create(125000, description="Pedido 1042 · Café Ñandú", metadata={"pedido": "1042"},
                                            return_url="https://tienda.test/ok")
        self.assertEqual(pi["id"], "pi_1")
        keys = {r["headers"]["Idempotency-Key"] for r in self.http.requests}
        self.assertEqual(len(self.http.requests), 3)
        self.assertEqual(len(keys), 1)
        self.assertRegex(keys.pop(), r"^[0-9a-f-]{36}$")
        self.assertIn(2.0, self.sleeps)
        req = self.http.requests[2]
        body = json.loads(req["body"].decode("utf-8"))
        self.assertEqual((req["method"], req["url"]), ("POST", "https://api.test/v1/payment_intents"))
        self.assertEqual(req["headers"]["Authorization"], "Bearer ip_test_abc123")
        self.assertEqual(body, {"amount": 125000, "currency": "VES", "description": "Pedido 1042 · Café Ñandú",
                                "metadata": {"pedido": "1042"}, "return_url": "https://tienda.test/ok"})
        self.assertIn("Café".encode("utf-8"), req["body"])

    def test_own_idempotency_key(self):
        self.http.queue = [(201, {}, intent("pi_2"))]
        self.ip.payment_intents.create(1, idempotency_key="pedido-1043")
        self.assertEqual(self.http.requests[0]["headers"]["Idempotency-Key"], "pedido-1043")

    def test_api_error_not_retried(self):
        self.http.queue = [(400, {"request-id": "req_400"},
                            '{"error":{"type":"invalid_request_error","code":"parameter_invalid","message":"amount: bad","param":"amount"}}')]
        with self.assertRaises(APIError) as cm:
            self.ip.payment_intents.create(0)
        e = cm.exception
        self.assertEqual((e.status, e.code, e.param, e.request_id, e.type), (400, "parameter_invalid", "amount", "req_400", "invalid_request_error"))
        self.assertEqual(len(self.http.requests), 1)

    def test_connection_error_after_retries(self):
        self.http.queue = [APIConnectionError("a"), APIConnectionError("b"), APIConnectionError("c")]
        with self.assertRaises(APIConnectionError):
            self.ip.payment_intents.retrieve("pi_1")

    def test_unreadable_200(self):
        self.http.queue = [(200, {}, "<html>proxy</html>")]
        with self.assertRaises(APIError) as cm:
            self.ip.payment_intents.retrieve("pi_1")
        self.assertEqual(cm.exception.code, "invalid_response")

    def test_pagination(self):
        self.http.queue = [
            (200, {}, json.dumps({"object": "list", "has_more": True, "data": [{"id": "pi_a"}, {"id": "pi_b"}]})),
            (200, {}, json.dumps({"object": "list", "has_more": False, "data": [{"id": "pi_c"}]})),
        ]
        ids = [p["id"] for p in self.ip.payment_intents.all(status="paid", limit=2)]
        self.assertEqual(ids, ["pi_a", "pi_b", "pi_c"])
        self.assertIn("starting_after=pi_b", self.http.requests[1]["url"])
        self.assertIn("status=paid", self.http.requests[0]["url"])
        self.assertNotIn("starting_after", self.http.requests[0]["url"])

    def test_simulate_transfer(self):
        self.http.queue = [(200, {}, intent("pi_z", "paid"))]
        self.assertEqual(self.ip.payment_intents.simulate_transfer("pi_z")["status"], "paid")
        self.assertTrue(self.http.requests[0]["url"].endswith("/v1/payment_intents/pi_z/simulate_transfer"))
        self.assertIsNone(self.http.requests[0]["body"])

    def test_confirm_cancel_and_resources(self):
        self.http.queue = [
            (200, {}, intent("pi_x", "paid_manual")), (200, {}, intent("pi_y", "canceled")),
            (200, {}, '{"data":[{"id":"pos_1","name":"Caja 1"}]}'), (200, {}, '{"object":"list","data":[{"id":"acc_1"}]}'),
            (201, {}, '{"id":"we_1","secret":"whsec_x"}'), (200, {}, '{"object":"list","data":[{"id":"we_1"}]}'),
            (200, {}, '{"id":"we_1","deleted":true}'),
        ]
        self.assertEqual(self.ip.payment_intents.confirm("pi_x", "Verificado en el banco", "12345678")["status"], "paid_manual")
        self.assertEqual(json.loads(self.http.requests[0]["body"]), {"reason": "Verificado en el banco", "reference": "12345678"})
        self.assertEqual(self.ip.payment_intents.cancel("pi_y")["status"], "canceled")
        self.assertIsNone(self.http.requests[1]["body"])
        self.assertEqual(self.ip.checkout_points.list()[0]["name"], "Caja 1")
        self.assertEqual(self.ip.collection_accounts.list()[0]["id"], "acc_1")
        self.assertEqual(self.ip.webhook_endpoints.create("https://t.test/h", ["payment_intent.paid"])["secret"], "whsec_x")
        self.assertEqual(self.ip.webhook_endpoints.list()[0]["id"], "we_1")
        self.assertTrue(self.ip.webhook_endpoints.delete("we_1")["deleted"])
        self.assertEqual(self.http.requests[-1]["method"], "DELETE")

    def test_status_helpers(self):
        self.assertTrue(interpay.is_paid("paid_manual"))
        self.assertFalse(interpay.is_paid("reversed"))
        self.assertTrue(interpay.is_final("reversed"))
        self.assertFalse(interpay.is_final("review"))


ACCOUNT = {
    "id": "acc_1", "object": "collection_account", "label": "Vendedor 77", "bank_code": "0102",
    "phone": "04141234567", "id_doc_type": "V", "id_doc_number": "12345678", "status": "active",
    "is_default": False, "holder_name": "María Pérez", "display_name": "Tienda de María",
    "logo": None, "logo_url": None, "checkout_points": 0, "validation": "manual",
    "created_at": "2026-11-30T12:00:00Z", "campo_nuevo": {"x": 1},
}
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


class Upload(io.BytesIO):
    """Como el UploadedFile de Django: read() y content_type."""
    content_type = "image/gif"


class CollectionAccountsTest(unittest.TestCase):
    def setUp(self):
        self.http = Fake()
        self.ip = InterPay("ip_test_abc123", base_url="https://api.test/", transport=self.http, sleep=lambda s: None)

    def test_create(self):
        self.http.queue = [(201, {}, json.dumps(ACCOUNT))]
        acc = self.ip.collection_accounts.create(label="Vendedor 77", bank_code="0102", phone="04141234567",
                                                 id_doc_type="V", id_doc_number="12345678", is_default=False,
                                                 holder_name="María Pérez", display_name="Tienda de María")
        self.assertEqual(acc, ACCOUNT)  # los campos desconocidos pasan tal cual
        self.assertIsNone(acc["logo_url"])
        req = self.http.requests[0]
        self.assertEqual((req["method"], req["url"]), ("POST", "https://api.test/v1/collection_accounts"))
        self.assertEqual(req["headers"]["Content-Type"], "application/json")
        self.assertEqual(json.loads(req["body"].decode("utf-8")), {
            "label": "Vendedor 77", "bank_code": "0102", "phone": "04141234567", "id_doc_type": "V",
            "id_doc_number": "12345678", "is_default": False, "holder_name": "María Pérez",
            "display_name": "Tienda de María"})
        self.assertRegex(req["headers"]["Idempotency-Key"], r"^[0-9a-f-]{36}$")

    def test_create_minimal_and_own_key(self):
        self.http.queue = [(201, {}, json.dumps(ACCOUNT))]
        self.ip.collection_accounts.create(bank_code="0172", phone="04241234567", id_doc_type="E",
                                           id_doc_number="81234567", idempotency_key="vendedor-77")
        req = self.http.requests[0]
        self.assertEqual(json.loads(req["body"]), {"bank_code": "0172", "phone": "04241234567", "id_doc_type": "E",
                                                   "id_doc_number": "81234567"})
        self.assertEqual(req["headers"]["Idempotency-Key"], "vendedor-77")

    def test_plan_and_default_errors(self):
        self.http.queue = [
            (403, {}, '{"error":{"type":"permission_error","code":"plan_feature_unavailable","message":"plan"}}'),
            (403, {}, '{"error":{"type":"permission_error","code":"forbidden","param":"is_default","message":"panel"}}'),
        ]
        with self.assertRaises(APIError) as cm:
            self.ip.collection_accounts.create(bank_code="0102", phone="04141234567", id_doc_type="V", id_doc_number="1")
        self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.param), (403, "plan_feature_unavailable", None))
        with self.assertRaises(APIError) as cm:
            self.ip.collection_accounts.update("acc_1", is_default=True)
        self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.param), (403, "forbidden", "is_default"))
        self.assertEqual(len(self.http.requests), 2)

    def test_update(self):
        self.http.queue = [(200, {}, json.dumps(dict(ACCOUNT, status="disabled")))]
        acc = self.ip.collection_accounts.update("acc 1/x", status="disabled", display_name="Tienda cerrada")
        self.assertEqual(acc["status"], "disabled")
        req = self.http.requests[0]
        self.assertEqual((req["method"], req["url"]), ("POST", "https://api.test/v1/collection_accounts/acc%201%2Fx"))
        self.assertEqual(json.loads(req["body"]), {"status": "disabled", "display_name": "Tienda cerrada"})
        self.assertNotIn("Idempotency-Key", req["headers"])

    def test_create_with_external_id_and_metadata(self):
        acc_ext = dict(ACCOUNT, external_id="seller-1042", metadata={"tier": "gold"})
        self.http.queue = [(201, {}, json.dumps(acc_ext))]
        acc = self.ip.collection_accounts.create(bank_code="0102", phone="04141234567", id_doc_type="V",
                                                 id_doc_number="12345678", external_id="seller-1042",
                                                 metadata={"tier": "gold"})
        self.assertEqual(acc, acc_ext)
        self.assertEqual(json.loads(self.http.requests[0]["body"]), {
            "bank_code": "0102", "phone": "04141234567", "id_doc_type": "V", "id_doc_number": "12345678",
            "external_id": "seller-1042", "metadata": {"tier": "gold"}})

    def test_update_sets_and_clears_external_id(self):
        self.http.queue = [(200, {}, json.dumps(dict(ACCOUNT, external_id="seller-1042"))),
                           (200, {}, json.dumps(dict(ACCOUNT, external_id=None, metadata={})))]
        self.ip.collection_accounts.update("acc_1", external_id="seller-1042", metadata={"tier": "gold"})
        self.assertEqual(json.loads(self.http.requests[0]["body"]), {"external_id": "seller-1042", "metadata": {"tier": "gold"}})
        acc = self.ip.collection_accounts.update("acc_1", external_id="", metadata={})
        self.assertEqual(json.loads(self.http.requests[1]["body"]), {"external_id": "", "metadata": {}})
        self.assertIsNone(acc["external_id"])

    def test_retrieve_and_external_id_lookup(self):
        acc_ext = dict(ACCOUNT, external_id="seller:10/42", metadata={})
        lst = json.dumps({"object": "list", "data": [acc_ext]})
        self.http.queue = [(200, {}, json.dumps(acc_ext)), (200, {}, lst), (200, {}, lst),
                           (200, {}, '{"object":"list","data":[]}')]
        self.assertEqual(self.ip.collection_accounts.retrieve("acc 1/x")["id"], "acc_1")
        req = self.http.requests[0]
        self.assertEqual((req["method"], req["url"]), ("GET", "https://api.test/v1/collection_accounts/acc%201%2Fx"))
        self.assertEqual(len(self.ip.collection_accounts.list(external_id="seller:10/42")), 1)
        url = "https://api.test/v1/collection_accounts?external_id=seller%3A10%2F42"
        self.assertEqual(self.http.requests[1]["url"], url)
        self.assertEqual(self.ip.collection_accounts.retrieve_by_external_id("seller:10/42")["id"], "acc_1")
        self.assertEqual((self.http.requests[2]["method"], self.http.requests[2]["url"]), ("GET", url))
        self.assertIsNone(self.ip.collection_accounts.retrieve_by_external_id("nadie"))
        self.assertEqual(self.http.requests[3]["url"], "https://api.test/v1/collection_accounts?external_id=nadie")
        with self.assertRaises(ValueError):
            self.ip.collection_accounts.retrieve_by_external_id("")
        self.assertEqual(len(self.http.requests), 4)

    def test_duplicate_external_id(self):
        self.http.queue = [(409, {}, '{"error":{"type":"invalid_request_error","code":"external_id_exists",'
                                     '"param":"external_id","message":"dup"}}')]
        with self.assertRaises(APIError) as cm:
            self.ip.collection_accounts.create(bank_code="0102", phone="04141234567", id_doc_type="V",
                                               id_doc_number="1", external_id="seller-1042")
        self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.param), (409, "external_id_exists", "external_id"))
        self.assertEqual(len(self.http.requests), 1)

    def test_intent_with_collection_account_external_id(self):
        self.http.queue = [(201, {}, intent("pi_1"))]
        self.ip.payment_intents.create(45000, collection_account_external_id="seller-1042")
        self.assertEqual(json.loads(self.http.requests[0]["body"]),
                         {"amount": 45000, "currency": "VES", "collection_account_external_id": "seller-1042"})

    def test_upload_logo_bytes(self):
        logo = {"logo": "0123456789abcdef0123456789abcdef", "logo_url": "https://api.test/l/0123.png"}
        self.http.queue = [(200, {}, json.dumps(dict(ACCOUNT, **logo)))]
        acc = self.ip.collection_accounts.upload_logo("acc_1", PNG)
        self.assertEqual({k: acc[k] for k in logo}, logo)
        req = self.http.requests[0]
        self.assertEqual((req["method"], req["url"]), ("POST", "https://api.test/v1/collection_accounts/acc_1/logo"))
        self.assertEqual(req["headers"]["Content-Type"], "image/png")
        self.assertNotIn("Idempotency-Key", req["headers"])
        self.assertEqual(req["body"], PNG)

    def test_upload_logo_files_and_types(self):
        self.http.queue = [(200, {}, json.dumps(ACCOUNT)) for _ in range(4)]
        acc = self.ip.collection_accounts
        acc.upload_logo("acc_1", io.BytesIO(b"\xff\xd8\xff\xe0jfif"))
        self.assertEqual(self.http.requests[0]["headers"]["Content-Type"], "image/jpeg")
        acc.upload_logo("acc_1", Upload(b"unknown-bytes"))
        self.assertEqual(self.http.requests[1]["headers"]["Content-Type"], "image/gif")
        acc.upload_logo("acc_1", bytearray(b"GIF89a..."), content_type="Image/GIF; x=y")
        self.assertEqual(self.http.requests[2]["headers"]["Content-Type"], "image/gif")
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "logo.png"
            path.write_bytes(PNG)
            acc.upload_logo("acc_1", path)
        self.assertEqual((self.http.requests[3]["headers"]["Content-Type"], self.http.requests[3]["body"]), ("image/png", PNG))

    def test_upload_logo_rejections(self):
        acc = self.ip.collection_accounts
        with self.assertRaisesRegex(ValueError, "vacío"):
            acc.upload_logo("acc_1", b"")
        with self.assertRaisesRegex(ValueError, r"recibido: desconocido"):
            acc.upload_logo("acc_1", b"<svg/>")
        with self.assertRaisesRegex(ValueError, r"image/svg\+xml"):
            acc.upload_logo("acc_1", PNG, content_type="image/svg+xml")
        with self.assertRaisesRegex(ValueError, "2 MB"):
            acc.upload_logo("acc_1", PNG + b"\x00" * (2 * 1024 * 1024))
        with self.assertRaises(TypeError):
            acc.upload_logo("acc_1", 42)
        with self.assertRaises(TypeError):
            acc.upload_logo("acc_1", io.StringIO("texto"))
        self.assertEqual(self.http.requests, [])

    def test_remove_logo(self):
        self.http.queue = [(200, {}, json.dumps(ACCOUNT))]
        self.assertIsNone(self.ip.collection_accounts.remove_logo("acc_1")["logo_url"])
        req = self.http.requests[0]
        self.assertEqual((req["method"], req["url"], req["body"]), ("DELETE", "https://api.test/v1/collection_accounts/acc_1/logo", None))


class WebhookTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(TESTDATA, "webhook-signed.json"), encoding="utf-8") as f:
            self.fx = json.load(f)

    def test_server_signature(self):
        fx = self.fx
        ev = interpay.construct_event(fx["body"].encode("utf-8"), fx["header"], fx["secret"], now=fx["timestamp"] + 10)
        self.assertEqual(ev["type"], "payment_intent.paid")
        self.assertEqual(ev["data"]["object"]["description"], "Café Ñandú")
        self.assertEqual(interpay.sign(fx["body"], fx["secret"], fx["timestamp"]), fx["header"])

    def test_rejections(self):
        fx = self.fx
        bad = [
            (fx["body"] + " ", fx["header"], fx["secret"], fx["timestamp"]),
            (fx["body"], fx["header"], fx["secret"], fx["timestamp"] + 301),
            (fx["body"], fx["header"], "whsec_otro", fx["timestamp"]),
            (fx["body"], None, fx["secret"], fx["timestamp"]),
            (fx["body"], "t=abc,v1=x", fx["secret"], fx["timestamp"]),
            (fx["body"], fx["header"], [], fx["timestamp"]),
        ]
        for body, header, secret, now in bad:
            with self.assertRaises(SignatureError):
                interpay.construct_event(body, header, secret, now=now)

    def test_rotation(self):
        fx = self.fx
        now = 1800000000
        two = interpay.sign(fx["body"], "whsec_nuevo", now) + ",v1=" + fx["header"].split("v1=")[1]
        self.assertEqual(interpay.construct_event(fx["body"], two, fx["secret"], now=now)["id"], "evt_fixture")
        self.assertEqual(interpay.construct_event(fx["body"], fx["header"], ["whsec_nuevo", fx["secret"]], now=now)["id"], "evt_fixture")


if __name__ == "__main__":
    unittest.main()
