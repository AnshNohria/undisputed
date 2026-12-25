// Shared by the buyer page and the seller page. Each page talks only to its own API.
// Amounts always come from the server, never from this file.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const rupees = (paise) => "₹" + (paise / 100).toLocaleString("en-IN");

async function http(side, path, body) {
  const response = await fetch(`/api/${side}${path}`, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please check the values you entered.");
  return data;
}

const DONE = ["settled", "no_dispute"];
let page;                 // the current side: { side, messages, invoices, submit, totals, afterDraw }
let state, busy = false, timer;
let shown = 0;            // which invoice is on screen
let drafts = {};          // what people typed, so a redraw never loses it
const opened = new Set(); // which <details> are open
const files = {};         // proof files chosen but not sent yet, by complaint
const played = new Set(); // animations already shown

// ---------- shared pieces ----------
const button = (label, path, extra = "") => `<button data-post="${path}" ${extra}>${label}</button>`;
const primary = (label, path, extra = "") => button(label, path, `class="primary" ${extra}`);
const at = (c, step) => `/complaints/${c.id}/${step}`;
const details = (id, head, body, cls = "") => `<details class="${cls}" data-id="${id}" ${opened.has(id) ? "open" : ""}><summary>${head}</summary>${body}</details>`;

function invoiceStatus(i) {
  if (i.case_id) return ["In a complaint", "hot"];
  if (i.credited_paise === i.total_paise) return ["Returned", ""];
  if (i.due_paise === 0) return ["Paid", "done"];
  return ["Due", ""];
}

// Plays an animation once. Later redraws show its final state.
const once = (key) => played.has(key) ? "" : (played.add(key), "play");
const stamp = (text, key) => text ? `<span class="stamp ${once(key)}">${text}</span>` : "";

// The bill, torn into the part to pay now and the part in dispute. Each piece carries its own actions.
function tornBill(c, { label, amount, stampText, now = "", held, disputed, heldStamp, later = "", joined = false, from = true }) {
  return `<div class="bill ${joined ? "joined" : once(`tear-${c.id}`)}">
    <div class="shadow"><div class="piece big-piece">${from ? `<p class="from"><span>${esc(state.seller)}</span><span>${esc(c.numbers.join(", "))}</span></p>` : ""}
      <div class="sum"><small>${label}</small><b class="amount">${rupees(amount)}</b></div>${now}${stamp(stampText, `top-${c.id}-${stampText}`)}</div></div>
    <div class="shadow small-shadow"><div class="piece small-piece"><div class="sum"><small>${held}</small><b class="amount hot">${rupees(disputed)}</b></div>${later}${stamp(heldStamp, `low-${c.id}-${heldStamp}`)}</div></div></div>`;
}

const proofView = (c) => (c.proof_file ? (c.proof_file.type === "application/pdf"
  ? `<button class="file" data-view="${c.id}"><strong>PDF</strong><span>${esc(c.proof_file.name)}</span></button>`
  : `<button class="photo" data-view="${c.id}" aria-label="Open the photo"><img data-proof="${c.id}" alt="Proof: ${esc(c.proof_file.name)}"></button>`) : "")
  + (c.proof ? `<p>“${esc(c.proof)}”</p>` : "");

const proofUrl = async (id) => window.localProofUrl ? window.localProofUrl(id) : `/api/${page.side}/complaints/${id}/proof-file`;

async function viewProof(id) {
  const c = state.cases.find((x) => x.id === id), url = await proofUrl(id), box = $("viewer-body");
  $("viewer").showModal();
  if (c.proof_file.type !== "application/pdf") box.innerHTML = `<img src="${url}" alt="${esc(c.proof_file.name)}">`;
  else if (window.localPdf) { box.textContent = "Opening the PDF…"; await window.localPdf(url, box); }
  else box.innerHTML = `<iframe src="${url}" title="${esc(c.proof_file.name)}"></iframe>`;
}

// One invoice at a time. The buttons beside the heading move to the previous or next one.
const invoiceSheets = (extra = () => "") => `${state.invoices.slice(shown, shown + 1).map((i) => {
  const [status, cls] = invoiceStatus(i);
  const note = [i.paid_paise && `${rupees(i.paid_paise)} paid`, i.credited_paise && `${rupees(i.credited_paise)} credit`, i.due_paise && `${rupees(i.due_paise)} left`].filter(Boolean).join(", ");
  return `<div class="shadow"><article class="sheet"><p class="from"><span>${esc(state.seller)}</span><span>${i.id}</span></p><small>Bill to ${esc(state.buyer)}</small>
    <ul>${i.lines.map((l) => `<li><span>${esc(l.item)}<small>${l.qty} × ${rupees(l.rate_paise)}</small></span><span>${rupees(l.qty * l.rate_paise)}</span></li>`).join("")}</ul>
    <div class="total"><span>Total</span><b>${rupees(i.total_paise)}</b></div><small>${note}</small>
    ${extra(i)}${cls === "done" || status === "Returned" ? stamp(status, `sheet-${i.id}-${status}`) : `<span class="pill ${cls}">${status}</span>`}</article></div>`;
}).join("")}`;

const invoicePager = () => `<div class="pager"><button data-move="-1" id="previous" aria-label="Previous invoice" ${shown === 0 ? "disabled" : ""}>‹</button>
  <span aria-live="polite">${state.invoices[shown].id}</span><button data-move="1" id="next" aria-label="Next invoice" ${shown === state.invoices.length - 1 ? "disabled" : ""}>›</button></div>`;

const bubble = (text, mine) => `<div class="message ${mine ? "mine" : ""}">${text}</div>`;
const caseCard = (c, title, body) => DONE.includes(c.status)
  ? details(c.id, `<span>${esc(title)}</span><small>Closed</small>`, `<div class="stack">${body}</div>`, "closed")
  : `<article class="case"><h3>${esc(title)}</h3>${body}</article>`;

// ---------- drawing and actions ----------
function draw() {
  const focus = document.activeElement?.id;
  shown = Math.min(shown, state.invoices.length - 1);
  // Both sides show the same three totals, so the two pages line up exactly.
  const sum = (f) => state.invoices.reduce((total, i) => total + f(i), 0);
  $("totals").innerHTML = [[page.paidLabel, sum((i) => i.paid_paise)], ["In complaints", sum((i) => (i.case_id ? i.due_paise : 0)), "hot"], ["Other dues", sum((i) => (i.case_id ? 0 : i.due_paise))]]
    .map(([name, value, cls = ""]) => `<div><dt>${name}</dt><dd class="${cls}">${rupees(value)}</dd></div>`).join("");
  $("main").className = `wrap ${page.side}`;
  $("main").innerHTML = `<section class="side messages" aria-label="Messages"><div class="heading"><h2>Messages</h2>${page.pager?.() ?? ""}</div>${page.messages()}</section>
    <section class="side invoices" aria-label="Invoices"><div class="heading"><h2>Invoices</h2>${invoicePager()}</div>${page.invoices()}</section>`;
  for (const [id, value] of Object.entries(drafts)) if ($(id)) $(id).value = value;
  if (focus && $(focus)) $(focus).focus({ preventScroll: true });
  page.afterDraw?.();
  document.querySelectorAll("img[data-proof]").forEach(async (img) => { img.src = await proofUrl(img.dataset.proof); });
  if (busy) document.querySelectorAll("main button").forEach((b) => (b.disabled = true));
}

const send = (path, body) => (window.localBackend ?? http)(page.side, path, body);

// If anything fails, everything typed stays in place.
async function act(path, body = {}, clear = []) {
  if (busy) return;
  const started = page;
  busy = true;
  $("error").textContent = "";
  draw();
  try {
    const next = await send(path, body);
    if (page === started) state = next;
    if (path === "/invoices") shown = state.invoices.length - 1; // show the new invoice
    clear.forEach((id) => delete drafts[id]);
  } catch (error) {
    $("error").textContent = error.message;
    $("error").scrollIntoView({ block: "center" });
  }
  busy = false;
  if (page === started) draw();
}

document.addEventListener("click", (event) => {
  if (event.target.id === "viewer" || event.target.id === "close-viewer") return $("viewer").close();
  const b = event.target.closest("button");
  if (!page || !b || b.disabled) return;
  if (page.click?.(b)) draw();
  else if (b.dataset.move) { shown += Number(b.dataset.move); draw(); }
  else if (b.dataset.view) viewProof(b.dataset.view).catch(() => { $("viewer-body").textContent = "This file could not be opened."; });
  else if (b.dataset.post) act(b.dataset.post, JSON.parse(b.dataset.body ?? "{}"));
});
document.addEventListener("input", ({ target }) => { if (page && target.id && target.type !== "file") { drafts[target.id] = target.value; page.afterDraw?.(); } });
document.addEventListener("toggle", ({ target }) => {
  if (target.dataset?.id) opened[target.open ? "add" : "delete"](target.dataset.id);
}, true);
// Large phone photos are shrunk before they are sent.
async function prepareFile(file) {
  let blob = file;
  if (file.type.startsWith("image/")) {
    const url = URL.createObjectURL(file), img = new Image();
    try {
      img.src = url;
      await img.decode();
      const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight)), canvas = document.createElement("canvas");
      if (scale < 1 || file.size > 1e6) {
        canvas.width = Math.round(img.naturalWidth * scale);
        canvas.height = Math.round(img.naturalHeight * scale);
        const pen = canvas.getContext("2d");
        pen.fillStyle = "#fff";
        pen.fillRect(0, 0, canvas.width, canvas.height);
        pen.drawImage(img, 0, 0, canvas.width, canvas.height);
        blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85)) ?? file;
      }
    } catch { /* the server checks the file and explains the problem */ }
    URL.revokeObjectURL(url);
  }
  if (blob.size > 5 * 1024 * 1024) throw new Error("The file must be 5 MB or smaller.");
  const text = await new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result);
    reader.onerror = () => fail(new Error("The file could not be read."));
    reader.readAsDataURL(blob);
  });
  return { name: file.name.slice(-200) || "proof", data: text.slice(text.indexOf(",") + 1) };
}

document.addEventListener("change", ({ target }) => {
  if (target.type !== "file" || !target.files[0]) return;
  files[target.dataset.case] = target.files[0];
  draw();
});

async function sendProof(id) {
  const note = ($(`proof-${id}`).value || "").trim(), file = files[id];
  if (!note && !file) { $("error").textContent = "Add a photo, a PDF or a note."; $("error").scrollIntoView({ block: "center" }); return; }
  let upload = null;
  try {
    upload = file ? await prepareFile(file) : null;
  } catch (error) {
    $("error").textContent = error.message;
    return;
  }
  await act(`/complaints/${id}/proof`, { message: note, file: upload }, [`proof-${id}`]);
  if (state.cases.find((c) => c.id === id)?.status !== "paid" || !$(`proof-${id}`)) delete files[id];
}

document.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target;
  if (form.dataset.sendProof) return sendProof(form.dataset.sendProof);
  if (!form.dataset.form) return page.submit?.(form);
  const field = form.elements.message;
  if (field.value.trim()) act(form.dataset.form, { message: field.value.trim(), ...page.extra?.(form) }, [field.id]);
});

// Picks up what the other side did, or a Razorpay webhook.
async function refresh() {
  if (busy || !page) return;
  const started = page, fresh = await send("/state").catch(() => null);
  if (fresh && !busy && page === started && JSON.stringify(fresh) !== JSON.stringify(state)) { state = fresh; draw(); }
}

async function startPage(next) {
  page = next;
  drafts = {};
  shown = 0;
  page.reset?.();
  opened.clear();
  clearInterval(timer);
  $("error").textContent = "";
  try {
    const first = await send("/state");
    if (page !== next) return;
    state = first;
    draw();
    timer = setInterval(refresh, 3000);
  } catch (error) {
    $("error").textContent = error.message;
  }
}
