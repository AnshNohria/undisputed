// The seller page: check what AI found, approve links and settle disputes.
const VALUE_LABEL = { count: "Pieces affected", received: "Pieces received", rate: "Agreed rate (₹)", percent: "Percent affected" };
function kindOf(c) {
  const { type, claims } = c.reading;
  if (type === "split") return [...new Set(claims.map((x) => x.issue))].join(" and ");
  return { ask: "Unclear", none: "No complaint", all: "Whole order rejected" }[type];
}

const sellerBill = (c, parts) => tornBill({ id: c.id, numbers: c.reading.invoices }, { label: "Paid to you", amount: c.undisputed_paise, stampText: "Paid", held: "Disputed", disputed: c.disputed_paise, ...parts });
const reasons = (c) => c.reading.claims.map((x) => `<p>${esc(c.lines[x.line].item)}<small>${esc(x.how)}</small></p>`).join("");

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
  const options = [
    ["replacement", "Send replacement", c.hold === "held" ? `${amount} is released to you after delivery` : `The buyer pays ${amount} after delivery`, rate],
    ["credit", c.status === "rejected" ? "Accept the return" : "Give credit", c.hold === "held" ? `${amount} goes back to the buyer` : `Take ${amount} off the bill`, false],
    ["contest", "Contest", "Disagree and keep it open", c.status === "contested"],
  ];
  return `<div class="stack options">${options.map(([id, name, text, off]) => button(`<strong>${name}</strong><small>${text}</small>`,
    at(c, "settle"), `data-body='{"decision":"${id}"}' ${off || wait ? "disabled" : ""}`)).join("")}</div>${wait ? `<p class="soft">You can decide once the buyer sends proof.</p>` : ""}`;
};

const sellerHold = (c) => c.hold === "none" ? `<div class="row">${button(`Ask for a protected hold of ${rupees(c.disputed_paise)}`, at(c, "ask-hold"))}</div>`
  : `<p class="soft">${{ requested: "Waiting for the buyer to answer the hold request.", declined: "The buyer said no to the hold. You can still settle.", held: `${rupees(c.disputed_paise)} is in protected hold.` }[c.hold]}</p>`;

const sellerStep = {
  needs_answer: (c) => `<p>AI wasn't sure, so it asked the buyer:</p>${bubble(esc(c.thread.at(-1).text), true)}<p class="muted">Waiting for an answer. No link can go out yet.</p>`,
  no_dispute: () => `<p>Nothing is disputed. Follow up on the normal due date.</p>`,
  rejected: (c) => `<p>All ${rupees(c.disputed_paise)} is disputed, so no payment link is offered.</p>${decisions(c)}<div class="row">${clarify(c)}</div>`,
  split_ready: (c) => `<form data-approve="${c.id}">${sellerBill(c, { label: "Collect now", stampText: "", later: reasons(c),
      now: `<button class="primary big">Approve ${rupees(c.undisputed_paise)} link</button>` })}
    ${details(`note-box-${c.id}`, "<span>Message to the buyer</span>", `<textarea id="note-${c.id}" aria-label="Message to the buyer" rows="5" maxlength="1000">${esc(c.note_to_buyer)}</textarea>`)}</form>
    ${details(`fix-${c.id}`, "<span>Something wrong? Fix it</span>", `<form data-correct="${c.id}">${c.reading.claims.map((x, i) => claimForm(c, x, i)).join("")}<div class="row"><button>Save my changes</button>${clarify(c)}</div></form>`)}`,
  sending: () => `<p>Creating the payment link.</p>`,
  link_sent: (c) => sellerBill(c, { label: "Link sent to the buyer", stampText: "", now: button("Cancel the link", at(c, "cancel-link")), later: reasons(c) }),
  paid: (c) => sellerBill(c, { heldStamp: c.hold === "held" ? "In hold" : "", later: `${reasons(c)}${proofView(c) ? `<div class="proof"><small>Buyer's proof</small>${proofView(c)}</div>` : ""}${sellerHold(c)}${decisions(c)}` }),
  replacing: (c) => sellerBill(c, { held: "Send the pieces again", heldStamp: c.hold === "held" ? "In hold" : "", later: `${reasons(c)}<p class="soft">The buyer confirms when they arrive.</p>` }),
  contested: (c) => c.reading.type === "all" ? `<p>You disagreed with this complaint. When you both agree, choose how to close it.</p>${decisions(c)}`
    : sellerBill(c, { heldStamp: "Contested", later: `${reasons(c)}${proofView(c)}<p class="soft">When you both agree, choose how to close it.</p>${sellerHold(c)}${decisions(c)}` }),
  settled: (c) => c.reading.type === "all" ? `<p>${c.decision === "credit" ? `Return accepted. ${rupees(c.disputed_paise)} was credited.` : "Closed. The replacement arrived and the bill is paid."}</p>`
    : sellerBill(c, { joined: true, held: c.decision === "credit" ? "Credit given" : "Collected after the replacement", heldStamp: c.decision === "credit" ? "Credit" : "Paid", later: reasons(c) }),
};

const sourceLine = (c) => `<p class="small muted">${c.corrected ? "Corrected by you." : c.source === "ai" ? "Detected by AI." : "Detected by basic rules."} ${c.problems.map(esc).join(" ")}</p>`;

// Fills the same space as the buyer's message box.
const summary = () => {
  const yours = state.cases.filter((c) => ["split_ready", "rejected"].includes(c.status) || (c.status === "paid" && (c.proof || c.proof_file))).length;
  const theirs = state.cases.filter((c) => ["needs_answer", "link_sent", "replacing"].includes(c.status) || (c.status === "paid" && !c.proof && !c.proof_file)).length;
  return `<div class="compose"><p class="title">${state.cases.length ? "Complaints" : "All clear"}</p>
    <div class="counts"><p><b>${yours}</b>need you</p><p><b>${theirs}</b>with the buyer</p></div>
    <p class="muted">${state.cases.length ? `Messages from ${esc(state.buyer)}, already sorted.` : `When ${esc(state.buyer)} reports a problem, it appears here already sorted.`}</p></div>`;
};

const sellerMessages = () => summary() + state.cases.map((c) => caseCard(c, kindOf(c), `${quoted(c)}${sourceLine(c)}${sellerStep[c.status](c)}`)).join("");

const sellerInvoices = () => `${invoiceSheets((i) => (i.untouched ? `<p class="waiting">Waiting for payment</p>` : ""))}
  ${details("new-invoice", "<span>Add an invoice</span>", `<form data-invoice class="paper"><div class="new-line soft"><span>Item</span><span>Qty</span><span>Rate (₹)</span></div>
    ${[0, 1, 2].map((i) => `<div class="new-line"><input id="item-${i}" aria-label="Item ${i + 1}" maxlength="120"><input id="qty-${i}" aria-label="Quantity ${i + 1}" type="number" min="1"><input id="rate-${i}" aria-label="Rate ${i + 1}" type="number" min="0.01" step="0.01"></div>`).join("")}
    <button class="primary">Send invoice</button></form>`)}`;

// An edited but unsaved split must not be approved.
function lockApprove() {
  for (const form of document.querySelectorAll("[data-correct]")) {
    const edited = Object.keys(drafts).some((id) => id.startsWith(`line-${form.dataset.correct}`) || id.startsWith(`value-${form.dataset.correct}`));
    document.querySelector(`[data-approve="${form.dataset.correct}"] button`).disabled = edited;
  }
}

function submitSeller(form) {
  const id = form.dataset.correct ?? form.dataset.approve, c = state.cases.find((x) => x.id === id);
  if (form.dataset.approve) {
    act(at(c, "approve"), { amount_paise: c.undisputed_paise, note: $(`note-${id}`).value.trim() || c.note_to_buyer }, [`note-${id}`]);
  } else if (form.dataset.correct) {
    const claims = c.reading.claims.map(({ kind, quote, issue, value }, i) => ({
      kind, quote, issue, line: Number($(`line-${id}-${i}`).value), value: Number($(`value-${id}-${i}`)?.value ?? value) }));
    act(at(c, "correct"), { claims }, [`note-${id}`, ...claims.flatMap((_, i) => [`line-${id}-${i}`, `value-${id}-${i}`])]);
  } else {
    const rows = [0, 1, 2].map((i) => [$(`item-${i}`).value.trim(), Number($(`qty-${i}`).value), Number($(`rate-${i}`).value)]).filter((r) => r[0] || r[1] || r[2]);
    act("/invoices", { lines: rows.map(([item, qty, rate_rupees]) => ({ item, qty, rate_rupees })) }, [0, 1, 2].flatMap((i) => [`item-${i}`, `qty-${i}`, `rate-${i}`]));
  }
}

const sellerPage = {
  side: "seller",
  messages: sellerMessages,
  invoices: sellerInvoices,
  submit: submitSeller,
  afterDraw: lockApprove,
  paidLabel: "Collected",
};
