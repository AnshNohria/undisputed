"""Data shapes. All money is in paise (whole numbers), never floats."""
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class ReadingType(StrEnum):
    SPLIT = "split"  # part of the order is disputed
    ASK = "ask"      # item or quantity is unclear
    NONE = "none"    # no open complaint
    ALL = "all"      # the whole order is rejected


class ClaimKind(StrEnum):
    COUNT = "count"        # value = pieces that are bad or missing
    RECEIVED = "received"  # value = pieces that did arrive
    RATE = "rate"          # value = agreed price per piece, in rupees
    LINE = "line"          # the whole line is disputed
    PERCENT = "percent"    # value = percent of the line that is bad


class Status(StrEnum):
    NEEDS_ANSWER = "needs_answer"  # waiting for the buyer to answer a question
    NO_DISPUTE = "no_dispute"
    REJECTED = "rejected"
    SPLIT_READY = "split_ready"    # waiting for the seller to approve
    SENDING = "sending"
    LINK_SENT = "link_sent"
    PAID = "paid"                  # undisputed part paid, disputed part still open
    REPLACING = "replacing"
    CONTESTED = "contested"
    SETTLED = "settled"


class Hold(StrEnum):
    NONE = "none"
    REQUESTED = "requested"
    DECLINED = "declined"
    HELD = "held"
    RELEASED = "released"  # to the seller
    RETURNED = "returned"  # to the buyer


class Decision(StrEnum):
    REPLACEMENT = "replacement"
    CREDIT = "credit"
    CONTEST = "contest"


class InvoiceLine(BaseModel):
    invoice: str = "INV-1"
    item: str = Field(min_length=1, max_length=120)
    qty: int = Field(gt=0, le=1_000_000)
    rate_paise: int = Field(gt=0, le=10_000_000_000)

    @property
    def total(self) -> int:
        return self.qty * self.rate_paise


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line: int
    kind: ClaimKind
    value: float
    quote: str
    issue: str


class Reading(BaseModel):
    """What the AI may return. It holds no money amounts on purpose."""
    model_config = ConfigDict(extra="forbid")
    type: ReadingType
    invoices: list[str]
    claims: list[Claim]
    question: str


class Invoice(BaseModel):
    id: str
    lines: list[InvoiceLine]
    paid_paise: int = 0
    credited_paise: int = 0
    case_id: str = ""  # the open complaint that covers this invoice

    @property
    def total(self) -> int:
        return sum(line.total for line in self.lines)

    @property
    def due(self) -> int:
        return self.total - self.paid_paise - self.credited_paise

    @property
    def untouched(self) -> bool:
        return not self.case_id and self.due == self.total


class Turn(BaseModel):
    who: str  # buyer or app
    text: str


class ProofFile(BaseModel):
    name: str
    type: str


class Case(BaseModel):
    id: str
    thread: list[Turn]
    viewing: str = ""         # the invoice on the buyer's screen, used as the default
    lines: list[InvoiceLine]  # copy of every open invoice line when the message was read
    status: Status = Status.NEEDS_ANSWER
    reading: Reading
    source: str = ""          # "ai" or "rules"
    problems: list[str] = []
    corrected: bool = False
    note_to_buyer: str = ""
    link_ref: str = Field(default_factory=lambda: uuid4().hex)
    link_id: str = ""
    link_url: str = ""
    link_paise: int = 0
    link_sent_at: float | None = None
    paid_at: float | None = None
    proof: str = ""
    proof_file: ProofFile | None = None
    hold: Hold = Hold.NONE
    decision: Decision | None = None

    @property
    def message(self) -> str:
        return "\n".join(t.text for t in self.thread if t.who == "buyer")
