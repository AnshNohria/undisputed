"""Keyword reader, used when live AI is off or fails.

It handles common wording only. When unsure it asks, and the same safety checks run after it.
The hosted demo has a JavaScript copy of these rules.
"""
import re

from .models import Claim, InvoiceLine, Reading

NUMBERS = {"ek dozen": "12", "aadha dozen": "6", "paanch": "5", "aath": "8", "das": "10", "barah": "12", "pandrah": "15", "bees": "20"}
OLD = r"last order|pichl|previous order|replace kar di"
DAMAGE = r"toot|tut|kharab|damage|brok|leak|scratch|crack|bent|mude|chip|dent|defect"
SHORT = r"\bkam\b|missing|short|nahi mil|nahi aay"
WRONG = r"galat|wrong"
RATE = r"\brate\b|price|bhav"
WHOLE = r"\bpur[ae]\b|\bpoor[ae]\b|\bsab\b|\bsaar[ae]\b|\ball\b|whole|entire"
CASH = r"cash|paise nahi|tarikh|next week|payment kal|sahi hai|theek hai|no issue"
SKIP = {"steel", "set", "large", "small"}


def _words(item: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", item.lower()) if len(w) > 2 and w not in SKIP]


def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", re.sub(r"inv[- ]?\d+", " ", text))]


class OfflineReader:
    def read(self, message: str, lines: list[InvoiceLine], viewing: str = "") -> Reading:
        known = list(dict.fromkeys(line.invoice for line in lines))
        whole_text = message.lower()

        def result(kind, invoices=(), claims=(), question=""):
            return Reading(type=kind, invoices=list(invoices), claims=list(claims), question=question)

        def named(text):
            return [n for n in known if n.lower().replace("-", "") in re.sub(r"[- ]", "", text)]

        def matches(text):
            """Lines whose name fits. A colour or a second word breaks a tie."""
            scored = [(sum(w in text for w in _words(line.item)), i) for i, line in enumerate(lines)]
            best = max((s for s, _ in scored), default=0)
            return [i for s, i in scored if s and s == best]

        parts = [p.strip() for p in re.split(r"[.!?\n](?!\d)|,| aur | and ", message) if p.strip()]
        parts = [p for p in parts if not re.search(OLD, p.lower())]
        current = " ".join(parts).lower()
        if re.search(r"reject|wapas le", current) and re.search(WHOLE, current):
            return result("all", named(whole_text) or [n for n in known if n == viewing])

        claims, invoice, waiting = [], None, False
        for part in parts:
            text = part.lower()
            for word, digit in NUMBERS.items():
                text = re.sub(rf"\b{word}\b", digit, text)
            if named(text):
                invoice = named(text)[-1]
            issue = ("Wrong price" if re.search(RATE, text) else "Damaged" if re.search(DAMAGE, text)
                     else "Wrong item" if re.search(WRONG, text) else "Short delivery" if re.search(SHORT, text) else "")
            arrived = re.search(r"(\d+)\s*(?:hi|only|\w+ hi)\s+(?:\w+ )?(?:mil|aay|aai|receiv|pahunch)", text)
            if arrived:
                issue = "Short delivery"
            numbers = _numbers(text)
            if not issue and not (waiting and numbers and matches(text)):
                continue

            found = matches(text)
            wanted = [invoice] if invoice else named(whole_text)
            if len(found) != 1 and wanted:
                found = [i for i in found if lines[i].invoice in wanted] or found
            if len(found) > 1:  # try clues from the rest of the conversation
                found = [i for i in matches(whole_text) if i in found] or found
            if len(found) > 1:
                found = [i for i in found if lines[i].qty in numbers and len(numbers) > 1] or found
            if len(found) > 1:  # otherwise assume the invoice on screen
                found = [i for i in found if lines[i].invoice == viewing] or found
            if len(found) != 1:
                if not found:
                    waiting = True
                    continue
                options = " ya ".join(f"{lines[i].item} ({lines[i].invoice})" for i in found[:4])
                return result("ask", question=f"Kaunsa item hai: {options}?")

            line = lines[found[0]]
            percent = re.search(r"(\d+)\s*(?:%|percent)", text)
            if issue == "Wrong price":
                lower = [n for n in numbers if n * 100 < line.rate_paise and n * 100 > line.rate_paise * 0.4]
                kind, value = ("rate", lower[0]) if lower else ("", 0)
            elif percent:
                kind, value = "percent", float(percent[1])
            elif arrived:
                kind, value = "received", float(arrived[1])
            elif re.search(WHOLE, text) and not numbers:
                kind, value = "line", 0
            else:
                kind, value = ("count", numbers[-1]) if numbers else ("", 0)
            if not kind:
                waiting = True
                continue
            claims.append(Claim(line=found[0], kind=kind, value=value, quote=part, issue=issue or "Complaint"))
            waiting = False

        if claims:
            return result("split", {lines[c.line].invoice for c in claims}, claims)
        if not waiting and re.search(CASH, current):
            return result("none")
        return result("ask", question="Kis invoice ke kaunse item me problem hai, aur kitne piece?")
