"""Checks the Groq request and error handling against a fake server. No real API call is made."""
import json

import httpx
import pytest

from app.reader import GroqReader, ReaderError
from app.samples import sample_lines

LINES = sample_lines()
GOOD = {"type": "split", "invoices": ["INV-101"], "question": "", "claims": [
    {"line": 2, "kind": "count", "value": 7, "quote": "7 tray", "issue": "Bent"}]}


def reader(status, body, seen=None):
    def handler(request):
        if seen is not None:
            seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(status, json=body)

    client = httpx.Client(base_url="https://api.groq.com/openai/v1", transport=httpx.MockTransport(handler))
    return GroqReader("x", "test-model", client)


def answer(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def test_reads_a_message_and_sends_a_strict_schema():
    seen = {}
    reading = reader(200, answer(json.dumps(GOOD)), seen).read("7 tray mude hue hain", LINES, "INV-101")
    assert reading.claims[0].line == 2 and seen["path"] == "/openai/v1/chat/completions"
    assert json.loads(seen["messages"][1]["content"])["buyer_messages"] == "7 tray mude hue hain"
    assert json.loads(seen["messages"][1]["content"])["invoice_on_screen"] == "INV-101"
    sent = seen["response_format"]["json_schema"]
    assert sent["strict"] is True
    # Strict mode needs every field required and no extra fields.
    for part in (sent["schema"], sent["schema"]["$defs"]["Claim"]):
        assert part["additionalProperties"] is False and set(part["required"]) == set(part["properties"])


@pytest.mark.parametrize("status,body,text", [
    (401, {}, "key"), (429, {}, "busy"), (400, {}, "GROQ_MODEL"), (500, {}, "reached"),
    (200, answer('{"type": "spl'), "unusable"), (200, {}, "unusable"), (200, answer(None), "unusable"),
])
def test_failures_become_plain_messages(status, body, text):
    with pytest.raises(ReaderError, match=text):
        reader(status, body).read("x", LINES)
