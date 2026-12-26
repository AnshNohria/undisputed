// The seller page: check what AI found, approve links and settle disputes.
// Every step fits on one screen: one complaint at a time, and its forms open in place of the bill.
let current = null; // the complaint on screen
let beside = "";    // the invoice last shown beside it, so an answer that names the invoice brings it up
let browsing = null; // a complaint the seller opened with the arrows, which stays on screen
let panel = "";     // the form that is open: "note" or "fix"

const needsYou = (c) => ["split_ready", "rejected"].includes(c.status) || (c.status === "paid" && !!(c.proof || c.proof_file));
const openPanel = (name, label) => `<button class="link" data-panel="${name}">${label}</button>`;
const VALUE_LABEL = { count: "Pieces affected", received: "Pieces received", rate: "Agreed rate (₹)", percent: "Percent affected" };
function kindOf(c) {
  const { type, claims } = c.reading;
  if (type === "split") return [...new Set(claims.map((x) => x.issue))].join(" and ");
  return { ask: "Unclear", none: "No complaint", all: "Whole order rejected" }[type];
}

const sellerBill = (c, parts) => tornBill({ id: c.id, numbers: c.reading.invoices }, { label: "Paid to you", amount: c.undisputed_paise, stampText: "Paid", from: false, held: "Disputed", disputed: c.disputed_paise, ...parts });
const reasons = (c) => `<div class="reasons">${c.reading.claims.map((x) => `<p>${esc(c.lines[x.line].item)}<small>${esc(x.how)}</small></p>`).join("")}</div>`;

function quoted(c) {
  let html = esc(c.thread.filter((t) => t.who === "buyer").map((t) => t.text).join("\n"));
  for (const claim of c.reading.claims) {
    const quote = esc(claim.quote);
    const i = quote ? html.toLowerCase().indexOf(quote.toLowerCase()) : -1;
    if (i >= 0) html = `${html.slice(0, i)}<mark>${html.slice(i, i + quote.length)}</mark>${html.slice(i + quote.length)}`;
  }
  return bubble(html);
}

const claimForm = (c, claim, i) => `
  <div class="claim" data-claim="${i}"><strong>${esc(claim.issue)}</strong>
  <div class="fields"><label>Item<select name="line" id="line-${c.id}-${i}">${c.lines.map((l, n) => c.reading.invoices.includes(l.invoice)
    ? `<option value="${n}" ${n === claim.line ? "selected" : ""}>${esc(l.item)} (${l.invoice})</option>` : "").join("")}</select></label>
  ${claim.kind === "line" ? "" : `<label>${VALUE_LABEL[claim.kind]}<input name="value" id="value-${c.id}-${i}" type="number" min="0" step="any" value="${claim.value}"></label>`}</div></div>`;

const clarify = (c) => button("Ask the buyer to clarify", at(c, "clarify"), `data-body='${esc(JSON.stringify({ message: "Kaunsa invoice, kaunsa item aur kitne piece? Please confirm." }))}'`);

const decisions = (c) => {
  const amount = rupees(c.disputed_paise), rate = c.reading.claims.some((x) => x.kind === "rate"), wait = c.status === "paid" && !c.proof && !c.proof_file;
  if (wait) return `<p class="soft">You can decide once the buyer sends proof.</p>`;
  const options = [
    ["replacement", "Replace", c.hold === "held" ? "Released on delivery" : "Paid on delivery", rate],
    ["credit", c.status === "rejected" ? "Accept the return" : "Give credit", c.hold === "held" ? `${amount} goes back` : `${amount} off the bill`, false],
    ["contest", "Contest", "Keep it open", c.status === "contested"],
  ];
  return `<div class="options">${options.map(([id, name, text, off]) => button(`<strong>${name}</strong><small>${text}</small>`,
    at(c, "settle"), `data-body='{"decision":"${id}"}' ${off ? "disabled" : ""}`)).join("")}</div>`;
};

const sellerHold = (c) => c.hold === "none" ? `<div class="row">${button(`Ask for a protected hold`, at(c, "ask-hold"), `class="link"`)}</div>`
  : c.hold === "held" ? "" : `<p class="soft">${{ requested: "Waiting for the buyer to answer the hold request.", declined: "The buyer said no to the hold. You can still settle." }[c.hold]}</p>`;

const sellerStep = {
  needs_answer: (c) => `<p>This wasn't clear, so the buyer was asked:</p>${bubble(esc(c.thread.at(-1).text), true)}<p class="muted">Waiting for an answer. No link can go out yet.</p>`,
  no_dispute: () => `<p>Nothing is disputed. Follow up on the normal due date.</p>`,
  rejected: (c) => `<p>All ${rupees(c.disputed_paise)} is disputed, so no payment link is offered.</p>${decisions(c)}<div class="row">${clarify(c)}</div>`,
  split_ready: (c) => panel === "fix" ? `<form class="paper" data-correct="${c.id}">${c.reading.claims.map((x, i) => claimForm(c, x, i)).join("")}<div class="row"><button class="primary">Save my changes</button>${openPanel("", "Back")}${clarify(c)}</div></form>`
    : panel === "note" ? `<div class="paper stack"><label>Message to the buyer<textarea id="note-${c.id}" rows="6" maxlength="1000">${esc(c.note_to_buyer)}</textarea></label><div class="row">${openPanel("", "Done")}</div></div>`
    : `<form data-approve="${c.id}">${sellerBill(c, { label: "Collect now", stampText: "", later: reasons(c), now: `<button class="primary big">Approve ${rupees(c.undisputed_paise)} link</button>` })}</form>
      <div class="row">${openPanel("fix", "Something wrong? Fix it")}${openPanel("note", "Message to the buyer")}</div>`,
  sending: () => `<p>Creating the payment link.</p>`,
  link_sent: (c) => sellerBill(c, { label: "Link sent to the buyer", stampText: "", now: button("Cancel the link", at(c, "cancel-link")), later: reasons(c) }),
  paid: (c) => sellerBill(c, { heldStamp: c.hold === "held" ? "In hold" : "", later: `${reasons(c)}${proofView(c) ? `<div class="proof" aria-label="Buyer's proof">${proofView(c)}</div>` : ""}${decisions(c)}${sellerHold(c)}` }),
  replacing: (c) => sellerBill(c, { held: "Send the pieces again", heldStamp: c.hold === "held" ? "In hold" : "", later: `${reasons(c)}<p class="soft">The buyer confirms when they arrive.</p>` }),
  contested: (c) => c.reading.type === "all" ? `<p>You disagreed with this complaint. When you both agree, choose how to close it.</p>${decisions(c)}`
    : sellerBill(c, { heldStamp: "Contested", later: `${reasons(c)}${proofView(c) ? `<div class="proof">${proofView(c)}</div>` : ""}${decisions(c)}<p class="soft">Choose one when you both agree.</p>${sellerHold(c)}` }),
  settled: (c) => c.reading.type === "all" ? `<p>${c.decision === "credit" ? `Return accepted. ${rupees(c.disputed_paise)} was credited.` : "Closed. The replacement arrived and the bill is paid."}</p>`
    : sellerBill(c, { joined: true, held: c.decision === "credit" ? "Credit given" : "Collected after the replacement", heldStamp: c.decision === "credit" ? "Credit" : "Paid", later: reasons(c) }),
};

const sourceLine = (c) => `${c.corrected ? "Corrected by you" : c.source === "ai" ? "Detected by AI" : ""}`;
// The fallback to keyword rules is kept in the log, not shown here.
const notes = (c) => c.problems.filter((x) => !x.endsWith("Basic rules were used."));

// Puts the complaint's invoice beside it.
function showInvoice(c) {
  beside = c?.reading.invoices[0] ?? "";
  const i = state.invoices.findIndex((x) => x.id === beside);
  if (i >= 0) shown = i;
}

// Stays on the same complaint, but moves to a new one that needs the seller if this one doesn't.
function currentCase() {
  const now = state.cases.find((c) => c.id === current), next = state.cases.find(needsYou) ?? (DONE.includes(now?.status) ? state.cases.find((c) => !DONE.includes(c.status)) : undefined);
  const show = now && (needsYou(now) || !next || browsing === now.id) ? now : next ?? now ?? state.cases[0];
  if (show?.id !== current) { current = show?.id ?? null; panel = ""; showInvoice(show); }
  else if (show && (show.reading.invoices[0] ?? "") !== beside) showInvoice(show);
  return show;
}

const sellerPager = () => {
  currentCase();
  const i = state.cases.findIndex((c) => c.id === current), last = state.cases.length - 1;
  return last < 1 ? "" : `<div class="pager"><button data-case="${i - 1}" id="previous-case" aria-label="Previous complaint" ${i === 0 ? "disabled" : ""}>‹</button>
    <span aria-live="polite">${i + 1} of ${last + 1}</span><button data-case="${i + 1}" id="next-case" aria-label="Next complaint" ${i === last ? "disabled" : ""}>›</button></div>`;
};

const sellerMessages = () => {
  const c = state.cases.find((x) => x.id === current);
  if (!c) return `<div class="compose"><p class="title">All clear</p><p class="muted">When ${esc(state.buyer)} reports a problem, it appears here already sorted.</p></div>`;
  return `<article class="case"><div class="case-head"><h3>${esc(kindOf(c))}</h3><span>${esc(c.reading.invoices.join(", "))}${sourceLine(c) && `<small>${sourceLine(c)}</small>`}</span></div>${quoted(c)}${notes(c).length ? `<p class="small muted">${notes(c).map(esc).join(" ")}</p>` : ""}${sellerStep[c.status](c)}</article>`;
};

const sellerInvoices = () => `${invoiceSheets((i) => (i.untouched ? `<p class="waiting">Waiting for payment</p>` : ""))}
  ${details("new-invoice", "<span>Add an invoice</span>", `<form data-invoice class="paper"><div class="new-line soft"><span>Item</span><span>Qty</span><span>Rate (₹)</span></div>
    ${[0, 1, 2].map((i) => `<div class="new-line"><input id="item-${i}" aria-label="Item ${i + 1}" maxlength="120"><input id="qty-${i}" aria-label="Quantity ${i + 1}" type="number" min="1"><input id="rate-${i}" aria-label="Rate ${i + 1}" type="number" min="0.01" step="0.01"></div>`).join("")}
    <button class="primary">Send invoice</button></form>`)}`;

function clickSeller(b) {
  if (b.dataset.case) { current = state.cases[b.dataset.case].id; browsing = current; panel = ""; showInvoice(state.cases[b.dataset.case]); return true; }
  if (b.dataset.panel === undefined) return false;
  // Leaving the correction form without saving drops the edits, so the bill on screen is always the saved one.
  if (panel === "fix") for (const id of Object.keys(drafts)) if (/^(line|value)-/.test(id)) delete drafts[id];
  panel = b.dataset.panel;
  return true;
}

async function submitSeller(form) {
  const id = form.dataset.correct ?? form.dataset.approve, c = state.cases.find((x) => x.id === id);
  if (form.dataset.approve) {
    act(at(c, "approve"), { amount_paise: c.undisputed_paise, note: drafts[`note-${id}`]?.trim() || c.note_to_buyer }, [`note-${id}`]);
  } else if (form.dataset.correct) {
    const claims = c.reading.claims.map(({ kind, quote, issue, value }, i) => ({
      kind, quote, issue, line: Number($(`line-${id}-${i}`).value), value: Number($(`value-${id}-${i}`)?.value ?? value) }));
    await act(at(c, "correct"), { claims }, [`note-${id}`, ...claims.flatMap((_, i) => [`line-${id}-${i}`, `value-${id}-${i}`])]);
    if (!$("error").textContent) { panel = ""; draw(); }
  } else {
    const rows = [0, 1, 2].map((i) => [$(`item-${i}`).value.trim(), Number($(`qty-${i}`).value), Number($(`rate-${i}`).value)]).filter((r) => r[0] || r[1] || r[2]);
    await act("/invoices", { lines: rows.map(([item, qty, rate_rupees]) => ({ item, qty, rate_rupees })) }, [0, 1, 2].flatMap((i) => [`item-${i}`, `qty-${i}`, `rate-${i}`]));
    if (!$("error").textContent) { opened.delete("new-invoice"); draw(); }
  }
}

const sellerPage = {
  side: "seller",
  messages: sellerMessages,
  invoices: sellerInvoices,
  submit: submitSeller,
  pager: sellerPager,
  click: clickSeller,
  reset: () => { current = browsing = null; beside = ""; panel = ""; },
  paidLabel: "Collected",
};
