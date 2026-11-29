export const $ = selector => document.querySelector(selector);
export const content = $("#content");
export const params = new URLSearchParams(location.search);
export const appId = params.get("app");
export const view = params.get("view") || (appId ? "queue" : "applications");
export const workspace = "/v1/console/apps/" + encodeURIComponent(appId || "");
export const buckets = ["Open", "In Progress", "Closed"];

export function url(page, extra = {}) {
  const query = new URLSearchParams({app: appId, view: page, ...extra});
  return "/dashboard?" + query;
}
export function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined && value !== null) node.textContent = value;
  if (className) node.className = className;
  return node;
}
export function link(label, href, className) {
  const a = element("a", label, className);
  a.href = href;
  return a;
}
export function button(label, action) {
  const b = element("button", label);
  b.type = "button";
  b.onclick = action;
  return b;
}
export function template(id) {
  return document.getElementById(id).content.cloneNode(true);
}
export function heading(title) {
  content.replaceChildren(element("h1", title));
  document.title = title + " · Agent Triage";
}
export function panel(title, ...children) {
  const s = element("section", null, "panel");
  s.append(element("h2", title), ...children);
  return s;
}
export function facts(values, className = "detail-list") {
  const dl = element("dl", null, className);
  for (const [label, value] of Object.entries(values)) {
    const group = element("div");
    group.append(element("dt", label), element("dd", value ?? "—"));
    dl.append(group);
  }
  return dl;
}
export function badge(label) {
  const span = element("span", label, "badge");
  if (["critical", "high", "Degraded", "Unreachable", "Awaiting approval"].includes(label)) span.dataset.tone = "warn";
  return span;
}
export const readable = text => text ? text[0].toUpperCase() + text.slice(1).toLowerCase().replaceAll("_", " ") : "—";
export const stamp = value => value ? new Date(value).toLocaleString() : "—";
export function announce(message) {
  $("#message").textContent = message;
}
export async function api(path, method = "GET", body) {
  const response = await fetch(path, {method, cache: "no-store", credentials: "same-origin",
    headers: {"X-Triage-Request": "console", ...(body ? {"Content-Type": "application/json"} : {})},
    body: body ? JSON.stringify(body) : undefined});
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    const message = response.status === 422 ? "Check the values you entered." : detail || "The request could not be completed.";
    throw Object.assign(new Error(message), {status: response.status});
  }
  return response.status === 204 ? null : response.json();
}
export function failure(error) {
  if (error.status === 401) {
    location.reload();
    return;
  }
  announce(error.message || "Connection failed. Try again.");
}
export function submit(form, handler) {
  form.onsubmit = async event => {
    event.preventDefault();
    const b = form.querySelector("button");
    if (b.disabled) return;
    if (form.dataset.pending) return;
    form.dataset.pending = "true";
    b.setAttribute("aria-disabled", "true");
    try { await handler(); } catch (error) { failure(error); } finally {
      delete form.dataset.pending;
      b.removeAttribute("aria-disabled");
    }
  };
}
export function confirmChange(title, lines, action) {
  const dialog = $("#confirm");
  $("#dialog-title").textContent = title;
  $("#dialog-body").replaceChildren(...lines.map(line => element("p", line)));
  $("#confirm-action").textContent = action;
  dialog.returnValue = "";
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), {once:true});
    dialog.showModal();
  });
}
export function appendList(parent, rows, render, empty) {
  if (!rows.length) { parent.append(element("p", empty)); return; }
  const list = element("ul", null, "list");
  for (const row of rows) {
    const li = element("li");
    li.append(render(row));
    list.append(li);
  }
  parent.append(list);
}

