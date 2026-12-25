"""The rules. Checks the AI's reading and does all the arithmetic.

Nothing here calls an AI, a network or a database, so it is easy to test.
"""
from decimal import ROUND_HALF_UP, Decimal

from .models import Claim, ClaimKind, InvoiceLine, Reading, ReadingType

MAX_CLAIMS = 20
FALLBACK_QUESTION = "Kis item me problem hai, aur kitne piece?"


def _paise(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _squash(text: str) -> str:
    return " ".join(text.lower().split())


def invoice_total(lines: list[InvoiceLine]) -> int:
    return sum(line.total for line in lines)


def claim_amount(claim: Claim, lines: list[InvoiceLine]) -> int:
    line, value = lines[claim.line], Decimal(str(claim.value))
    amount = {
        ClaimKind.COUNT: lambda: value * line.rate_paise,
        ClaimKind.RECEIVED: lambda: (line.qty - value) * line.rate_paise,
        ClaimKind.RATE: lambda: (line.rate_paise - value * 100) * line.qty,
        ClaimKind.LINE: lambda: Decimal(line.total),
        ClaimKind.PERCENT: lambda: line.total * value / 100,
    }[claim.kind]()
    return max(0, min(line.total, _paise(amount)))


def covered(reading: Reading, lines: list[InvoiceLine]) -> list[InvoiceLine]:
    """The lines of the invoices this complaint is about."""
    return [line for line in lines if line.invoice in reading.invoices]


def disputed_by_invoice(reading: Reading, lines: list[InvoiceLine]) -> dict[str, int]:
    """Disputed paise for each invoice the complaint covers."""
    amounts = {number: 0 for number in reading.invoices}
    if reading.type is ReadingType.ALL:
        for line in covered(reading, lines):
            amounts[line.invoice] += line.total
        return amounts
    per_line: dict[int, int] = {}
    for claim in reading.claims:
        per_line[claim.line] = per_line.get(claim.line, 0) + claim_amount(claim, lines)
    # Two complaints about one line can never exceed that line's own value.
    for i, amount in per_line.items():
        amounts[lines[i].invoice] += min(amount, lines[i].total)
    return amounts


def disputed_amount(reading: Reading, lines: list[InvoiceLine]) -> int:
    return sum(disputed_by_invoice(reading, lines).values())


def explain(claim: Claim, lines: list[InvoiceLine]) -> str:
    line, value = lines[claim.line], f"{claim.value:g}"
    return {
        ClaimKind.COUNT: f"{value} pieces × {rupees(line.rate_paise)}",
        ClaimKind.RECEIVED: f"{line.qty} billed − {value} received = {line.qty - claim.value:g} short × {rupees(line.rate_paise)}",
        ClaimKind.RATE: f"{rupees(line.rate_paise)} billed − ₹{value} agreed, on {line.qty} pieces",
        ClaimKind.LINE: f"All {line.qty} pieces × {rupees(line.rate_paise)}",
        ClaimKind.PERCENT: f"{value}% of {rupees(line.total)}",
    }[claim.kind]


def claim_problem(claim: Claim, lines: list[InvoiceLine], message: str | None) -> str | None:
    """Why this claim can't be used, or None. message=None skips the quote check."""
    if not 0 <= claim.line < len(lines):
        return "The item is not on this invoice."
    line, value = lines[claim.line], Decimal(str(claim.value))
    if message is not None:
        quote = _squash(claim.quote)
        if not quote or quote not in _squash(message):
            return "The quoted words are not in the buyer's message."
    if claim.kind in (ClaimKind.COUNT, ClaimKind.RECEIVED):
        if value != value.to_integral_value():
            return "Pieces must be a whole number."
        if claim.kind is ClaimKind.COUNT and not 0 < value <= line.qty:
            return f"Pieces affected must be between 1 and {line.qty}."
        if claim.kind is ClaimKind.RECEIVED and not 0 <= value < line.qty:
            return f"Pieces received must be between 0 and {line.qty - 1}."
    if claim.kind is ClaimKind.RATE and not 0 < value * 100 < line.rate_paise:
        return "The agreed rate must be above zero and below the billed rate."
    if claim.kind is ClaimKind.PERCENT and not 0 < value <= 100:
        return "The percentage must be between 1 and 100."
    return None


def _ask(question: str = "") -> Reading:
    return Reading(type=ReadingType.ASK, invoices=[], claims=[], question=question.strip()[:300] or FALLBACK_QUESTION)


def check_reading(reading: Reading, lines: list[InvoiceLine], message: str) -> tuple[Reading, list[str]]:
    """Return a safe reading. Anything doubtful becomes a question to the buyer."""
    known = list(dict.fromkeys(line.invoice for line in lines))
    if reading.type is ReadingType.ASK:
        return _ask(reading.question), []
    if any(number not in known for number in reading.invoices):
        return _ask(), ["The invoice number is not one of the open invoices."]
    if reading.type is ReadingType.NONE:
        return Reading(type=reading.type, invoices=[], claims=[], question=""), []
    if reading.type is ReadingType.ALL:
        invoices = reading.invoices or (known if len(known) == 1 else [])
        if not invoices:
            return _ask(f"Kaunsa invoice reject hai: {', '.join(known)}?"), []
        return Reading(type=reading.type, invoices=invoices, claims=[], question=""), []

    if not 0 < len(reading.claims) <= MAX_CLAIMS:
        return _ask(), ["The reading has no usable complaint."]
    problems = [p for c in reading.claims if (p := claim_problem(c, lines, message))]
    if problems:
        return _ask(), problems
    mentioned = {*reading.invoices, *(lines[c.line].invoice for c in reading.claims)}
    safe = reading.model_copy(update={"invoices": [n for n in known if n in mentioned], "question": ""})
    if not 0 < disputed_amount(safe, lines) < invoice_total(covered(safe, lines)):
        return _ask(), ["There is no undisputed amount left to request."]
    return safe, []


def rupees(paise: int) -> str:
    """3720000 -> ₹37,200 and 10000050 -> ₹1,00,000.50 (Indian grouping)."""
    whole, part = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail]) + (f".{part:02d}" if part else "")


def draft_note(reading: Reading, lines: list[InvoiceLine]) -> str:
    issues = " and ".join(f"{c.issue.lower()} on {lines[c.line].item.lower()} ({lines[c.line].invoice})" for c in reading.claims)
    disputed = disputed_amount(reading, lines)
    return (f"Namaste, {issues} noted. We are checking {rupees(disputed)} separately. "
            f"Please pay the remaining {rupees(invoice_total(covered(reading, lines)) - disputed)} today using this link.")
