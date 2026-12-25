"""A very simple keyword reader. It is the baseline that the AI has to beat."""
import re

from app.models import Claim, InvoiceLine, Reading


class RuleReader:
    def read(self, message: str, lines: list[InvoiceLine]) -> Reading:
        text = message.lower()
        if "reject" in text:
            return Reading(type="all", invoices=[], claims=[], question="")
        number = re.search(r"(\d+)(%?)", text)
        for i, line in enumerate(lines):
            words = [w for w in re.findall(r"[a-z]+", line.item.lower()) if len(w) > 2 and w not in ("steel", "ceramic", "glass", "serving")]
            if number and any(w in text for w in words):
                kind = "percent" if number[2] else "count"
                return Reading(type="split", invoices=[line.invoice], question="", claims=[
                    Claim(line=i, kind=kind, value=int(number[1]), quote=number[0], issue="Complaint")])
        return Reading(type="ask", invoices=[], claims=[], question="")
