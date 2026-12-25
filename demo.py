"""Plays the whole demo by itself and checks every step.

    python demo.py            quick check in the terminal
    python demo.py --watch    opens both pages and moves one step each time you press Enter

It uses its own temporary data, so your undisputed.db is never touched. Payments are always simulated.
Messages are read by Groq if GROQ_API_KEY is in .env, otherwise by the basic keyword rules.
"""
import argparse
import base64
import os
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

import httpx

# A tiny valid PNG that stands in for a photo of the delivery slip.
PHOTO = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
FIRST = "100 bottle likha hai par 88 hi mile, payment hold"
VAGUE = "kuch piece damage hain"
failed = 0


def rupees(paise: int) -> str:
    whole = str(paise // 100)
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return "₹" + (f"{head},{tail}" if head else tail)


def check(name: str, ok: bool, seen: object = "") -> None:
    global failed
    failed += not ok
    print(f"   {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  (got: {seen})"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def play(web: httpx.Client, step) -> None:
    def post(side: str, path: str, body: dict | None = None) -> dict:
        response = web.post(f"/api/{side}{path}", json=body or {})
        response.raise_for_status()
        return response.json()

    def seller() -> dict:
        return web.get("/api/seller/state").json()

    def invoice(number: str) -> dict:
        return next(i for i in seller()["invoices"] if i["id"] == number)

    step(f'Buyer writes: "{FIRST}"')
    seen_by_buyer = post("buyer", "/complaints", {"message": FIRST, "viewing": "INV-101"})["cases"][0]
    case = seller()["cases"][0]
    at = f"/complaints/{case['id']}"
    print(f"   Read by: {'Groq AI' if case['source'] == 'ai' else 'basic keyword rules'}")
    for claim in case["reading"]["claims"]:
        print(f"   {claim['how']}")
    check("Disputed part is ₹3,720", case["disputed_paise"] == 372_000, rupees(case["disputed_paise"]))
    check("Undisputed part is ₹96,280", case["undisputed_paise"] == 9_628_000, rupees(case["undisputed_paise"]))
    check("Buyer can't see the split before the seller approves", "disputed_paise" not in seen_by_buyer)

    step("Seller approves the ₹96,280 link")
    wrong = web.post(f"/api/seller{at}/approve", json={"amount_paise": 10_000_000, "note": case["note_to_buyer"]})
    check("A link for the wrong amount is refused", wrong.status_code == 409, wrong.status_code)
    sent = post("seller", f"{at}/approve", {"amount_paise": case["undisputed_paise"], "note": case["note_to_buyer"]})["cases"][0]
    check("Link sent for ₹96,280", (sent["status"], sent["link_paise"]) == ("link_sent", 9_628_000), sent["status"])

    step("Buyer pays ₹96,280")
    post("buyer", f"{at}/pay")
    check("₹96,280 collected while ₹3,720 stays open", (invoice("INV-101")["paid_paise"], invoice("INV-101")["due_paise"]) == (9_628_000, 372_000), invoice("INV-101"))

    step("Buyer sends a photo of the delivery slip")
    post("buyer", f"{at}/proof", {"message": "Delivery slip me 88 likha hai", "file": {"name": "delivery-slip.png", "data": PHOTO}})
    photo = web.get(f"/api/seller{at}/proof-file")
    check("Seller can open the same photo", photo.content == base64.b64decode(PHOTO), photo.status_code)

    step("Seller gives credit for the 12 missing bottles")
    done = post("seller", f"{at}/settle", {"decision": "credit"})["cases"][0]
    check("Complaint closed, nothing left due on INV-101", (done["status"], invoice("INV-101")["due_paise"]) == ("settled", 0), done["status"])

    step(f'Buyer writes something unclear: "{VAGUE}"')
    post("buyer", "/complaints", {"message": VAGUE, "viewing": "INV-102"})
    case = seller()["cases"][0]
    at = f"/complaints/{case['id']}"
    print(f'   It asks: "{case["thread"][-1]["text"]}"')
    check("It asks the buyer instead of guessing", case["status"] == "needs_answer", case["status"])
    early = web.post(f"/api/seller{at}/approve", json={"amount_paise": 100, "note": "x"})
    check("No link can go out yet", early.status_code == 409, early.status_code)

    step('Buyer answers: "5 water jug"')
    post("buyer", f"{at}/reply", {"message": "5 water jug"})
    case = seller()["cases"][0]
    check("Now it splits INV-102: ₹34,700 now, ₹2,300 disputed", (case["undisputed_paise"], case["disputed_paise"]) == (3_470_000, 230_000), case["status"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Plays the Undisputed demo and checks every step.")
    parser.add_argument("--watch", action="store_true", help="open both pages and wait for Enter before each step")
    watch = parser.parse_args().watch
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # so ₹ prints on Windows
    port, number = free_port(), 0
    address = f"http://127.0.0.1:{port}"

    def step(text: str) -> None:
        nonlocal number
        number += 1
        print(f"\n{number}. {text}")
        if watch:
            input("   Press Enter to do this step ")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        env = os.environ | {"DATABASE_PATH": str(Path(folder) / "demo.db"), "RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": ""}
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                                  cwd=Path(__file__).parent, env=env)
        try:
            with httpx.Client(base_url=address, timeout=60) as web:
                for _ in range(100):
                    try:
                        web.get("/").raise_for_status()
                        break
                    except httpx.HTTPError:
                        if server.poll() is not None:
                            print("The server could not start. Run: pip install -r requirements.txt")
                            return 1
                        time.sleep(0.2)
                else:
                    print("The server took too long to start.")
                    return 1
                if watch:
                    print(f"Buyer page:  {address}/buyer\nSeller page: {address}/seller")
                    webbrowser.open(f"{address}/buyer")
                    webbrowser.open(f"{address}/seller")
                try:
                    play(web, step)
                except (httpx.HTTPError, KeyError, IndexError) as error:
                    check("The demo ran to the end", False, repr(error))
                print("\n" + (f"{failed} check(s) FAILED." if failed else "Everything works."))
                if watch:
                    input("Press Enter to close the demo ")
        except (KeyboardInterrupt, EOFError):
            print("\nStopped.")
        finally:
            server.terminate()
            server.wait(10)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
