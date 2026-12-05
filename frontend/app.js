const $ = (id) => document.getElementById(id);
const TITLES = {
  REPORTER: "My issues",
  HANDLER: "Issues assigned to me",
  ESCALATION_MANAGER: "Escalated issues",
};
let token = sessionStorage.getItem("token");
let user = null;

function say(text) { $("message").textContent = text || ""; }

async function api(path, method = "GET", data) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(window.API_URL + path, {
    method, headers, body: data && JSON.stringify(data),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && user) logout();
    throw new Error(json.error || `Request failed (${res.status})`);
  }
  return json;
}

// Run an action and show any error to the user.
async function run(action) {
  say("");
  try { await action(); } catch (err) { say(err.message); }
}

function logout() {
  sessionStorage.removeItem("token");
  token = user = null;
  show();
}

function show() {
  $("auth").hidden = !!user;
  $("dashboard").hidden = !user;
  $("who").hidden = !user;
  $("list").replaceChildren();
  if (!user) return;
  $("whoami").textContent = `${user.name} (${user.role.replace("_", " ")})`;
  $("create").hidden = user.role !== "REPORTER";
  $("list-title").textContent = TITLES[user.role];
  run(load);
}

// textContent only, so user input is never interpreted as HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, path, body) {
  const node = el("button", label);
  node.onclick = () => run(async () => {
    try { await api(path, "PATCH", body); } finally { await load(); }
  });
  return node;
}

function card(issue) {
  const box = el("article", "", issue.is_escalated ? "escalated" : "");
  box.append(el("h3", `#${issue.id} ${issue.title}`), el("p", issue.description));
  box.append(el("p", `Severity ${issue.severity} | ${issue.status.replace("_", " ")} | ` +
    `Reporter: ${issue.reporter_name} | Handler: ${issue.handler_name || "unassigned"}`, "meta"));
  if (issue.is_escalated) {
    box.append(el("p", `Escalated (${issue.escalation_reason.toLowerCase()}) at ${issue.escalated_at} UTC`, "flag"));
  }
  if (issue.resolved_by_name) box.append(el("p", `Resolved by ${issue.resolved_by_name}`, "meta"));

  const open = issue.status !== "RESOLVED";
  const base = `/api/issues/${issue.id}`;
  if (user.role === "HANDLER" && open) {
    if (issue.is_escalated) {
      box.append(el("p", "Locked: waiting for an escalation manager.", "meta"));
    } else {
      if (issue.status === "OPEN") box.append(button("Start work", `${base}/status`, { status: "IN_PROGRESS" }));
      box.append(button("Mark resolved", `${base}/status`, { status: "RESOLVED" }));
    }
  }
  if (user.role === "ESCALATION_MANAGER" && open) box.append(button("Resolve escalation", `${base}/resolve`));
  return box;
}

async function load() {
  if (!user) return;
  const { issues } = await api("/api/issues");
  $("list").replaceChildren(...(issues.length ? issues.map(card) : [el("p", "No issues yet.")]));
}

async function signIn(path, form) {
  const result = await api(path, "POST", Object.fromEntries(new FormData(form)));
  token = result.token;
  user = result.user;
  sessionStorage.setItem("token", token);
  form.reset();
  show();
}

$("login").onsubmit = (e) => { e.preventDefault(); run(() => signIn("/api/auth/login", e.target)); };
$("register").onsubmit = (e) => { e.preventDefault(); run(() => signIn("/api/auth/register", e.target)); };
$("create").onsubmit = (e) => {
  e.preventDefault();
  run(async () => {
    const data = Object.fromEntries(new FormData(e.target));
    data.severity = Number(data.severity);
    await api("/api/issues", "POST", data);
    e.target.reset();
    await load();
  });
};
$("logout").onclick = () => { say(""); logout(); };
$("refresh").onclick = () => run(load);

run(async () => {
  try { if (token) user = (await api("/api/auth/me")).user; }
  catch (err) { sessionStorage.removeItem("token"); token = null; throw err; }
  finally { show(); }
});
