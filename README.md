# Undisputed

When a buyer holds a whole invoice over a small complaint, Undisputed splits the bill. The seller collects the undisputed part now and settles the rest separately.

There are two separate pages, each with its own API:

| Side | Page | API | Does |
|---|---|---|---|
| Buyer, Gupta Kitchen Store | `/buyer` | `/api/buyer/...` | Writes complaints, answers questions, pays, sends proof |
| Seller, Ramesh Steelware | `/seller` | `/api/seller/...` | Checks the split, approves links, settles disputes |

Both pages show messages on the left and invoices on the right (stacked on a phone). The seller sees one complaint at a time, so an ordinary step fits on one laptop screen. The invoice on the buyer's screen is the default for a new message, unless the message names another invoice or an item found only there.

The buyer's API never returns the AI's notes, or the split before the seller approves it.

The recorded demo uses the keyword rules. The Groq reader and Razorpay test links are connected in code but have not been run live yet.

| Submission | Link |
|---|---|
| Prototype | https://anshnohria.github.io/undisputed/ |
| Product note | [submission/product-note.pdf](submission/product-note.pdf) |
| Demo video, 89 seconds | [submission/demo-video.mp4](submission/demo-video.mp4) |
| Pitch deck | [submission/pitch-deck.pptx](submission/pitch-deck.pptx) |
| AI build log | [BUILD_LOG.md](BUILD_LOG.md) |

Concept prototype for the Razorpay AI APM assignment, Track 1. It is not a Razorpay product, and all sample data is made up.

## Run it

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 and choose a side, or open these in two tabs:

- Buyer: http://127.0.0.1:8000/buyer
- Seller: http://127.0.0.1:8000/seller

Each page updates by itself when the other side does something. It works without any keys. In that case basic keyword rules read the messages. "Detected by AI" appears on a complaint only when Groq read it, and `python demo.py` prints which one was used.

To clear everything: `curl -X POST http://127.0.0.1:8000/api/reset`, or stop the server and delete `undisputed.db`.

| To turn on | Add to `.env` |
|---|---|
| Live AI reading | `GROQ_API_KEY` (and `GROQ_MODEL`, if you want another model) |
| Razorpay test links | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` (test keys only) |
| Automatic "paid" updates | `RAZORPAY_WEBHOOK_SECRET`, and a public URL for `/api/webhooks/razorpay` subscribed to `payment_link.paid` |

## Fastest way to try it

Open https://anshnohria.github.io/undisputed/ or `index.html` in a browser. Nothing to install. **See all 12 cases** walks through missing, damaged and wrongly priced items, unclear messages, a wrong reading, a cancelled link, disagreements, a refused hold, a rejected order and a message with no complaint.

It is the same product with the server logic running in the browser. Keyword rules read the messages, and payments are simulated. The Python app below is the full version.

## Play the demo

```bash
python demo.py            # plays the full story in the terminal and checks each step
python demo.py --watch    # opens both pages; press Enter to move one step at a time
```

It starts its own server with temporary data, so `undisputed.db` is not touched. Payments are always simulated.

## How it works

```
buyer writes     -> reader.py (AI)  -> type of complaint, invoice, item, quantity, exact quote
                    (offline.py if live AI is off or fails)
                 -> engine.py       -> checks the reading, works out the money
seller approves  -> payments.py     -> one link for the undisputed part
buyer pays, sends proof
seller may ask for a protected hold on the disputed part
seller decides   -> replacement, credit or contest
```

- **No complaint types to pick.** The type and the invoice are detected from the buyer's own words. One message can cover several invoices.
- **AI reads, code calculates.** The AI's answer has no field for a money amount.
- **Doubt becomes a question to the buyer.** A made-up quote, an unknown item or an impossible quantity never leads to a link.
- **The seller approves every link.** The server also checks that the approved amount is still right.
- **One link per approval.** Repeated clicks and retries don't create a second one.
- **Everything is logged,** including seller corrections, which can become new test messages.

| File | Job |
|---|---|
| `app/engine.py` | Rules and arithmetic, in paise |
| `app/reader.py` | Prompt and Groq API call |
| `app/offline.py` | Keyword rules used without live AI |
| `app/service.py` | Workflow and allowed steps |
| `app/payments.py` | Simulated or Razorpay test links, webhook signature |
| `app/files.py` | Checks proof files: JPG, PNG, WebP or PDF, up to 5 MB |
| `app/store.py` | SQLite tables and action log |
| `app/main.py` | Web API |
| `app/static/buyer.*`, `seller.*` | The two pages, with `common.js` shared |

## Test it

```bash
python -m pytest
python -m eval.run_eval eval/synthetic.jsonl --reader rules     # simple baseline
python -m eval.run_eval eval/synthetic.jsonl --reader offline   # the app's keyword rules
python -m eval.run_eval eval/fresh.csv --reader offline         # the same rules on new wording
python -m eval.run_eval eval/fresh.csv --reader groq            # needs an API key
```

`synthetic.jsonl` has 30 made-up messages, and the keyword rules were tuned on the same style, so scores on it are flattering. On `fresh.csv`, 20 messages worded in new ways, they get only 5 right, which is the case for using AI. Both sets were written with Claude's help.

For an honest number, ask other people to write messages about the three sample invoices, put them in `eval/friends.csv`, and run:

```bash
python -m eval.run_eval eval/friends.csv --reader groq
```

`expected_type` is `split`, `ask`, `none` or `all`.

## Known limits

- Proof files are stored for the seller to look at. The AI doesn't read them, and they aren't scanned for viruses.
- The two sides are separate, but there is no login. Anyone who knows an address can open it, so run it on your own computer only.
- The protected hold is simulated. A real one needs a licensed partner and a compliance check, and the app would never hold money itself.
- If both sides never agree, contested money stays open. There is no time limit or neutral reviewer yet.
- Payments outside a complaint, and the balance after a replacement, are simulated.
- Messages stay inside the app. Nothing is sent on WhatsApp or email.
- GST credit notes are not created. Prices are treated as including GST.
- It can't tell whether a complaint is true.
