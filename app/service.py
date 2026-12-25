"""The workflow. Each step checks the complaint is in the right state first."""
import time
from uuid import uuid4

from . import engine, files
from .models import Case, Claim, Decision, Hold, Invoice, InvoiceLine, ProofFile, Reading, ReadingType, Status, Turn
from .offline import OfflineReader
from .payments import Gateway, PaymentError
from .reader import Reader, ReaderError
from .samples import make_invoice, sample_invoices
from .store import Store

NEXT_STATUS = {
    ReadingType.SPLIT: Status.SPLIT_READY, ReadingType.ASK: Status.NEEDS_ANSWER,
    ReadingType.NONE: Status.NO_DISPUTE, ReadingType.ALL: Status.REJECTED,
}


class NotFound(Exception):
    """The text is safe to show."""


class Conflict(Exception):
    """The step is not allowed right now. The text is safe to show."""


class Service:
    def __init__(self, store: Store, reader: Reader | None, gateway: Gateway):
        self.store, self.reader, self.gateway = store, reader, gateway
        with store.transaction() as db:
            if not store.invoices(db):
                self._seed(db)
            # If the server stopped mid-send, let the seller try again. The reference is
            # unchanged, and Razorpay needs a unique one, so a retry can't add a second link.
            for case in store.all(db):
                if case.status is Status.SENDING:
                    case.status = Status.SPLIT_READY
                    store.save(db, case, "send_interrupted")

    # ---- helpers ----

    def _seed(self, db) -> None:
        for invoice in sample_invoices():
            self.store.save_invoice(db, invoice)

    def _load(self, db, case_id: str, *allowed: Status) -> Case:
        case = self.store.get(db, case_id)
        if case is None:
            raise NotFound("Complaint not found.")
        if allowed and case.status not in allowed:
            raise Conflict("This step isn't possible right now. The complaint may have moved on.")
        return case

    def _covered(self, db, case: Case) -> list[Invoice]:
        return [i for i in self.store.invoices(db) if i.id in case.reading.invoices]

    def _attach(self, db, case: Case) -> None:
        """Mark the invoices this complaint covers, so no second complaint can use them."""
        for invoice in self._covered(db, case):
            if not invoice.untouched:
                raise Conflict(f"{invoice.id} was paid or is already in another complaint.")
            invoice.case_id = case.id
            self.store.save_invoice(db, invoice)

    def _detach(self, db, case: Case) -> None:
        for invoice in self._covered(db, case):
            invoice.case_id = ""
            self.store.save_invoice(db, invoice)

    def _read(self, message: str, lines, viewing: str) -> tuple[Reading, list[str], str]:
        """Live AI first. If it is off or fails, the keyword reader steps in."""
        if self.reader:
            try:
                return *engine.check_reading(self.reader.read(message, lines, viewing), lines, message), "ai"
            except ReaderError as error:
                reading, problems = engine.check_reading(OfflineReader().read(message, lines, viewing), lines, message)
                return reading, [f"{error} Basic rules were used.", *problems], "rules"
        return *engine.check_reading(OfflineReader().read(message, lines, viewing), lines, message), "rules"

    def _apply(self, db, case: Case, reading: Reading, problems: list[str], source: str, action: str) -> None:
        case.reading, case.problems, case.source, case.corrected = reading, problems, source, False
        case.status = NEXT_STATUS[reading.type]
        case.note_to_buyer = engine.draft_note(reading, case.lines) if reading.type is ReadingType.SPLIT else ""
        if reading.type is ReadingType.ASK:
            case.thread.append(Turn(who="app", text=reading.question))
        self._attach(db, case)
        self.store.save(db, case, action, source=source, type=reading.type, problems=problems)

    # ---- both sides ----

    def snapshot(self) -> tuple[list[Invoice], list[Case]]:
        with self.store.transaction() as db:
            return self.store.invoices(db), self.store.all(db)

    def reset(self) -> None:
        with self.store.transaction() as db:
            self.store.clear(db)
            self._seed(db)

    # ---- buyer ----

    @staticmethod
    def _open_lines(invoices: list[Invoice]) -> list[InvoiceLine]:
        lines = [line for i in invoices if i.untouched for line in i.lines]
        if not lines:
            raise Conflict("There are no open invoices to write about.")
        return lines

    def complain(self, message: str, viewing: str = "") -> None:
        lines = self._open_lines(self.snapshot()[0])
        # The AI call can take seconds, so it runs outside the database transaction.
        reading, problems, source = self._read(message, lines, viewing)
        case = Case(id=uuid4().hex[:12], thread=[Turn(who="buyer", text=message)], viewing=viewing, lines=lines, reading=reading)
        with self.store.transaction() as db:
            self._apply(db, case, reading, problems, source, "complaint_read")

    def reply(self, case_id: str, message: str) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.NEEDS_ANSWER)
            case.lines = self._open_lines(self.store.invoices(db))
        turns = len(case.thread)
        case.thread.append(Turn(who="buyer", text=message))
        reading, problems, source = self._read(case.message, case.lines, case.viewing)
        with self.store.transaction() as db:
            if len(self._load(db, case_id, Status.NEEDS_ANSWER).thread) != turns:
                raise Conflict("This was already answered.")
            self._apply(db, case, reading, problems, source, "answer_read")

    def pay_invoice(self, invoice_id: str) -> None:
        if not self.gateway.simulated:
            raise Conflict("Only complaint links use Razorpay test mode here.")
        with self.store.transaction() as db:
            invoice = next((i for i in self.store.invoices(db) if i.id == invoice_id), None)
            if invoice is None:
                raise NotFound("Invoice not found.")
            if not invoice.untouched:
                raise Conflict("This invoice is already paid or in a complaint.")
            invoice.paid_paise = invoice.total
            self.store.save_invoice(db, invoice)

    def _mark_paid(self, db, case: Case, amount_paise: int) -> None:
        if amount_paise != case.link_paise:
            raise Conflict("The paid amount does not match the link.")
        disputed = engine.disputed_by_invoice(case.reading, case.lines)
        for invoice in self._covered(db, case):
            invoice.paid_paise += invoice.total - disputed[invoice.id]
            self.store.save_invoice(db, invoice)
        case.status, case.paid_at = Status.PAID, time.time()
        self.store.save(db, case, "paid", amount_paise=amount_paise)

    def simulate_payment(self, case_id: str) -> None:
        if not self.gateway.simulated:
            raise Conflict("Pay using the Razorpay test link instead.")
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.LINK_SENT)
            self._mark_paid(db, case, case.link_paise)

    def handle_webhook(self, event_id: str, body: dict) -> str:
        if body.get("event") != "payment_link.paid":
            return "ignored"
        link = body["payload"]["payment_link"]["entity"]
        with self.store.transaction() as db:
            if not self.store.first_time(db, event_id):
                return "duplicate"
            case = self.store.find_by_link(db, link["id"])
            if case is None or case.status is not Status.LINK_SENT:
                return "ignored"
            self._mark_paid(db, case, link["amount_paid"])
        return "paid"

    def add_proof(self, case_id: str, note: str, file: tuple[str, str] | None = None) -> None:
        """A note, a file (name and base64 content), or both."""
        if not note and file is None:
            raise Conflict("Add a photo, a PDF or a note.")
        data, kind = files.decode(file[1]) if file else (b"", "")
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.PAID)
            if case.proof or case.proof_file:
                raise Conflict("Proof was already sent.")
            case.proof = note
            if file:
                case.proof_file = ProofFile(name=file[0], type=kind)
                self.store.save_proof(db, case.id, kind, data)
            self.store.save(db, case, "proof_received", file=kind)

    def proof_file(self, case_id: str) -> tuple[str, bytes]:
        with self.store.transaction() as db:
            found = self.store.proof(db, case_id)
        if found is None:
            raise NotFound("There is no proof file.")
        return found

    def answer_hold(self, case_id: str, accept: bool) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.PAID, Status.CONTESTED)
            if case.hold is not Hold.REQUESTED:
                raise Conflict("The seller hasn't asked for a hold.")
            case.hold = Hold.HELD if accept else Hold.DECLINED
            self.store.save(db, case, f"hold_{case.hold}")

    def confirm_delivery(self, case_id: str) -> None:
        """Releases the hold. Without one, the buyer pays the balance at this point (simulated)."""
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.REPLACING)
            disputed = engine.disputed_by_invoice(case.reading, case.lines)
            for invoice in self._covered(db, case):
                invoice.paid_paise += disputed[invoice.id]
                self.store.save_invoice(db, invoice)
            if case.hold is Hold.HELD:
                case.hold = Hold.RELEASED
            case.status = Status.SETTLED
            self._detach(db, case)
            self.store.save(db, case, "delivery_confirmed")

    # ---- seller ----

    def add_invoice(self, items: list[tuple[str, int, int]]) -> None:
        with self.store.transaction() as db:
            last = max((int(i.id.split("-")[1]) for i in self.store.invoices(db)), default=100)
            self.store.save_invoice(db, make_invoice(f"INV-{last + 1}", items))

    def correct(self, case_id: str, claims: list[Claim]) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.SPLIT_READY)
            before = case.reading.model_dump_json()
            problems = [p for c in claims if (p := engine.claim_problem(c, case.lines, None))]
            if not 0 < len(claims) <= engine.MAX_CLAIMS:
                problems.append("Add at least one complaint.")
            if not problems and any(case.lines[c.line].invoice not in case.reading.invoices for c in claims):
                problems.append("Choose an item from the invoices in this complaint.")
            if not problems:
                reading = case.reading.model_copy(update={"claims": claims})
                total = engine.invoice_total(engine.covered(reading, case.lines))
                if not 0 < engine.disputed_amount(reading, case.lines) < total:
                    problems.append("The disputed amount must be more than zero and less than the total.")
            if problems:
                raise Conflict(" ".join(dict.fromkeys(problems)))
            case.reading, case.problems, case.corrected = reading, [], True
            case.note_to_buyer = engine.draft_note(reading, case.lines)
            self.store.add_correction(db, case, before)
            self.store.save(db, case, "corrected", claims=[c.model_dump(mode="json") for c in claims])

    def clarify(self, case_id: str, question: str) -> None:
        """The seller isn't sure the reading is right, so the buyer is asked."""
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.SPLIT_READY, Status.REJECTED)
            self._detach(db, case)
            case.reading = Reading(type=ReadingType.ASK, invoices=[], claims=[], question=question)
            case.status = Status.NEEDS_ANSWER
            case.thread.append(Turn(who="app", text=question))
            self.store.save(db, case, "clarification_asked")

    def approve(self, case_id: str, amount_paise: int, note: str) -> None:
        """Send the link. The amount the seller saw must match what the server works out."""
        with self.store.transaction() as db:
            case = self._load(db, case_id)
            if case.status is Status.LINK_SENT and case.link_paise == amount_paise:
                return  # a repeated click keeps the same link
            case = self._load(db, case_id, Status.SPLIT_READY)
            total = engine.invoice_total(engine.covered(case.reading, case.lines))
            due = total - engine.disputed_amount(case.reading, case.lines)
            if due != amount_paise:
                raise Conflict("The amount has changed. Check the split again.")
            case.status, case.link_paise, case.note_to_buyer = Status.SENDING, due, note
            self.store.save(db, case, "approved", amount_paise=due)
        try:
            link = self.gateway.create_link(due, case.link_ref, f"Undisputed amount, {', '.join(case.reading.invoices)}"[:200])
        except PaymentError as error:
            with self.store.transaction() as db:
                case.status, case.link_paise = Status.SPLIT_READY, 0
                self.store.save(db, case, "link_failed", reason=str(error))
            raise
        with self.store.transaction() as db:
            case.status, case.link_id, case.link_url, case.link_sent_at = Status.LINK_SENT, link.id, link.url, time.time()
            self.store.save(db, case, "link_sent", link_id=link.id)

    def cancel_link(self, case_id: str) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.LINK_SENT)
        self.gateway.cancel_link(case.link_id)
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.LINK_SENT)
            case.status, case.link_id, case.link_url = Status.SPLIT_READY, "", ""
            case.link_paise, case.link_sent_at, case.link_ref = 0, None, uuid4().hex
            self.store.save(db, case, "link_cancelled")

    def ask_hold(self, case_id: str) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.PAID, Status.CONTESTED)
            if case.hold is not Hold.NONE:
                raise Conflict("The buyer was already asked for a hold.")
            case.hold = Hold.REQUESTED
            self.store.save(db, case, "hold_requested")

    def settle(self, case_id: str, decision: Decision) -> None:
        with self.store.transaction() as db:
            case = self._load(db, case_id, Status.PAID, Status.REJECTED, Status.CONTESTED)
            if case.status is Status.PAID and not (case.proof or case.proof_file):
                raise Conflict("Wait for the buyer's proof first.")
            if decision is Decision.REPLACEMENT and any(c.kind == "rate" for c in case.reading.claims):
                raise Conflict("A replacement can't fix a price difference.")
            if case.hold is Hold.REQUESTED:
                case.hold = Hold.NONE
            case.decision = decision
            if decision is Decision.REPLACEMENT:
                case.status = Status.REPLACING
            elif decision is Decision.CONTEST:
                case.status = Status.CONTESTED
            else:
                disputed = engine.disputed_by_invoice(case.reading, case.lines)
                for invoice in self._covered(db, case):
                    invoice.credited_paise += disputed[invoice.id]
                    self.store.save_invoice(db, invoice)
                if case.hold is Hold.HELD:
                    case.hold = Hold.RETURNED
                case.status = Status.SETTLED
                self._detach(db, case)
            self.store.save(db, case, "decided", decision=decision)
