"use strict";
// ---- words

const COLUMNS = {sent: ["Sent", "No task is waiting for an answer."], working: ["In progress", "Nothing is in progress."], blocked: ["Needs you", "No one is waiting for you."], done: ["Finished", "Nothing is finished yet."]};
const STATE = {sent: "no answer yet", read: "has read it", working: "working", blocked: "stuck", done: "done", changes: "asks for changes", answered: "answered"};
const TRUST = {signed: ["signed", "good"], none: ["not signed", "wait"], bad: ["bad signature", "bad"], unknown: ["no key yet", "wait"]};
const NOTE = {old: "It answers an earlier message, so it does not count.", taken: "Another agent had already taken this task, so it does not count.",
  seat: "This agent or role was not asked, so it does not count.", fields: "Something is missing in its header, so it does not count.",
  sealed: "This round is sealed. The answer came before the seals were opened, so it does not count.", seal: "It does not fit the seal that was sent before, so it does not count."};
const ALARM = {changed: "changed after it was sent", missing: "deleted", forged: "uses your name, but was not sent from this page", badsig: "the signature does not match", unsafe: "cannot be read safely"};
const ROUND = {
  question: ["Question", "Everyone gives an independent view.", "What do you want to ask?"],
  proposals: ["Proposals", "Everyone says how to do it, how well it suits them and how much effort it takes. Nobody starts the work.", "What should be done?"],
  compare: ["Vote", "Everyone reads the proposals and votes for one.", "What should they look at when they compare?"],
  agree: ["Agreement", "Everyone says yes or no to these exact lines. They count only if all say yes.", "Up to 5 lines, up to 160 characters each"]};
const RESULT = {yes: ["Agreed by all", "good"], no: ["Not agreed", "bad"], open: ["Not decided yet", "soft"]};
const ERROR = {BAD_FIELD: "Something is missing, too long or does not match.", SECRET_LIKE: "This text looks like it contains a password or key. Remove it and try again.",
  NO_THREAD: "The thread folder cannot be opened. Check that the drive is connected.", BUSY: "The folder is busy. Try again in a moment.",
  IO_ERROR: "The computer could not save the file. Check disk space and try again.", ALREADY_CLOSED: "This is already closed.", NO_TASK: "This task or discussion cannot be found.",
  NOT_FOUND: "This message cannot be found.", REQUEST_USED: "This was already sent with other text. Close this window and start again.", PAUSED: "All work is stopped. Choose Go on first.",
  NO_PROPOSALS: "A vote needs at least two proposals.", NOT_COUNTED: "This answer would not count. Check the fields.", UNSAFE_PATH: "The folder was replaced or is a link. Nothing was written.",
  CHANGED: "This message was changed after it was sent, so its text is not shown.", LOG_DAMAGED: "The page's own list of messages was changed by something else. Do not rely on this page until you know why.",
  KEY_REFUSED: "This key was used before by another agent or was stopped. Ask the agent for a new key.", NO_SSH_KEYGEN: "OpenSSH is not installed, so nothing can be signed.",
  SIGNING_FAILED: "OpenSSH could not sign. Nothing was sent.", TOO_LONG: "The text is too long for this program.",
  NO_PROGRAM: "This program was not found on this computer.", TEXT_CHANGED: "The text changed after you saw it, so nothing was sent. Close this window and look again.", PROGRAM_BUSY: "Another call is still running. Wait for it.", PROGRAM_TIME: "The program did not answer in time.", PROGRAM_FAILED: "The program stopped with an error.",
  PROGRAM_FORMAT: "The program answered, but not with the fields that this round needs.", PROGRAM_SIGN_IN: "The program is not signed in to your account.", TEXT_HIDDEN: "Message text is hidden by this thread's settings.", OFFLINE: "AgentHub is not running. Start it again from its shortcut."};
const HOLD = "This can only ask for local work that can be undone. Publishing, spending, deleting and sending outside wait for your approval in the agent's own chat.";

// ---- small tools

const KEY = document.querySelector("meta[name=key]").content, $ = s => document.querySelector(s);
const mem = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; } };
const cap = s => s.charAt(0).toUpperCase() + s.slice(1), id = () => crypto.randomUUID(), why = r => ERROR[r.error] || r.error;
const clean = s => s.replace(/^\d{4}[A-Z]? *[-:]? */, ""), plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
let tab = "tasks", data = null, problem = "", thread = mem("agenthub-thread"), shown = "", reading = null, talking = null, words = new Map(), opened = new Set(), count = 80, search = "", order = "votes";

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else if (k === "class") el.className = v; else if (k === "value") el.value = v; else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(4).filter(kid => kid !== null && kid !== undefined && kid !== false && kid !== ""));
  return el;
}
const button = (text, onclick, kind) => h("button", {type: "button", class: kind, onclick}, text);
const soft = (...kids) => h("span", {class: "soft"}, ...kids), row = (...kids) => h("div", {class: "row"}, ...kids);
const agentOf = seat => seat.split("/")[0], color = seat => "c" + (agentOf(seat) === data.owner ? 0 : 1 + data.agents.indexOf(agentOf(seat)) % 6);
const nameOf = seat => { const [a, role] = seat.split("/"); return cap(a) + (role ? ` (${role.replace(/-/g, " ")})` : ""); };
const who = seat => h("span", {class: "who " + color(seat)}, nameOf(seat));
function span(ms) { const m = Math.floor(ms / 60000); return m < 1 ? "less than a minute" : m < 60 ? m + " min" : m < 2880 ? Math.floor(m / 60) + " h" : Math.floor(m / 1440) + " days"; }
const ago = ms => Date.now() - ms < 60000 ? "just now" : span(Date.now() - ms) + " ago";
const day = ms => new Date(ms).toLocaleString([], {weekday: "short", hour: "2-digit", minute: "2-digit"});
const late = x => x.due && x.state !== "done" && x.state !== "yours" && h("span", {class: x.late ? "wait" : "soft"}, x.late ? `late by ${span(Date.now() - x.due)}` : `needed by ${day(x.due)}`);
const clock = ms => new Date(ms).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});

async function call(op, args = {}) {
  try {
    const r = await fetch("/api/" + op, {method: "POST", headers: {"X-Key": KEY, "Content-Type": "application/json"}, body: JSON.stringify(args)});
    if (r.status === 403) { location.reload(); return {ok: false, error: "OFFLINE"}; }
    return await r.json();
  } catch { return {ok: false, error: "OFFLINE"}; }
}
function toast(text) { const el = $("#toast"); el.textContent = text; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => el.hidden = true, 3000); }
async function texts(names) {
  const missing = names.filter(n => n && !words.has(n));
  if (missing.length) {
    const r = await call("texts", {thread, names: missing.slice(0, 200)});
    if (r.ok) Object.entries(r.texts).forEach(([n, v]) => words.set(n, v)); else missing.forEach(n => words.set(n, {body: why(r), text: why(r), failed: true}));
  }
  return names.map(n => words.get(n));
}
async function refresh(force) {
  const r = await call("view", {...(thread && {thread}), count, words: search}), up = r.error !== "OFFLINE";
  $("#link").textContent = up ? "Running" : "Not connected"; $("#link").className = up ? "" : "bad";
  if (r.ok) { data = r; thread = r.thread; problem = Object.keys(r.wrong).length ? "A finished step could not be passed on: " + Object.values(r.wrong).map(e => ERROR[e.split(":")[0]] || e).join(" ") : ""; } else if (up) problem = why(r);
  const key = JSON.stringify([data && {...data, log: 0}, problem, Math.floor(Date.now() / 60000)]);
  if (!force && (key === shown || stage.playing)) return;
  if (key !== shown) words = new Map();
  shown = key;
  if (tab === "discussions" && data) await loadTalk();
  draw();
}

// ---- dialogs

const box = () => h("div", {class: "error", role: "alert"});
const field = (label, el, hint) => { el.id = "f" + Math.random().toString(36).slice(2); return [h("label", {for: el.id}, label), el, hint && h("p", {class: "soft hint"}, hint)]; };
const area = (max, props = {}) => h("textarea", {maxlength: max, dir: "auto", ...props}), line = (max, props = {}) => h("input", {maxlength: max, dir: "auto", ...props});
const pick = (options, value, props = {}) => { const el = h("select", props, options.map(([v, text]) => h("option", {value: v}, text))); if (value !== undefined) el.value = value; return el; };
function open(title, ...kids) { const d = $("#dialog"); d.replaceChildren(h("h2", {dir: "auto"}, title), ...h("div", {}, ...kids).childNodes); if (!d.open) d.showModal(); d.scrollTop = 0; }
const shut = () => $("#dialog").close();
const foot = (...kids) => h("div", {class: "foot"}, ...kids);
async function act(op, args, note, err) {
  const all = [...$("#dialog").querySelectorAll("button")]; all.forEach(b => b.disabled = true); err.textContent = "";
  const r = await call(op, args);
  if (r.ok) { shut(); toast(note); await refresh(true); } else err.textContent = why(r);
  all.forEach(b => b.disabled = false);
  return r;
}
function sure(title, text, yes, op, args, note) { const err = box(); open(title, text.map(t => h("p", {}, t)), err, foot(button("Cancel", shut), button(yes, () => act(op, args, note, err), "main"))); }
const until = () => h("input", {type: "datetime-local"}), dueOf = el => el.value ? {due: new Date(el.value).getTime()} : {};
async function copyText(text) { try { await navigator.clipboard.writeText(text); toast("Copied. Paste it in the agent's chat."); } catch { toast("Copying is not allowed here."); } }
const copy = async name => copyText((await texts([name]))[0].text);

// ---- tasks

const source = p => p === "you" ? "pasted by you" : `from the ${cap(p)} program`, column = x => x.call ? "blocked" : x.state;
const claim = c => c && h("span", {class: c.trust === "bad" ? "bad" : "wait"}, (c.says === "answered" ? "wrote an answer, " : `says ${STATE[c.says]}, `) + (c.trust === "bad" ? "but the signature does not match" : c.trust === "signed" ? "but not for this task" : "not signed"));
const status = v => !(v.claim && v.state === "sent") && h("span", {class: v.state === "blocked" ? "bad" : v.state === "done" ? "good" : v.state === "changes" ? "wait" : "soft"}, STATE[v.state], v.pasted && ` (${source(v.pasted)})`);
const chain = x => h("span", {class: "chain"}, x.steps.map((a, n) => h("span", {class: "step" + (n < x.step || x.state === "done" ? " past" : n === x.step ? " now" : "")}, `${n + 1}. ${cap(a)}`)));
function people(x) {
  if (x.steps.length) return [chain(x), x.state !== "done" && h("span", {class: "pair"}, who(x.steps[x.step]), status(x.agents[x.steps[x.step]]), claim(x.agents[x.steps[x.step]].claim)), x.returns > 0 && soft(`sent back ${plural(x.returns, "time")}`)];
  if (x.first) return x.holder ? [h("span", {class: "pair"}, who(x.holder), status(x.agents[x.holder]), x.state === "working" && soft(`until ${clock(x.until)}`))] : [soft("Free for the first one: "), Object.keys(x.agents).map(who)];
  return Object.entries(x.agents).map(([a, v]) => h("span", {class: "pair"}, who(a), status(v), claim(v.claim)));
}
const card = x => h("button", {class: "item", type: "button", onclick: () => detail(x)}, row(h("span", {class: "num"}, x.number), soft(ago(x.ms)), late(x)), h("b", {dir: "auto"}, x.title), h("span", {class: "agents"}, people(x)));

async function detail(x) {
  const err = box(), [message] = await texts([x.name]), request = id();
  open(x.number + " · " + x.title, h("pre", {dir: "auto"}, message.body), x.level && h("p", {class: "soft"}, "Model and effort: " + x.level), x.due && h("p", {class: x.late && x.state !== "done" ? "wait" : "soft"}, `Needed by ${day(x.due)}` + (x.late && x.state !== "done" ? `, late by ${span(Date.now() - x.due)}` : "")), x.steps.length > 0 && h("p", {}, chain(x)),
    x.first && h("p", {class: "soft"}, x.holder ? `Taken by ${cap(x.holder)}${x.state === "working" ? ", until " + clock(x.until) : ""}.` : "The first agent that takes it does the work. The others leave it."),
    Object.entries(x.agents).map(([a, v]) => h("p", {class: "row"}, who(a), status(v), claim(v.claim), v.model && soft("used " + v.model), v.state !== "sent" && soft(ago(v.ms)), (v.claim || v.name) && button("Read it", () => { shut(); read(v.claim ? v.claim.name : v.name); }),
      !x.closed && v.state !== "done" && instead({name: v.asked, kind: "task", who: a}))),
    err, foot(!x.closed && button("Copy the task", () => copy(x.name)), !x.closed && button("Close the task", () => act("close", {thread, name: x.name, request}, "Closed", err)), button("Back", shut)));
}

function compose(o = {}) {
  const err = box(), request = id(), picked = new Set(o.to || []), steps = data.agents.length > 1 ? [data.agents[0], data.agents[1]] : [], place = h("div");
  let way = "all";
  const title = line(120, {value: o.title || ""}), body = area(8000, {value: o.body || ""}), level = line(120, {placeholder: "For example: strongest model, high effort"}), due = until();
  function choose() {
    const boxes = () => h("div", {class: "checks"}, data.agents.map(a => h("label", {}, h("input", {type: "checkbox", checked: picked.has(a), onchange: e => e.target.checked ? picked.add(a) : picked.delete(a)}), cap(a))));
    const order = () => [h("ol", {class: "steps"}, steps.map((a, n) => h("li", {}, pick(data.agents.map(b => [b, cap(b)]), a, {"aria-label": `Step ${n + 1}`, onchange: e => { steps[n] = e.target.value; }}), steps.length > 2 && button("Remove", () => { steps.splice(n, 1); choose(); })))),
      steps.length < 8 && button("Add a step", () => { steps.push(data.agents.find(a => a !== steps.at(-1))); choose(); })];
    place.replaceChildren(...[way === "steps" ? order() : boxes()].flat());
  }
  const ways = h("fieldset", {}, h("legend", {}, "How do they work?"), [["all", "Everyone in the list does it"], ["steps", "One after another. Each one can send the work back"], ["first", "Only the first one who takes it"]].map(([v, text]) =>
    h("label", {class: "plain"}, h("input", {type: "radio", name: "way", checked: v === way, onchange: () => { way = v; choose(); }}), text)));
  choose();
  open(o.about ? o.heading || "Answer" : "New task", h("fieldset", {}, h("legend", {}, "Who?"), place), !o.about && data.agents.length > 1 && ways, field("Title", title), field(o.about ? "Your message" : "What needs to be done?", body), field("Model and effort (optional)", level), field("Needed by (optional)", due),
    h("p", {class: "soft"}, HOLD), err, foot(button("Cancel", shut), button("Send", () => act("send", {thread, to: way === "steps" ? steps : [...picked], title: title.value, body: body.value, request,
      ...(o.about && {about: o.about}), ...(way === "steps" && {steps: true}), ...(way === "first" && {first: true}), ...(level.value.trim() && {level: level.value}), ...dueOf(due)}, "Sent. Agents see it at their next look.", err), "main")));
  (o.title ? body : title).focus();
}

// Two ways to bring in an answer that no agent will write itself: paste it, or ask a program on this computer.
function instead(o) {
  const a = agentOf(o.who), mine = data.runs.filter(x => x.about === o.name && x.seat === o.who).at(-1);
  if (mine?.state === "running") return soft(`${cap(data.run[a])} is working, since ${clock(mine.ms)}`);
  return [mine?.state === "failed" && [h("span", {class: "wait"}, `${cap(data.run[a] || a)}: ${ERROR[mine.error] || mine.error}`), mine.said && button("See what it wrote", () => paste({...o, text: mine.said}))], data.run[a] && button(`Ask ${cap(data.run[a])} now`, () => askProgram(o)), button("Paste its answer", () => paste(o))];
}
async function askProgram(o) {
  const a = agentOf(o.who), place = {thread, about: o.name, who: a, ...(o.who.includes("/") && {seat: o.who})}, r = await call("prompt", place), err = box(), request = id();
  if (!r.ok) return toast(why(r));
  open(`Ask ${cap(data.run[a])} now?`, h("p", {}, `This text goes to ${r.place}. One call, without tools. It is not repeated by itself.`), !r.found && h("p", {class: "error"}, ERROR.NO_PROGRAM), h("pre", {class: "raw sent", dir: "auto"}, r.text), err,
    foot(button("Cancel", shut), r.found && button("Send it once", () => act("ask_program", {...place, request, shown: r.sha256}, "Asked. The answer will appear here.", err), "main")));
}

function paste(o) {
  const err = box(), request = id(), text = area(20000, {value: o.text}), model = line(80), state = pick([["done", "Done"], ["working", "Working"], ["blocked", "Stuck"]], "done");
  const fit = h("input", {type: "number", min: 1, max: 100, value: 50}), effort = pick([["small", "Small"], ["medium", "Medium"], ["large", "Large"]], "medium"), agree = pick([["yes", "Yes, every line"], ["no", "No"]], "yes"), vote = pick((o.proposed || []).map(s => [s, nameOf(s)]));
  const a = agentOf(o.who), role = o.who.includes("/") ? {seat: o.who} : {};
  text.addEventListener("input", () => {      // an answer in the format of the request
    let v; try { v = JSON.parse(text.value.slice(text.value.indexOf("{"), text.value.lastIndexOf("}") + 1)); } catch { return; }
    if (typeof v?.text !== "string") return;
    text.value = v.text; [[fit, v.fit], [effort, v.effort], [vote, v.vote], [agree, v.agree], [model, v.model]].forEach(([el, x]) => { if (x !== undefined && (el.tagName !== "SELECT" || [...el.options].some(p => p.value === String(x)))) el.value = String(x); });
  });
  open(`Answer of ${nameOf(o.who)}`, h("p", {class: "soft"}, "Use this for an agent that cannot write files. The page signs it as pasted by you."), row(button("Copy the request", async () => { const r = await call("prompt", {thread, about: o.name, who: a, ...role}); if (r.ok) copyText(r.text); else toast(why(r)); }), soft("If the agent answers in the format that the request asks for, the fields below fill themselves.")), field("What it wrote", text),
    o.kind === "task" && field("State", state), o.kind === "proposals" && [field("How well does it suit this agent? 1 to 100", fit), field("Effort", effort)], o.kind === "compare" && field("Votes for", vote), o.kind === "agree" && field("Does it agree?", agree),
    field("Model it used (optional)", model), err, foot(button("Cancel", shut), button("Save the answer", () => act("paste", {thread, about: o.name, who: a, text: text.value, request, ...role, ...(model.value.trim() && {model: model.value}),
      ...(o.kind === "task" && {state: state.value}), ...(o.kind === "proposals" && {fit: Number(fit.value), effort: effort.value}), ...(o.kind === "compare" && {vote: vote.value}), ...(o.kind === "agree" && {agree: agree.value})}, "Saved", err), "main")));
  text.focus();
}

// ---- discussions

const talk = () => data.talks.find(t => t.id === talking) || data.talks[0], last = t => t.rounds.at(-1);
async function loadTalk() { const t = talk(); if (t) await texts(t.rounds.flatMap(r => [r.name, ...Object.values(r.answers).map(a => a.name)])); }
const say = name => words.get(name)?.body ?? "";
const isSealed = r => r.sealed && r.opened === null, hidden = (t, r) => r === last(t) && r.missing.length > 0 && !opened.has(r.name) && !t.closed;

function ask(t, kind) {
  const err = box(), request = id(), asked = new Set(t?.seats), seats = data.agents.slice(0, 10).map(a => ({who: a, role: "", on: true})), place = h("div"), intro = h("p", {class: "soft"});
  const title = line(120, {value: t ? t.title : ""}), body = area(8000), due = until(), sealed = h("input", {type: "checkbox"}), first = h("fieldset", {}, h("legend", {}, "How does it start?"), ["question", "proposals"].map(k => h("label", {class: "plain"}, h("input", {type: "radio", name: "round", value: k, checked: k === kind}), h("b", {}, ROUND[k][0] + ". "), ROUND[k][1])));
  function draw() {
    place.replaceChildren(...h("div", {}, seats.map((s, n) => h("div", {class: "row seat-row"}, h("label", {class: "plain"}, h("input", {type: "checkbox", checked: s.on, onchange: e => { s.on = e.target.checked; }}), cap(s.who)),
      line(24, {value: s.role, placeholder: "Role (optional)", "aria-label": `Role of ${cap(s.who)}`, oninput: e => { s.role = e.target.value; }}), s.extra && button("Remove", () => { seats.splice(n, 1); draw(); }))),
      seats.length < 10 && h("div", {class: "row seat-row"}, soft("The same agent in one more role:"), data.agents.map(a => button("+ " + cap(a), () => { seats.push({who: a, role: "", on: true, extra: true}); draw(); })))).childNodes);
  }
  if (!t) draw();
  const some = t && kind !== "agree" && t.seats.length > 2 && h("fieldset", {}, h("legend", {}, "Who is asked?"), h("div", {class: "checks"}, t.seats.map(s => h("label", {}, h("input", {type: "checkbox", checked: true, onchange: e => e.target.checked ? asked.add(s) : asked.delete(s)}), nameOf(s)))));
  const list = () => t ? t.seats.filter(s => asked.has(s)) : seats.filter(s => s.on).map(s => s.who + (s.role.trim() ? "/" + s.role.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") : ""));
  intro.textContent = ROUND[kind][1];
  open(t ? ROUND[kind][0] : "New discussion", t ? [intro, some] : [h("fieldset", {}, h("legend", {}, "Who takes part?"), place), first], field("Title", title), field(ROUND[kind][2], body), field("Needed by (optional)", due),
    kind !== "agree" && h("label", {class: "plain"}, sealed, h("b", {}, "Sealed. "), "Nobody can read another answer before fixing its own. Every agent has to look one more time."), h("p", {class: "soft"}, HOLD), err,
    foot(button("Cancel", shut), button("Send", async () => {
      const r = await act("discuss", {thread, seats: list(), title: title.value, body: body.value, request, round: t ? kind : first.querySelector(":checked").value, ...dueOf(due), ...(sealed.checked && {sealed: true}), ...(t && {about: t.name})}, "Sent. Agents see it at their next look.", err);
      if (r.ok && !t) { talking = request; tab = "discussions"; refresh(true); }
    }, "main")));
  (t ? body : title).focus();
}

const facts = (kind, a, sealed) => [a.tokens && soft(`${a.tokens.toLocaleString()} tokens`), a.fit !== undefined && soft(`fits ${a.fit} of 100`), a.effort && soft(`${a.effort} effort`), a.model && soft(a.model), a.vote && h("b", {}, "votes for " + nameOf(a.vote)), a.agree !== undefined && h("b", {class: a.agree ? "good" : "bad"}, a.agree ? "Yes" : "No"),
  sealed && !a.pasted && soft("fixed before the others could read it"), a.after > 0 && kind !== "compare" && !(sealed && !a.pasted) && soft(`written after ${plural(a.after, "other answer")}`), a.pasted && soft(source(a.pasted))];
function round(t, r, n) {
  const hide = hidden(t, r), done = Object.keys(r.answers).length;
  return h("section", {class: "card round"}, row(h("h3", {}, `${n + 1}. ${ROUND[r.kind][0]}`), soft(`${r.number}, ${ago(r.ms)}`), r.kind === "agree" && h("b", {class: RESULT[r.result][1]}, RESULT[r.result][0])),
    h("pre", {dir: "auto"}, say(r.name)),
    isSealed(r) && h("p", {class: "row"}, soft(`Sealed: ${Object.keys(r.seals).length} of ${r.seats.filter(s => data.keys.find(k => k.who === agentOf(s)).now).length} seals are in. The answers come when all are in.`), !t.closed && Object.keys(r.seals).length > 0 && button("Do not wait for the rest", () =>
      sure("Open the seals now?", ["Participants that have not sent a seal are left out of this round."], "Open now", "unseal", {thread, name: r.name, request: id()}, "Opened"))),
    hide && done > 0 && h("p", {class: "row"}, soft(`${plural(done, "answer")} in. Hidden until everyone has answered, so that you compare them fairly.`), button("Show now", () => { opened.add(r.name); drawTalk(); })),
    r.seats.length < t.seats.length && soft("Asked: " + r.seats.map(nameOf).join(", ")),
    r.seats.filter(s => r.answers[s]).map(s => h("div", {class: "answer " + color(s)}, row(who(s), soft(clock(r.answers[s].ms)), !hide && facts(r.kind, r.answers[s], r.sealed), hide && soft("answered")), !hide && h("pre", {dir: "auto"}, say(r.answers[s].name)))),
    r.missing.map(s => h("div", {class: "answer " + color(s)}, row(who(s), r.busy[s] ? [h("span", {class: r.busy[s].state === "blocked" ? "bad" : "soft"}, STATE[r.busy[s].state]), button("Read it", () => read(r.busy[s].name))] : r.claims[s] ? [claim(r.claims[s]), button("Read it", () => read(r.claims[s].name))] : soft("no answer yet"),
      r === last(t) && !t.closed && !isSealed(r) && instead({name: r.name, kind: r.kind, who: s, proposed: t.ranking.map(x => x.seat)})))),
    isSealed(r) && Object.keys(r.seals).map(s => h("div", {class: "answer " + color(s)}, row(who(s), soft("sealed")))));
}
function ranking(t) {
  const effort = ["small", "medium", "large"], by = {votes: () => 0, fit: (a, b) => b.fit - a.fit, effort: (a, b) => effort.indexOf(a.effort) - effort.indexOf(b.effort) || b.fit - a.fit};
  const at = t.rounds.map(r => r.kind).lastIndexOf("proposals");
  if (at < 0 || !t.ranking.length || hidden(t, t.rounds[at]) || (last(t).kind === "compare" && hidden(t, last(t)))) return null;
  return h("section", {class: "card"}, row(h("h3", {}, "Who should lead?"), pick([["votes", "Most votes first"], ["fit", "Best fit first"], ["effort", "Least effort first"]], order, {"aria-label": "Order", onchange: e => { order = e.target.value; drawTalk(); }})),
    h("div", {class: "wide"}, h("table", {}, h("thead", {}, h("tr", {}, ["", "Votes", "Fit", "Effort", "Model", ""].map(x => h("th", {}, x)))), h("tbody", {}, [...t.ranking].sort(by[order]).map(x => h("tr", {}, h("td", {}, who(x.seat)), h("td", {}, x.votes + (x.own ? `, ${x.own} its own` : "")), h("td", {}, `${x.fit} of 100`), h("td", {}, cap(x.effort)), h("td", {}, x.model || "not said"),
      h("td", {}, button("Give it the task", () => compose({to: [agentOf(x.seat)], about: x.name, heading: `Task for ${nameOf(x.seat)}`, title: t.title, body: `You lead this. Work by your proposal: ${x.name}\n\n`})))))))));
}
const stateOf = t => t.closed ? "Closed" : t.waiting.length ? `Waiting for ${t.waiting.length} of ${last(t).seats.length}` : "Your turn";
function drawTalk() {
  const t = talk(), place = $("#talk");
  if (!place) return;
  if (!t) return place.replaceChildren(h("div", {class: "empty"}, "Ask several agents the same question, collect proposals, let them vote, and agree on the exact words."));
  stage.show(t);
  place.replaceChildren(...h("div", {}, row(h("h2", {dir: "auto"}, t.title), h("span", {class: t.state === "yours" ? "wait" : "soft"}, stateOf(t)), late(t)), stage.el, !t.closed && h("section", {class: "card next"}, h("h3", {}, "What next?"),
    t.waiting.length > 0 && soft("You can go on without waiting. Answers that come later to an earlier round do not count."),
    h("div", {class: "row"}, Object.keys(ROUND).map(k => button({question: "Ask something", proposals: "Ask for proposals", compare: "Let them vote", agree: "Agree on exact words"}[k], () => k === "compare" && t.ranking.length < 2 ? toast(ERROR.NO_PROPOSALS) : ask(t, k), !t.waiting.length && "strong")),
      button("Close the discussion", () => sure("Close this discussion?", ["Agents see that no more answers are needed. Everything stays readable."], "Close it", "close", {thread, name: t.name, request: id()}, "Closed")))),
    ranking(t), t.rounds.map((r, n) => round(t, r, n)).reverse()).childNodes);
}

// ---- the meeting table: the participants on both sides, the board in the middle

const stage = {
  el: null, t: null, at: null, playing: false, timer: 0,
  scenes() {
    const t = this.t, list = [];
    t.rounds.forEach((r, n) => {
      list.push({label: `${n + 1}. ${ROUND[r.kind][0]}`, text: say(r.name), r});
      if (hidden(t, r)) return;
      Object.entries(r.answers).sort((a, b) => a[1].ms - b[1].ms).forEach(([s, a]) => list.push({seat: s, r, text: (a.vote ? `I vote for ${nameOf(a.vote)}. ` : a.agree === undefined ? "" : a.agree ? "Yes. " : "No. ") + say(a.name)}));
      if (r.kind === "agree" && r.result !== "open") list.push({label: r.result === "yes" ? "Agreed by all" : "Not agreed", text: r.result === "yes" ? say(r.name) : "Someone said no. The lines do not count.", r, end: r.result});
    });
    return list;
  },
  show(t) { if (this.t?.id !== t.id) { this.at = null; this.stop(); } this.t = t; this.draw(); },
  seat(s, now, r) {
    const answered = r.answers[s] || r.seals[s], speaks = now?.seat === s;
    return h("div", {class: `seat ${color(s)}${speaks ? " speaks" : ""}${answered ? " there" : ""}`}, h("span", {class: "face"}, agentOf(s).slice(0, 2).toUpperCase(), !answered && r.seats.includes(s) && !this.t.closed && this.at === null && h("i", {class: "dots"}, h("i"), h("i"), h("i"))),
      h("span", {class: "name"}, nameOf(s)), h("span", {class: "small"}, speaks ? "speaks" : r.answers[s] ? "answered" : r.seals[s] ? "sealed" : r.busy[s] ? STATE[r.busy[s].state] : r.claims[s] ? "not signed" : this.t.closed ? "" : r.seats.includes(s) ? "no answer yet" : "not asked"));
  },
  draw() {
    const t = this.t, list = this.scenes(), now = this.at === null ? null : list[Math.min(this.at, list.length - 1)], r = now?.r || last(t), half = Math.ceil(t.seats.length / 2), part = (a, b) => h("div", {class: "side"}, t.seats.slice(a, b).map(s => this.seat(s, now, r)));
    const el = h("section", {class: "stage", "aria-label": "Meeting"}, part(0, half),
      h("div", {class: "board-mid " + (now?.seat ? color(now.seat) : "") + (now?.end ? " " + now.end : "")}, h("div", {class: "row"}, now?.seat ? who(now.seat) : h("b", {}, now?.label || `${t.rounds.length}. ${ROUND[r.kind][0]}`), !now && r.kind === "agree" && h("b", {class: RESULT[r.result][1]}, RESULT[r.result][0]), now && soft(`${Math.min(this.at, list.length - 1) + 1} of ${list.length}`)), h("p", {class: "words", dir: "auto", "aria-live": "polite"}, now ? now.text : say(r.name)),
        h("div", {class: "row controls"}, button(this.playing ? "Pause" : this.at === null ? "Play the meeting" : "Play", () => this.playing ? (this.stop(), this.draw()) : this.play()), this.at !== null && [button("Back", () => this.go(-1)), button("Next", () => this.go(1)), button("Now", () => { this.stop(); this.at = null; this.draw(); refresh(true); })])),
      part(half));
    if (this.el) this.el.replaceWith(el);
    this.el = el;
    const board = el.querySelector(".words"); if (now && board) board.scrollTop = 0;
  },
  go(by) { this.stop(); this.at = Math.max(0, Math.min(this.scenes().length - 1, this.at + by)); this.draw(); },
  stop() { clearTimeout(this.timer); this.playing = false; },
  play() {
    const list = this.scenes();
    if (this.at === null || this.at >= list.length - 1) this.at = 0;
    this.playing = true;
    const step = () => { this.draw(); this.timer = setTimeout(() => { if (this.at >= list.length - 1) { this.stop(); this.draw(); } else { this.at++; step(); } }, Math.min(12000, 1800 + list[this.at].text.split(/\s+/).length * 260)); };
    step();
  }};

// ---- views

const views = {
  tasks() {
    const col = s => { const list = data.tasks.filter(x => column(x) === s); return h("section", {class: "col"}, h("h2", {class: s === "blocked" && list.length ? "bad" : ""}, `${COLUMNS[s][0]} (${list.length})`), h("div", {}, list.length ? list.map(card) : h("div", {class: "empty"}, COLUMNS[s][1]))); };
    return [h("div", {class: "row space"}, soft("Agents see a task at their next look, not right away. Only signed answers move a task."), button("New task", () => compose(), "main")), h("div", {class: "board"}, Object.keys(COLUMNS).map(col))];
  },
  discussions() {
    const now = talk();
    return [h("div", {class: "row space"}, soft("Several agents look at the same question. Each one can take part in more than one role."), button("New discussion", () => ask(null, "question"), "main")),
      h("div", {class: "split"}, h("div", {class: "side-list"}, data.talks.map(t => h("button", {class: "item", type: "button", "aria-current": String(t === now), onclick: async () => { talking = t.id; await loadTalk(); draw(); }},
        row(h("span", {class: "num"}, t.number), soft(ago(last(t).ms)), h("span", {class: t.state === "yours" ? "wait" : "soft"}, stateOf(t))), h("b", {dir: "auto"}, t.title), h("span", {class: "agents"}, t.seats.map(who)))),
        data.agreed.length > 0 && h("section", {class: "card"}, h("h3", {}, "Agreed so far"), data.agreed.map(a => h("div", {class: "agreed"}, h("b", {dir: "auto"}, a.title), h("pre", {dir: "auto"}, a.text), soft(`${a.number}, ${ago(a.ms)}`))))), h("div", {id: "talk"}))];
  },
  messages() {
    const list = data.items.map(i => h("button", {class: "item", type: "button", "aria-current": String(reading?.name === i.name), onclick: () => read(i.name)},
      row(who(i.who), h("span", {class: "num"}, (i.kind ? i.kind.toUpperCase() + " " : "") + i.number), soft(ago(i.ms)), h("span", {class: TRUST[i.trust][1]}, TRUST[i.trust][0]), i.pasted && soft(source(i.pasted)), i.note && h("span", {class: "wait"}, "does not count")), h("b", {dir: "auto"}, clean(i.title))));
    const find = h("input", {type: "search", placeholder: "Search in all messages", "aria-label": "Search", value: search, maxlength: 200, onkeydown: e => { if (e.key === "Enter") { search = e.target.value; count = 80; refresh(true); } }, onsearch: e => { if (!e.target.value && search) { search = ""; refresh(true); } }});
    return [h("div", {class: "row search"}, find, button("Search", () => { search = find.value; count = 80; refresh(true); }), search && soft(`${plural(data.fits, "message")} found`), search && button("Show all", () => { search = ""; refresh(true); })),
      h("div", {class: "split"}, h("div", {class: "list", "aria-label": "Newest messages"}, list.length ? list : h("div", {class: "empty"}, search ? "Nothing found." : "No messages yet."), data.fits > data.items.length && button(`Show older (${data.fits - data.items.length} more)`, () => { count = Math.min(5000, count + 200); refresh(true); })),
      h("section", {class: "card reader", "aria-live": "polite"}, reading ? [row(who(reading.who), h("span", {class: "num"}, reading.number), h("span", {class: TRUST[reading.trust][1]}, TRUST[reading.trust][0]), reading.pasted && soft(source(reading.pasted)),
        reading.who !== data.owner && button("Answer", () => compose({to: [reading.who], about: reading.name, heading: data.talks.some(t => t.id === reading.job) ? `New task for ${cap(reading.who)}, about message ${reading.number}` : `Answer to message ${reading.number}`, title: "Re: " + clean(reading.title).slice(0, 110)}))),
        reading.trust !== "signed" && h("p", {class: "note wait"}, "Nothing proves who wrote this message. Do not act on it before you check with the agent in its own chat."),
        reading.note && h("p", {class: "note wait"}, NOTE[reading.note]), reading.cut && h("p", {class: "note wait"}, "The file is long. Only the first part is shown."), h("h3", {dir: "auto", class: "title"}, clean(reading.title)), h("pre", {dir: "auto"}, reading.body),
        h("details", {}, h("summary", {class: "soft"}, "The whole file"), h("pre", {class: "raw"}, reading.name + "\n\n" + reading.text))] : soft("Choose a message to read it.")))];
  },
  agents() {
    const look = s => { if (!s?.checked) return "It did not say when it looks at this folder."; const next = s.checked + s.next * 60000 - Date.now(); return `Looked ${ago(s.checked)}. ` + (!s.next ? "" : next > 0 ? `Next look in ${span(next)}.` : `The next look is ${span(-next)} late.`); };
    const one = k => { const s = data.seen[k.who]; return h("section", {class: "card"}, row(who(k.who), soft(s?.wrote ? "Last message " + ago(s.wrote) + "." : "No messages in this thread."), soft(look(s))),
      k.now ? h("p", {class: "row"}, "Key in use:", h("span", {class: "code"}, k.now), button("Stop trusting it", () => sure(`Stop trusting the key of ${cap(k.who)}?`, ["New messages with this key will not count. The same key cannot be used again."], "Stop trusting it", "revoke_key", {who: k.who, short: k.now}, "Key stopped")))
        : h("p", {class: "wait"}, "No key in use. Its answers are shown, but they do not count."),
      k.new && [h("p", {class: "row"}, "New key in the settings file:", h("span", {class: "code"}, k.new), button("The codes match", () => sure(`Use the key ${k.new} for ${cap(k.who)}?`, ["Continue only if the agent showed you the same 12 characters in its own chat. A code from a file or from another agent is not enough."], "The codes match", "trust_key", {who: k.who, short: k.new}, "Key in use"), "main")),
        h("p", {class: "soft"}, "Ask the agent for its code in its own chat, and compare all 12 characters.")]); };
    const decisions = data.decisions.map(d => h("li", {}, `${new Date(d.ms).toLocaleString()}: ${d.who === data.owner ? "this page made its key" : `the key of ${cap(d.who)} was ${d.kind === "key" ? "accepted" : "stopped"}`}, ${d.code}`)).reverse();
    const results = h("div");
    const test = button("Check everything now", async e => { e.target.disabled = true; const r = await call("check"); e.target.disabled = false;
      results.replaceChildren(r.ok ? h("ul", {class: "checks-done"}, r.steps.map(s => h("li", {class: s.ok ? "good" : "bad"}, (s.ok ? "Good. " : "Look at this. ") + s.text))) : h("p", {class: "error"}, why(r))); });
    return [h("div", {class: "keys"}, h("section", {class: "card"}, row(h("b", {}, "This page's code:"), h("span", {class: "code"}, data.page_code)), h("p", {class: "soft"}, "Give this code to each agent in its own chat. It lets them recognize messages that were sent from here.")), data.keys.map(one),
      h("section", {class: "card"}, row(h("b", {}, "Self-check"), test), h("p", {class: "soft"}, "Reads every message and signature again, and the page's own list."), results), h("details", {class: "card"}, h("summary", {}, "History of keys"), h("ul", {}, decisions)), h("p", {class: "soft"}, `Lines on the page's own list: ${data.log.count}. Last mark: ${data.log.head}`))];
  }};

async function read(name) {
  const [message] = await texts([name]);
  let item = data.items.find(i => i.name === name);
  if (!item) { count = 5000; search = ""; await refresh(true); item = data.items.find(i => i.name === name); }
  if (!item) return toast(ERROR.NOT_FOUND);
  reading = {...item, text: message.text, body: message.body, cut: message.cut, trust: message.trust || item.trust}; tab = "messages"; draw(); $(".reader").scrollTop = 0; if (innerWidth < 900) $(".reader").scrollIntoView();
}
function draw() {
  $("#tabs").replaceChildren(...Object.keys(views).map(k => h("button", {type: "button", role: "tab", "aria-selected": String(k === tab), onclick: async () => { tab = k; stage.stop(); if (k === "discussions" && data) await loadTalk(); draw(); }}, cap(k),
    data && k === "tasks" && data.tasks.some(x => x.call) && h("i", {class: "dot", title: "Someone needs you"}), data && k === "discussions" && data.talks.some(t => t.state === "yours" || t.call) && h("i", {class: "dot", title: "Your turn"}))));
  $("#stop").hidden = !data || data.paused;
  const calls = data ? data.tasks.filter(x => x.call).length + data.talks.filter(t => t.state === "yours" || t.call).length : 0;
  document.title = (calls ? `(${calls}) ` : "") + "AgentHub";
  if (data) $("#thread").replaceChildren(...data.threads.map(x => h("option", {value: x.id, selected: x.id === thread}, x.name)));
  const keep = [".list", ".reader"].map(s => $(s)?.scrollTop), typed = document.activeElement?.type === "search" ? document.activeElement.value : null;
  $("#main").replaceChildren(...[problem && h("p", {class: "error"}, problem),
    data?.paused && h("section", {class: "card alarm row"}, h("b", {}, "All work is stopped."), soft("Agents do not start or answer anything until you go on."), button("Go on", () => sure("Go on with all work?", ["Every agent gets a signed message in every thread."], "Go on", "pause", {on: false, request: id()}, "Work goes on"), "main")),
    data?.alerts.length > 0 && h("section", {class: "card alarm", role: "alert"}, h("b", {}, "Something is wrong in this thread. Do not rely on these files:"), h("ul", {}, data.alerts.map(a => h("li", {}, `${a.name}: ${ALARM[a.kind]}`)))),
    ...(data ? views[tab]() : [])].filter(Boolean));
  if (tab === "discussions" && data) drawTalk();
  [".list", ".reader"].forEach((s, i) => { if ($(s) && keep[i]) $(s).scrollTop = keep[i]; });
  if (typed !== null && $("input[type=search]")) { $("input[type=search]").value = typed; $("input[type=search]").focus(); }
}
$("#stop").addEventListener("click", () => sure("Stop all work?", ["Every agent gets a signed message in every thread. It stops at its next look at the folder, not at once.", "To stop an agent right away, write to it in its own chat."], "Stop all work", "pause", {on: true, request: id()}, "All work is stopped"));
$("#thread").addEventListener("change", e => { thread = e.target.value; mem("agenthub-thread", thread); reading = null; talking = null; search = ""; count = 80; stage.stop(); refresh(true); });
let turn = 0;
refresh(true); setInterval(() => (!document.hidden || ++turn % 12 === 0) && refresh(false), 5000);      // once a minute while nobody looks
document.addEventListener("visibilitychange", () => !document.hidden && refresh(false));
