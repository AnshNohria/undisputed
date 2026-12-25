"""Three made-up invoices from Ramesh Steelware to Gupta Kitchen Store."""
from .models import Invoice, InvoiceLine

SELLER, BUYER = "Ramesh Steelware", "Gupta Kitchen Store"


def make_invoice(number: str, items: list[tuple[str, int, int]]) -> Invoice:
    return Invoice(id=number, lines=[InvoiceLine(invoice=number, item=i, qty=q, rate_paise=p) for i, q, p in items])


def sample_invoices() -> list[Invoice]:
    return [
        make_invoice("INV-101", [("Steel bottle, blue", 100, 31000), ("Lunch box", 120, 27500), ("Serving tray", 100, 36000)]),
        make_invoice("INV-102", [("Steel bottle, red", 60, 31000), ("Water jug", 40, 46000)]),
        make_invoice("INV-103", [("Casserole", 50, 64000), ("Spoon set", 80, 15000)]),
    ]


def sample_lines() -> list[InvoiceLine]:
    return [line for invoice in sample_invoices() for line in invoice.lines]


# Used by the tests.
EXAMPLES = [
    "INV-101 me 100 bottle likha hai par 88 hi mile. Payment hold pe hai.",
    "14 bottle leak kar rahi hain, payment nahi hoga abhi.",
    "Casserole ka rate 620 final hua tha, bill me 640 laga hai. Sahi karo tab payment hoga.",
    "INV-101 me 5 tray toote hain aur INV-102 me 4 jug kam aaye. Dono ka payment rok diya hai.",
    "Last order me 22 lunch box toote the wo settle ho gaya. Is baar 13 lunch box toote hain.",
    "Maal ek dum sahi hai, abhi cash tight hai. 12 tarikh tak kar dunga.",
    "INV-103 pura reject hai, quality sample jaisi nahi. Sab wapas le jao.",
]
