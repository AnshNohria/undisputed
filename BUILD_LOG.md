# Undisputed: AI build log

Track 1: Recover and Grow with AI. Ansh Nohria, BITS Pilani

I made the product decisions. Claude did the execution: code, tests, research and drafts. It also suggested options, and I chose between them.

**[Try the prototype](https://anshnohria.github.io/undisputed/)** · [Code](https://github.com/AnshNohria/undisputed)

## 1. AI tools and models

| Tool | Model | Used for | Status |
|---|---|---|---|
| Claude app | Claude Opus 5.6 | Idea options, research, code, tests, design, first drafts of every document | Used throughout |
| Groq API | `openai/gpt-oss-120b` | The product's message reader | Connected in code. **Not run on live messages yet** |
| Kokoro | v1.0, open voice model | Computer-generated voice in the video | Used |
| Whisper | small.en | Checking that the video's words are clear | Used |

Other tools: Python, FastAPI, SQLite, Playwright (browser tests and screen recording) and ffmpeg. Razorpay Payment Links (test mode) is connected in code but has not been run live.

## 2. Key prompts and workflow

**How I worked:** ask for options, compare them, choose one, then build. For the documents and the video I asked for a plan first, and nothing was built until I approved it. After each change, Claude reran the tests.

Prompts that changed the project (my words, spelling lightly corrected):

| Prompt | What it changed |
|---|---|
| "Now test these ideas with small data and tell me" | The idea was chosen after a test, not from a description |
| "Make 2 endpoints, one seller, one buyer, don't mix" | Two separate pages with separate APIs |
| "The invoice being viewed is the default unless specified otherwise" | Buyers don't have to type an invoice number |
| "Allow image and PDF as proof, not only text" | Proof upload |
| "Make a demo using commands, then execute the demo and check whether it is working or not" | `demo.py`, which checks itself in 11 places |
| "Read Razorpay's documents on how to write a product note first, tell me, then I will approve and you build it" | A note based on how Razorpay's own product managers write |
| "Generate a prototype which shows all the cases" | 12 guided cases |

**The prompt inside the product** is in [`app/reader.py`](app/reader.py). It asks for the complaint type, invoice, item, quantity and the buyer's exact words, in a strict format. There is no field for money. [`app/engine.py`](app/engine.py) then checks the answer and does the maths.

## 3. AI output I rejected or corrected

**Rejected: complaint-type buttons.** Claude's first version had a row of buttons named after complaint types, such as "Short delivery" and "Wrong price". Each one loaded a ready-made message with a saved answer. I had them removed. Real buyers write freely, and one message can hold two problems, so the app must work out the type from the words. Now it does, and an unclear message gets a question.

**Rejected: a seller page redesign.** I asked for no scrolling. Claude also changed the header and sizes, so the page jumped when I switched between buyer and seller. I had it put back to match the buyer page exactly, with only the complaint made compact.

**Corrected: a wrong reading.** For "lunch box 10 kam nikle aur 3 toote hue the", the keyword rules find the 10 missing boxes but not the 3 broken ones. They get ₹2,750 instead of ₹3,575. This is why the seller can fix a reading and must approve every link. It is one of the 12 cases in the prototype.

## 4. What AI did and what I decided

| Area | AI did | I decided |
|---|---|---|
| Idea | Listed problems, tested two directions on data | Which to combine, how far to narrow, and the final choice |
| Product rules | Proposed: code sets every amount, ask when unsure, seller approves | To keep all three |
| Features | Wrote all the code | Free-text complaints, several invoices, two separate sides, protected hold, photo and PDF proof |
| Design | Drew the options and built them | Indian and familiar, light theme, one screen, nothing on the page that a real user doesn't need |
| Reason for AI | Measured the keyword rules | Buyers in India write in Hinglish, each in their own way |
| Documents and video | First drafts | Structure, length, the two video examples, and what to cut |

## 5. Limits, risks and checks

**Known limits**

- The AI reader has not been tested on live messages. The demo, video and guided cases use keyword rules.
- All shops, invoices and messages are made up. Payments, delivery and the protected hold are simulated.
- A real protected hold needs a licensed partner.
- There is no login, and the app can't tell whether a complaint is true.
- I have not spoken to suppliers yet. How they handle this today, and the inputs in the business case, are my assumptions.

**Biggest risk:** buyers may hold back the undisputed part too, to bargain.

**How it was checked**

| Check | Result |
|---|---|
| Automated tests | 81 pass |
| Self-checking demo (`python demo.py`) | 11 of 11 checks pass |
| 12 guided cases, laptop and phone sizes | All finish with no errors |
| Keyword rules on 30 familiar messages | 28 correct |
| Keyword rules on 20 newly worded messages | 5 correct, 1 wrong amount offered, most others asked a question |
| AI reader | Not measured yet |

Both message sets were written with Claude, and the rules were tuned on wording like the first set, so 28 is flattering. **Next:** 100 real messages and 10 supplier interviews.

## 6. Full log

**DECIDED** is me. Everything else was carried out with AI. Times are IST, from file and message records. A blank time means the order is known but not the exact minute.

### 22 Dec: Finding the idea

| Time | Who | Entry |
|---|---|---|
| 12:49 | **DECIDED** | **Read the brief and went with Track 1, Recover and Grow.** |
| &nbsp; | **DECIDED** | **Took two ideas from Claude’s list, joined them, and had the two strongest directions compared.** |
| 17:29 | TESTED | Claude ran both on retail data and simulated payments. |
| &nbsp; | **DECIDED** | **The payments idea was too wide. I cut it to one narrow problem.** |
| 17:41 | TESTED | Claude ran the last two options on small data. |
| &nbsp; | **DECIDED** | **Chose Undisputed: collect the part of a bill nobody is arguing about.** |
| 17:54 | BUILT | First clickable version, then a working Python app with tests. 13 minutes after the last test. |
| &nbsp; | **DECIDED** | **Kept three safety rules Claude proposed: code sets every amount, ask when unsure, and the seller approves every link.** |

### 24 Dec: Shaping the product

| Time | Who | Entry |
|---|---|---|
| 11:41 | **DECIDED** | **Add a protected hold, so disputed money is safe while it gets settled.** |
| &nbsp; | BUILT | Hold flow, as a concept only. A real one needs a licensed partner. |
| 11:58 | **DECIDED** | **No complaint-type buttons. Buyers write normally. Support several invoices and give the seller a side too.** |
| &nbsp; | BUILT | Message reading, several invoices and the seller’s screen. |
| 16:20 | **DECIDED** | **Split buyer and seller into separate pages. A message is about the invoice on screen. Use Groq models. Remove labels and shortcuts that real users would not need.** |
| 16:48 | BUILT | Two pages, a Groq reader, and keyword rules as backup. |
| &nbsp; | FIXED | I hit a 404 on the home page. Claude added a start page. |

### 25 Dec: Polish, proof and submission

| Time | Who | Entry |
|---|---|---|
| 13:49 | **DECIDED** | **Accept photos and PDFs as proof. Make it look Indian and familiar. Light theme, not dark.** |
| 14:01 | BUILT | File upload and an account-book design. |
| 14:51 | **DECIDED** | **The seller should not have to scroll. Later: both pages must match in size.** |
| 15:11 | **DECIDED** | **The demo must run by itself and prove that it works.** |
| 15:23 | BUILT | One-screen seller page and a demo command with 11 checks. |
| 15:52 | **DECIDED** | **Show the keyword rules version in the demo.** |
| 16:24 | TESTED | Rules read 28 of 30 familiar messages, but 5 of 20 in new wording. |
| 17:07 | **DECIDED** | **Study how Razorpay writes product notes before writing mine.** |
| 17:14 | **DECIDED** | **Approved the plan, with a shorter deck. It went from 9 slides to 6.** |
| 17:22 | **DECIDED** | **Set the reason for AI: buyers in India write in Hinglish, each in their own way.** |
| 17:26 | **DECIDED** | **Video: two full examples, include the hold, start and end on the buyer’s screen.** |
| 17:38 | BUILT | Note, deck and a 90-second narrated video. |
| &nbsp; | FIXED | The recording showed the wrong invoice beside a complaint. Fixed and recorded again. |

### 26 Dec: Submission

| Time | Who | Entry |
|---|---|---|
| 19:13 | **DECIDED** | **Turn the build log into a real log.** |
| 20:09 | **DECIDED** | **The prototype must show every case, not only the two in the video.** |
| 20:23 | BUILT | 12 guided cases on the real buyer and seller pages. |
| 20:31 | TESTED | Checked every file against the submission form. Rewrote this log in markdown and the deck as a PowerPoint file. |
