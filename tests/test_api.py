import base64
import hashlib
import hmac
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import Reading, Status
from app.payments import Link, PaymentError, RazorpayGateway, valid_signature
from app.reader import ReaderError
from app.store import Store

SECRET = "test-secret"


class FakeReader:
    def __init__(self, reading=None):
        self.reading = reading and Reading.model_validate(reading)

    def read(self, message, lines, viewing=""):
        if self.reading is None:
            raise ReaderError("Live AI could not be reached.")
        return self.reading


class FakeGateway:
    simulated = False

    def __init__(self):
        self.created, self.fail = [], False

    def create_link(self, amount_paise, reference, description):
        self.created.append((amount_paise, reference))
        if self.fail:
            raise PaymentError("Razorpay could not be reached.")
        return Link(id=f"plink_{len(self.created)}", url="https://rzp.io/test")

    def cancel_link(self, link_id):
        pass


@pytest.fixture
def settings(tmp_path):
    return Settings(database_path=str(tmp_path / "t.db"), razorpay_webhook_secret=SECRET)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


SHORT = "INV-101 me 100 bottle likha hai par 88 hi mile"
DUE = 9_628_000


BUYER_STEPS = {"reply", "pay", "proof", "answer-hold", "confirm-delivery"}


def state(client, side="seller"):
    return client.get(f"/api/{side}/state").json()


def send(client, message=SHORT):
    return client.post("/api/buyer/complaints", json={"message": message})


def step(client, name, body=None):
    side, case_id = "buyer" if name in BUYER_STEPS else "seller", state(client)["cases"][0]["id"]
    return client.post(f"/api/{side}/complaints/{case_id}/{name}", json=body or {})


def newest(response, client):
    """The latest complaint as the seller sees it, after a step that must succeed."""
    assert response.status_code == 200, response.text
    return state(client)["cases"][0]


def invoice(client, number="INV-101"):
    return next(i for i in state(client)["invoices"] if i["id"] == number)


def approve(client, amount=DUE):
    return step(client, "approve", {"amount_paise": amount, "note": "Please pay"})


def reach_paid(client, message=SHORT, amount=DUE):
    send(client, message)
    newest(approve(client, amount), client)
    newest(step(client, "pay"), client)
    return newest(step(client, "proof", {"message": "Delivery slip"}), client)


def webhook(client, link_id, amount, event_id="evt_1", secret=SECRET):
    body = {"event": "payment_link.paid", "payload": {"payment_link": {"entity": {"id": link_id, "amount_paid": amount}}}}
    raw = json.dumps(body).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/api/webhooks/razorpay", content=raw,
                       headers={"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id})


def test_type_and_invoice_are_detected_and_money_is_split(client):
    case = newest(send(client), client)
    assert case["reading"]["invoices"] == ["INV-101"] and case["reading"]["claims"][0]["issue"] == "Short delivery"
    assert (case["status"], case["undisputed_paise"], case["disputed_paise"]) == ("split_ready", DUE, 372_000)
    assert invoice(client)["case_id"] and not invoice(client, "INV-102")["case_id"]


@pytest.mark.parametrize("hold", [True, False])
def test_replacement_collects_the_full_invoice(client, hold):
    reach_paid(client)
    if hold:
        newest(step(client, "ask-hold"), client)
        assert newest(step(client, "answer-hold", {"accept": True}), client)["hold"] == "held"
    assert newest(step(client, "settle", {"decision": "replacement"}), client)["status"] == "replacing"
    case = newest(step(client, "confirm-delivery"), client)
    assert case["status"] == "settled" and case["hold"] == ("released" if hold else "none")
    assert invoice(client)["due_paise"] == 0 and invoice(client)["paid_paise"] == 10_000_000


def test_credit_returns_the_hold_and_reduces_the_bill(client):
    reach_paid(client)
    step(client, "ask-hold")
    step(client, "answer-hold", {"accept": True})
    assert newest(step(client, "settle", {"decision": "credit"}), client)["hold"] == "returned"
    assert (invoice(client)["paid_paise"], invoice(client)["credited_paise"], invoice(client)["due_paise"]) == (DUE, 372_000, 0)


def test_contested_money_stays_held_until_agreed(client):
    reach_paid(client)
    step(client, "ask-hold")
    step(client, "answer-hold", {"accept": True})
    case = newest(step(client, "settle", {"decision": "contest"}), client)
    assert (case["status"], case["hold"]) == ("contested", "held") and invoice(client)["due_paise"] == 372_000
    assert newest(step(client, "settle", {"decision": "credit"}), client)["status"] == "settled"


def test_hold_must_be_requested_and_can_be_declined(client):
    reach_paid(client)
    assert step(client, "answer-hold", {"accept": True}).status_code == 409
    step(client, "ask-hold")
    assert newest(step(client, "answer-hold", {"accept": False}), client)["hold"] == "declined"
    assert step(client, "ask-hold").status_code == 409


def test_one_message_can_cover_two_invoices(client):
    case = reach_paid(client, "INV-101 me 5 tray toote hain aur INV-102 me 4 jug kam aaye", 13_336_000)
    assert case["reading"]["invoices"] == ["INV-101", "INV-102"]
    assert invoice(client)["due_paise"] == 180_000 and invoice(client, "INV-102")["due_paise"] == 184_000


def test_unclear_message_is_asked_then_answered(client):
    case = newest(send(client, "14 bottle leak kar rahi hain"), client)
    assert case["status"] == "needs_answer" and "INV-102" in case["thread"][-1]["text"]
    assert not invoice(client)["case_id"] and approve(client).status_code == 409
    case = newest(step(client, "reply", {"message": "red wali"}), client)
    assert case["status"] == "split_ready" and case["reading"]["invoices"] == ["INV-102"]


@pytest.mark.parametrize("message,status", [("abhi cash tight hai", "no_dispute"), ("INV-103 pura reject hai", "rejected")])
def test_messages_that_must_not_get_a_link(client, message, status):
    assert newest(send(client, message), client)["status"] == status
    assert approve(client).status_code == 409


@pytest.mark.parametrize("viewing,message,invoices", [
    ("INV-101", "14 bottle leak kar rahi hain", ["INV-101"]),
    ("INV-102", "14 bottle leak kar rahi hain", ["INV-102"]),
    ("INV-101", "INV-102 me 14 bottle leak kar rahi hain", ["INV-102"]),  # names another number
    ("INV-101", "3 casserole toote hain", ["INV-103"]),  # item is only on another invoice
    ("INV-102", "pura maal reject hai", ["INV-102"]),
])
def test_invoice_on_screen_is_the_default(client, viewing, message, invoices):
    response = client.post("/api/buyer/complaints", json={"message": message, "viewing": viewing})
    assert newest(response, client)["reading"]["invoices"] == invoices


def test_accepting_a_return_closes_the_invoice(client):
    send(client, "INV-103 pura reject hai")
    newest(step(client, "settle", {"decision": "credit"}), client)
    assert invoice(client, "INV-103")["due_paise"] == 0


def test_an_invoice_cannot_be_in_two_complaints_or_paid_twice(client):
    send(client)
    assert newest(send(client, "INV-101 me 5 tray toote"), client)["status"] == "needs_answer"
    assert client.post("/api/buyer/invoices/INV-101/pay").status_code == 409
    assert client.post("/api/buyer/invoices/INV-102/pay").status_code == 200
    assert client.post("/api/buyer/invoices/INV-102/pay").status_code == 409
    assert client.post("/api/buyer/invoices/INV-999/pay").status_code == 404


def test_new_invoice_gets_the_next_number_and_can_be_disputed(client):
    body = {"lines": [{"item": "Pressure cooker", "qty": 20, "rate_rupees": 1500}]}
    assert client.post("/api/seller/invoices", json=body).json()["invoices"][-1]["id"] == "INV-104"
    assert newest(send(client, "3 cooker toote hue hain"), client)["disputed_paise"] == 450_000
    assert client.post("/api/seller/invoices", json={"lines": []}).status_code == 422


def test_stale_amount_is_refused(client):
    send(client)
    assert approve(client, DUE + 1).status_code == 409


def test_seller_correction_is_checked(client):
    claim = newest(send(client), client)["reading"]["claims"][0]
    claim = {k: claim[k] for k in ("line", "kind", "value", "quote", "issue")}
    for bad in ({"value": 500}, {"line": 4, "value": 5}):  # too many pieces, then another invoice's item
        assert step(client, "correct", {"claims": [claim | bad]}).status_code == 409
    case = newest(step(client, "correct", {"claims": [claim | {"value": 90}]}), client)
    assert case["undisputed_paise"] == 9_690_000 and case["corrected"] and "₹96,900" in case["note_to_buyer"]


def test_seller_can_ask_the_buyer_to_clarify(client):
    send(client)
    case = newest(step(client, "clarify", {"message": "Kitne piece?"}), client)
    assert case["status"] == "needs_answer" and not invoice(client)["case_id"]


PNG, PDF = b"\x89PNG\r\n\x1a\n....", b"%PDF-1.7 ...."


def upload(data, name="slip"):
    return {"file": {"name": name, "data": base64.b64encode(data).decode()}}


def start_paid(client):
    send(client)
    approve(client)
    step(client, "pay")


@pytest.mark.parametrize("data,kind", [(PNG, "image/png"), (PDF, "application/pdf"), (b"\xff\xd8\xff....", "image/jpeg"), (b"RIFF....WEBP", "image/webp")])
def test_photo_or_pdf_can_be_proof_without_a_note(client, data, kind):
    start_paid(client)
    case = newest(step(client, "proof", upload(data)), client)
    assert case["proof_file"] == {"name": "slip", "type": kind}
    for side in ("buyer", "seller"):
        response = client.get(f"/api/{side}/complaints/{case['id']}/proof-file")
        assert response.content == data and response.headers["content-type"] == kind and response.headers["x-content-type-options"] == "nosniff"
    assert step(client, "settle", {"decision": "credit"}).status_code == 200


def test_bad_proof_is_refused(client):
    start_paid(client)
    assert step(client, "proof", {}).status_code == 409
    for data in (b"<script>alert(1)</script>", b"MZ program", b""):
        assert step(client, "proof", upload(data, "photo.png")).status_code == 422
    assert step(client, "proof", {"file": {"name": "x", "data": "not base64!"}}).status_code == 422
    big = step(client, "proof", upload(PNG + b"0" * (5 * 1024 * 1024)))
    assert big.status_code == 422 and state(client)["cases"][0]["proof_file"] is None
    assert client.get(f"/api/seller/complaints/{state(client)['cases'][0]['id']}/proof-file").status_code == 404


def test_proof_cannot_be_replaced_later(client):
    start_paid(client)
    step(client, "proof", upload(PNG))
    assert step(client, "proof", upload(PDF)).status_code == 409


def test_decision_waits_for_proof_and_price_gap_cannot_be_replaced(client):
    send(client, "Casserole ka rate 620 final hua tha, bill me 640 laga hai")
    approve(client, 4_300_000)
    step(client, "pay")
    assert step(client, "settle", {"decision": "credit"}).status_code == 409
    step(client, "proof", {"message": "Quote"})
    assert step(client, "settle", {"decision": "replacement"}).status_code == 409


def test_made_up_quote_from_live_ai_never_reaches_a_link(settings):
    bad = {"type": "split", "invoices": ["INV-101"], "question": "", "claims": [
        {"line": 0, "kind": "count", "value": 5, "quote": "5 toote", "issue": "Damaged"}]}
    client = TestClient(create_app(settings, reader=FakeReader(bad)))
    case = newest(send(client, "kuch kharab hai"), client)
    assert case["status"] == "needs_answer" and case["problems"] and case["source"] == "ai"


def test_basic_rules_take_over_when_live_ai_fails(settings):
    client = TestClient(create_app(settings, reader=FakeReader()))
    case = newest(send(client), client)
    assert case["status"] == "split_ready" and case["source"] == "rules" and case["problems"]


def test_double_click_creates_one_link(settings):
    gateway = FakeGateway()
    client = TestClient(create_app(settings, gateway=gateway))
    send(client)
    assert newest(approve(client), client)["link_id"] == newest(approve(client), client)["link_id"] == "plink_1"
    assert len(gateway.created) == 1


def test_retry_reuses_the_reference_and_cancel_makes_a_new_one(settings):
    gateway = FakeGateway()
    client = TestClient(create_app(settings, gateway=gateway))
    send(client)
    gateway.fail = True
    assert approve(client).status_code == 502
    gateway.fail = False
    approve(client)
    step(client, "cancel-link")
    approve(client)
    first, second, third = [reference for _, reference in gateway.created]
    assert first == second != third and len(first) <= 40


def test_restart_during_sending_recovers(settings):
    client = TestClient(create_app(settings))
    case_id = newest(send(client), client)["id"]
    store = Store(settings.database_path)
    with store.transaction() as db:
        case = store.get(db, case_id)
        case.status = Status.SENDING
        store.save(db, case, "approved")
    assert state(TestClient(create_app(settings)))["cases"][0]["status"] == "split_ready"


def test_webhook(settings):
    client = TestClient(create_app(settings, gateway=FakeGateway()))
    send(client)
    approve(client)
    assert webhook(client, "plink_1", DUE, secret="wrong").status_code == 401
    assert webhook(client, "plink_1", 1).status_code == 409
    assert webhook(client, "plink_unknown", 5, "evt_0").json()["result"] == "ignored"
    assert webhook(client, "plink_1", DUE).json()["result"] == "paid"
    assert webhook(client, "plink_1", DUE).json()["result"] == "duplicate"
    assert invoice(client)["paid_paise"] == DUE
    assert step(client, "pay").status_code == 409


def test_each_side_has_its_own_page_and_api(client):
    assert 'href="/buyer"' in client.get("/").text and 'href="/seller"' in client.get("/").text
    assert "Gupta Kitchen Store</h1>" in client.get("/buyer").text and "Ramesh Steelware</h1>" in client.get("/seller").text
    send(client)
    case_id = state(client)["cases"][0]["id"]
    for path in (f"/api/buyer/complaints/{case_id}/approve", f"/api/buyer/complaints/{case_id}/settle",
                 f"/api/seller/complaints/{case_id}/pay", "/api/seller/complaints", "/api/buyer/invoices"):
        assert client.post(path, json={}).status_code == 404


def test_buyer_never_sees_the_split_before_approval(client):
    send(client)
    hidden = {"reading", "problems", "source", "lines", "corrected", "link_ref"}
    case = state(client, "buyer")["cases"][0]
    assert case["status"] == "reviewing" and not hidden & case.keys() and "note_to_buyer" not in case
    approve(client)
    case = state(client, "buyer")["cases"][0]
    assert case["status"] == "link_sent" and case["link_paise"] == DUE and not hidden & case.keys()


def test_signature_needs_a_secret():
    assert not valid_signature(b"{}", hmac.new(b"", b"{}", hashlib.sha256).hexdigest(), "")


def test_razorpay_request_and_errors():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(200, json={"id": "plink_9", "short_url": "https://rzp.io/i/x"})

    def gateway(handle):
        return RazorpayGateway("rzp_test_x", "s", httpx.Client(base_url="https://api.razorpay.com/v1", transport=httpx.MockTransport(handle)))

    assert gateway(handler).create_link(9_628_000, "ref", "text").id == "plink_9"
    assert (seen["path"], seen["amount"], seen["currency"]) == ("/v1/payment_links", 9_628_000, "INR")
    with pytest.raises(PaymentError, match="bad amount"):
        gateway(lambda _: httpx.Response(400, json={"error": {"description": "bad amount"}})).create_link(1, "r", "t")
    with pytest.raises(ValueError):
        RazorpayGateway("rzp_live_x", "s")
