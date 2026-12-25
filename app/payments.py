"""Payment links: simulated by default, or Razorpay test mode."""
import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol

import httpx


class PaymentError(Exception):
    """The text is safe to show to the seller."""


@dataclass(frozen=True)
class Link:
    id: str
    url: str


class Gateway(Protocol):
    simulated: bool

    def create_link(self, amount_paise: int, reference: str, description: str) -> Link: ...
    def cancel_link(self, link_id: str) -> None: ...


class SimulatedGateway:
    simulated = True

    def create_link(self, amount_paise: int, reference: str, description: str) -> Link:
        return Link(id=f"sim_{reference}", url="")

    def cancel_link(self, link_id: str) -> None:
        return None


class RazorpayGateway:
    simulated = False

    def __init__(self, key_id: str, key_secret: str, client: httpx.Client | None = None):
        if not key_id.startswith("rzp_test_"):
            raise ValueError("Only Razorpay test keys (rzp_test_...) are allowed in this prototype.")
        self._client = client or httpx.Client(
            base_url="https://api.razorpay.com/v1", auth=(key_id, key_secret), timeout=20)

    def _post(self, path: str, body: dict | None = None) -> dict:
        try:
            response = self._client.post(path, json=body or {})
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise PaymentError("Razorpay could not be reached. Check its dashboard before trying again.") from e
        if response.is_error:
            reason = (data.get("error") or {}).get("description") or "unknown reason"
            raise PaymentError(f"Razorpay refused the request: {reason}")
        return data

    def create_link(self, amount_paise: int, reference: str, description: str) -> Link:
        data = self._post("/payment_links", {
            "amount": amount_paise, "currency": "INR", "accept_partial": False,
            "reference_id": reference, "description": description})
        return Link(id=data["id"], url=data["short_url"])

    def cancel_link(self, link_id: str) -> None:
        self._post(f"/payment_links/{link_id}/cancel")


def valid_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Razorpay signs the raw webhook body with HMAC-SHA256."""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())
