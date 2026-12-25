import pytest

from app.engine import check_reading, claim_amount, disputed_amount, disputed_by_invoice, rupees
from app.models import Claim, Reading
from app.offline import OfflineReader
from app.samples import EXAMPLES, sample_invoices, sample_lines

LINES = sample_lines()
MESSAGE = "Bill me 100 bottle likha hai par 88 hi mile"


def claim(kind="received", value=88, line=0, quote="88 hi mile"):
    return Claim(line=line, kind=kind, value=value, quote=quote, issue="Short delivery")


def split(*claims):
    return Reading(type="split", invoices=["INV-101"], claims=list(claims), question="")


@pytest.mark.parametrize("kind,value,expected", [
    ("received", 88, 372_000), ("count", 12, 372_000), ("rate", 300, 100_000), ("rate", 309.5, 5_000),
    ("line", 0, 3_100_000), ("percent", 12.5, 387_500),
])
def test_claim_amount(kind, value, expected):
    assert claim_amount(claim(kind, value), LINES) == expected


def test_two_claims_on_one_line_never_exceed_the_line():
    assert disputed_amount(split(claim("line", 0), claim("count", 50)), LINES) == LINES[0].total


@pytest.mark.parametrize("bad", [
    claim(quote="80 hi mile"), claim(quote=" "), claim(line=9), claim(line=-1), claim(value=100), claim(value=-1),
    claim("count", 700), claim("count", 0), claim("count", 2.5), claim("rate", 310), claim("rate", 0), claim("percent", 101),
])
def test_unsafe_reading_becomes_a_question(bad):
    reading, problems = check_reading(split(bad), LINES, MESSAGE)
    assert reading.type == "ask" and reading.claims == [] and reading.question and problems


def test_split_must_have_a_claim_and_leave_something_to_collect():
    everything = split(*[claim("line", 0, i) for i in range(3)])
    for reading in (split(), everything):
        assert check_reading(reading, LINES, MESSAGE)[0].type == "ask"


def test_unknown_invoice_number_becomes_a_question():
    reading = split(claim()).model_copy(update={"invoices": ["INV-999"]})
    assert check_reading(reading, LINES, MESSAGE)[0].type == "ask"


def test_rejecting_without_a_number_asks_when_several_invoices_are_open():
    everything = Reading(type="all", invoices=[], claims=[], question="")
    assert check_reading(everything, LINES, MESSAGE)[0].type == "ask"
    assert check_reading(everything, LINES[:3], MESSAGE)[0].invoices == ["INV-101"]


@pytest.mark.parametrize("message,kind,by_invoice", list(zip(EXAMPLES, ["split", "ask", "split", "split", "split", "none", "all"], [
    {"INV-101": 372_000}, {}, {"INV-103": 100_000}, {"INV-101": 180_000, "INV-102": 184_000}, {"INV-101": 357_500}, {}, {"INV-103": 4_400_000}])))
def test_keyword_reader_detects_the_type_and_invoice(message, kind, by_invoice):
    reading, problems = check_reading(OfflineReader().read(message, LINES), LINES, message)
    assert reading.type == kind and not problems and disputed_by_invoice(reading, LINES) == by_invoice


def test_an_answer_clears_up_an_unclear_message():
    message = "14 bottle leak kar rahi hain\nred wali"
    reading, _ = check_reading(OfflineReader().read(message, LINES), LINES, message)
    assert reading.invoices == ["INV-102"] and disputed_amount(reading, LINES) == 434_000


def test_main_invoice_is_one_lakh():
    assert sample_invoices()[0].total == 10_000_000


@pytest.mark.parametrize("paise,text", [(0, "₹0"), (99_900, "₹999"), (10_000_000, "₹1,00,000"), (1_234_567_850, "₹1,23,45,678.50")])
def test_rupees(paise, text):
    assert rupees(paise) == text
