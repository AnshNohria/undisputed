"""Measure how often messages are read correctly.

    python -m eval.run_eval eval/synthetic.jsonl --reader rules
    python -m eval.run_eval eval/friends.csv --reader groq

CSV files use the three sample invoices and need the columns
message, expected_type, expected_disputed_rupees (leave the last blank for ask).
"""
import argparse
import csv
import json
import math
from pathlib import Path

from app import engine
from app.config import load_settings
from app.models import InvoiceLine
from app.reader import GroqReader, ReaderError
from app.offline import OfflineReader
from app.samples import sample_lines

from .rules import RuleReader


def load(path: Path) -> list[dict]:
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = [r | {"lines": sample_lines()} for r in csv.DictReader(f) if r["message"].strip()]
    else:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        for row in rows:
            row["lines"] = [InvoiceLine.model_validate(x) for x in row["lines"]]
    for number, row in enumerate(rows, 1):
        row["expected_type"] = row["expected_type"].strip().lower()
        if row["expected_type"] not in ("split", "ask", "none", "all"):
            raise SystemExit(f"Row {number}: expected_type must be split, ask, none or all.")
        amount = str(row.get("expected_disputed_rupees") or "").replace(",", "").strip()
        if row["expected_type"] == "split" and not amount:
            raise SystemExit(f"Row {number}: a split needs expected_disputed_rupees.")
        row["expected_paise"] = round(float(amount) * 100) if row["expected_type"] == "split" else None
    return rows


def interval(right: int, total: int) -> tuple[float, float]:
    """95% Wilson interval: how far the true score could be from this one."""
    z, p = 1.96, right / total
    middle, spread = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (middle - spread) / (1 + z * z / total), (middle + spread) / (1 + z * z / total)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--reader", choices=["rules", "offline", "groq"], default="rules")
    args = parser.parse_args()
    settings = load_settings()
    if args.reader == "groq" and not settings.groq_key:
        raise SystemExit("Add GROQ_API_KEY to .env first.")
    reader = {"rules": RuleReader, "offline": OfflineReader}.get(
        args.reader, lambda: GroqReader(settings.groq_key, settings.model))()

    rows = load(args.file)
    if not rows:
        raise SystemExit("The file has no messages.")
    right = wrong_amount = asked = failed = 0
    for number, row in enumerate(rows, 1):
        try:
            reading, _ = engine.check_reading(reader.read(row["message"], row["lines"]), row["lines"], row["message"])
        except ReaderError as error:
            failed += 1
            print(f"{number:>3} NOT READ  {error}")
            continue
        amount = engine.disputed_amount(reading, row["lines"]) if reading.type == "split" else None
        correct = reading.type == row["expected_type"] and amount == row["expected_paise"]
        right += correct
        wrong_amount += reading.type == "split" and not correct
        asked += reading.type == "ask" and not correct
        if not correct:
            got = f"{reading.type} {engine.rupees(amount) if amount is not None else ''}".strip()
            want = f"{row['expected_type']} {engine.rupees(row['expected_paise']) if row['expected_paise'] is not None else ''}".strip()
            print(f"{number:>3} WRONG  got {got}, expected {want}: {row['message']}")

    low, high = interval(right, len(rows))
    print(f"\nCorrect: {right} of {len(rows)} ({right / len(rows):.0%}, 95% range {low:.0%} to {high:.0%})")
    print(f"Wrong amount offered: {wrong_amount}   Asked when it didn't need to: {asked}   Not read: {failed}")


if __name__ == "__main__":
    main()
