// The buyer page: write complaints, answer questions, pay and send proof.
const buyerBill = (c, parts) => tornBill({ id: c.id, numbers: c.invoices }, { label: "You paid", amount: c.link_paise, stampText: "Paid", held: "Being settled", disputed: c.disputed_paise, ...parts });

const proofForm = (c) => `<form data-send-proof="${c.id}">
  <label class="drop"><input type="file" id="file-${c.id}" data-case="${c.id}" accept="image/jpeg,image/png,image/webp,application/pdf">
    <strong>${files[c.id] ? esc(files[c.id].name) : "Add a photo or PDF"}</strong><small>${files[c.id] ? "Tap to choose another" : "Delivery slip, damaged pieces or price quote"}</small></label>
  <input id="proof-${c.id}" aria-label="Note" maxlength="500" placeholder="Add a note (optional)"><button class="primary">Send proof</button></form>`;

const buyerStep = {
  needs_answer: (c) => `<form data-form="${at(c, "reply")}"><label>Your answer<input id="reply-${c.id}" name="message" maxlength="500" required></label><button class="primary">Send answer</button></form>`,
  no_dispute: () => bubble("Thank you. There is no open complaint, so the invoices are still due."),
  rejected: (c) => bubble(`You have rejected ${c.invoices.join(", ")}. ${esc(state.seller)} is reviewing it.`),
  reviewing: () => `<p class="muted">Sent. ${esc(state.seller)} is checking it.</p>`,
  link_sent: (c) => bubble(esc(c.note_to_buyer)) + buyerBill(c, { label: "Pay now", stampText: "",
    now: state.simulated_payments ? primary(`Pay ${rupees(c.link_paise)}`, at(c, "pay"))
      : `<a class="button primary" href="${esc(c.link_url)}" target="_blank" rel="noopener">Pay ${rupees(c.link_paise)} (Razorpay test)</a>`,
    held: "Not included", later: `<p>Your complaint about this part stays open.</p>` }),
  paid: (c) => buyerBill(c, { heldStamp: c.hold === "held" ? "In hold" : "",
    later: (c.proof || c.proof_file ? `${proofView(c)}<p class="soft">Proof sent. ${esc(state.seller)} decides next.</p>` : proofForm(c)) + buyerHold(c) }),
  replacing: (c) => buyerBill(c, { held: "Replacement on its way", heldStamp: c.hold === "held" ? "In hold" : "",
    later: primary(c.hold === "held" ? `Confirm delivery and release ${rupees(c.disputed_paise)}` : `Confirm delivery and pay ${rupees(c.disputed_paise)}`, at(c, "confirm-delivery")) }),
  contested: (c) => c.link_paise ? buyerBill(c, { heldStamp: "Contested", later: `<p>${esc(state.seller)} disagrees. ${c.hold === "held" ? "This stays in hold until you both agree." : "This is still open."}</p>${buyerHold(c)}` })
    : `<p>${esc(state.seller)} disagrees with your complaint. It is still open.</p>`,
  settled: (c) => c.link_paise ? buyerBill(c, { joined: true, held: c.decision === "credit" ? `Taken off your bill${c.hold === "returned" ? " and returned from the hold" : ""}` : "Paid after the replacement arrived", heldStamp: c.decision === "credit" ? "Credit" : "Paid" })
    : `<p>${esc(state.seller)} accepted the return.</p>`,
};

const buyerHold = (c) => c.hold === "requested"
  ? `<div class="ask"><p>${esc(state.seller)} asks you to place ${rupees(c.disputed_paise)} in a protected hold. It comes back to you if they give credit.</p>
     <div class="row">${primary("Place in hold", at(c, "answer-hold"), `data-body='{"accept":true}'`)}${button("No", at(c, "answer-hold"), `data-body='{"accept":false}'`)}</div></div>` : "";

const buyerMessages = () => {
  const { id, untouched } = state.invoices[shown];
  return `
  <form data-form="/complaints" class="compose"><label for="complaint">Message ${esc(state.seller)}</label>
    <textarea id="complaint" name="message" rows="3" maxlength="2000" required placeholder="${untouched ? `What went wrong with ${id}?` : "What went wrong?"}"></textarea>
    <div><button class="primary">${busy ? "Reading…" : "Send"}</button></div></form>
  ${state.cases.map((c) => caseCard(c, c.invoices.join(", ") || "Your message", c.thread.map((t) => bubble(esc(t.text), t.who === "buyer")).join("") + buyerStep[c.status](c))).join("")}`;
};

const buyerInvoices = () => invoiceSheets((i) => i.untouched && state.simulated_payments ? button(`Pay ${rupees(i.total_paise)}`, `/invoices/${i.id}/pay`, `class="primary"`) : "");

const buyerPage = {
  side: "buyer",
  messages: buyerMessages,
  invoices: buyerInvoices,
  // The invoice on screen is the default, unless the message says otherwise.
  extra: (form) => (form.dataset.form === "/complaints" ? { viewing: state.invoices[shown].id } : {}),
  paidLabel: "You paid",
};
