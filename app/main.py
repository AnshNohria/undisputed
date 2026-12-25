"""Web API. Run with: uvicorn app.main:app --reload"""
import json
from pathlib import Path

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import engine, files
from .config import Settings, load_settings
from .models import Case, Claim, Decision, Invoice, Status
from .payments import Gateway, PaymentError, RazorpayGateway, SimulatedGateway, valid_signature
from .reader import GroqReader, Reader
from .samples import BUYER, SELLER
from .service import Conflict, NotFound, Service
from .store import Store

STATIC = Path(__file__).parent / "static"


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class Complaint(Message):
    viewing: str = Field(default="", max_length=20)


class Upload(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    data: str = Field(min_length=1, max_length=files.MAX_BYTES * 4 // 3 + 8)  # base64


class Proof(BaseModel):
    message: str = Field(default="", max_length=500)
    file: Upload | None = None


class NewLine(BaseModel):
    item: str = Field(min_length=1, max_length=120)
    qty: int = Field(gt=0, le=1_000_000)
    rate_rupees: float = Field(ge=0.01, le=10_000_000)


class NewInvoice(BaseModel):
    lines: list[NewLine] = Field(min_length=1, max_length=50)


class Claims(BaseModel):
    claims: list[Claim]


class Approval(BaseModel):
    amount_paise: int = Field(gt=0)
    note: str = Field(min_length=1, max_length=1000)


class Answer(BaseModel):
    accept: bool


class Settlement(BaseModel):
    decision: Decision


def invoice_view(invoice: Invoice) -> dict:
    return invoice.model_dump(mode="json") | {"total_paise": invoice.total, "due_paise": invoice.due, "untouched": invoice.untouched}


def seller_case(case: Case) -> dict:
    total = engine.invoice_total(engine.covered(case.reading, case.lines))
    disputed = engine.disputed_amount(case.reading, case.lines)
    data = case.model_dump(mode="json")
    for claim, raw in zip(case.reading.claims, data["reading"]["claims"]):
        raw |= {"amount_paise": engine.claim_amount(claim, case.lines), "how": engine.explain(claim, case.lines)}
    return data | {"total_paise": total, "disputed_paise": disputed, "undisputed_paise": total - disputed}


def buyer_case(case: Case) -> dict:
    """Only what the buyer should see. AI notes and unapproved amounts stay with the seller."""
    full = seller_case(case)
    reviewing = case.status in (Status.SPLIT_READY, Status.SENDING)
    view = {k: full[k] for k in ("id", "thread", "proof", "proof_file", "hold", "decision", "paid_at")}
    view |= {"status": "reviewing" if reviewing else case.status, "invoices": case.reading.invoices}
    if not reviewing:
        view |= {k: full[k] for k in ("disputed_paise", "note_to_buyer", "link_paise", "link_url")}
    return view


def create_app(settings: Settings, reader: Reader | None = None, gateway: Gateway | None = None) -> FastAPI:
    if reader is None and settings.groq_key:
        reader = GroqReader(settings.groq_key, settings.model)
    gateway = gateway or (RazorpayGateway(settings.razorpay_key_id, settings.razorpay_key_secret)
                          if settings.razorpay_key_id else SimulatedGateway())
    service = Service(Store(settings.database_path), reader, gateway)
    app = FastAPI(title="Undisputed")

    def fail(status: int):
        return lambda _request, error: JSONResponse({"detail": str(error)}, status_code=status)

    app.add_exception_handler(NotFound, fail(404))
    app.add_exception_handler(Conflict, fail(409))
    app.add_exception_handler(files.BadFile, fail(422))
    app.add_exception_handler(PaymentError, fail(502))

    # Each side has its own router and its own view of the data.
    buyer, seller = APIRouter(prefix="/api/buyer", tags=["buyer"]), APIRouter(prefix="/api/seller", tags=["seller"])

    # ---- buyer ----
    @buyer.get("/state")
    def buyer_state() -> dict:
        invoices, cases = service.snapshot()
        return {
            "seller": SELLER, "buyer": BUYER, "simulated_payments": gateway.simulated,
            "invoices": [invoice_view(i) for i in invoices], "cases": [buyer_case(c) for c in reversed(cases)],
        }

    @buyer.post("/complaints")
    def complain(body: Complaint):
        service.complain(body.message, body.viewing)
        return buyer_state()

    @buyer.post("/complaints/{case_id}/reply")
    def reply(case_id: str, body: Message):
        service.reply(case_id, body.message)
        return buyer_state()

    @buyer.post("/complaints/{case_id}/pay")
    def pay(case_id: str):
        service.simulate_payment(case_id)
        return buyer_state()

    @buyer.post("/complaints/{case_id}/proof")
    def proof(case_id: str, body: Proof):
        service.add_proof(case_id, body.message.strip(), (body.file.name, body.file.data) if body.file else None)
        return buyer_state()

    @buyer.post("/complaints/{case_id}/answer-hold")
    def answer_hold(case_id: str, body: Answer):
        service.answer_hold(case_id, body.accept)
        return buyer_state()

    @buyer.post("/complaints/{case_id}/confirm-delivery")
    def confirm(case_id: str):
        service.confirm_delivery(case_id)
        return buyer_state()

    @buyer.post("/invoices/{invoice_id}/pay")
    def pay_invoice(invoice_id: str):
        service.pay_invoice(invoice_id)
        return buyer_state()

    # ---- seller ----
    @seller.get("/state")
    def seller_state() -> dict:
        invoices, cases = service.snapshot()
        return {
            "seller": SELLER, "buyer": BUYER, "live_ai": reader is not None, "simulated_payments": gateway.simulated,
            "invoices": [invoice_view(i) for i in invoices], "cases": [seller_case(c) for c in reversed(cases)],
        }

    @seller.post("/invoices")
    def add_invoice(body: NewInvoice):
        service.add_invoice([(x.item, x.qty, round(x.rate_rupees * 100)) for x in body.lines])
        return seller_state()

    @seller.post("/complaints/{case_id}/correct")
    def correct(case_id: str, body: Claims):
        service.correct(case_id, body.claims)
        return seller_state()

    @seller.post("/complaints/{case_id}/clarify")
    def clarify(case_id: str, body: Message):
        service.clarify(case_id, body.message)
        return seller_state()

    @seller.post("/complaints/{case_id}/approve")
    def approve(case_id: str, body: Approval):
        service.approve(case_id, body.amount_paise, body.note)
        return seller_state()

    @seller.post("/complaints/{case_id}/cancel-link")
    def cancel(case_id: str):
        service.cancel_link(case_id)
        return seller_state()

    @seller.post("/complaints/{case_id}/ask-hold")
    def ask_hold(case_id: str):
        service.ask_hold(case_id)
        return seller_state()

    @seller.post("/complaints/{case_id}/settle")
    def settle(case_id: str, body: Settlement):
        service.settle(case_id, body.decision)
        return seller_state()

    @buyer.get("/complaints/{case_id}/proof-file")
    @seller.get("/complaints/{case_id}/proof-file")
    def proof_file(case_id: str):
        kind, data = service.proof_file(case_id)
        return Response(data, media_type=kind, headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"})

    app.include_router(buyer)
    app.include_router(seller)

    @app.post("/api/reset")
    def reset():
        if not gateway.simulated:
            raise Conflict("Reset is off while Razorpay test links are in use.")
        service.reset()
        return {"ok": True}

    @app.post("/api/webhooks/razorpay")
    async def webhook(request: Request, x_razorpay_signature: str = Header(""), x_razorpay_event_id: str = Header("")):
        raw = await request.body()
        if not valid_signature(raw, x_razorpay_signature, settings.razorpay_webhook_secret):
            raise HTTPException(401, "Bad signature.")
        try:
            return {"result": service.handle_webhook(x_razorpay_event_id or x_razorpay_signature, json.loads(raw))}
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(400, "Unexpected webhook body.") from error

    @app.get("/", include_in_schema=False)
    def home_page():
        return FileResponse(STATIC / "home.html")

    @app.get("/buyer", include_in_schema=False)
    def buyer_page():
        return FileResponse(STATIC / "buyer.html")

    @app.get("/seller", include_in_schema=False)
    def seller_page():
        return FileResponse(STATIC / "seller.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def __getattr__(name: str):
    """Build the app only when the server asks for it, so tests can import this file safely."""
    if name == "app":
        globals()["app"] = create_app(load_settings())
        return globals()["app"]
    raise AttributeError(name)
