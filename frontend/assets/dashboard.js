import {$, announce, api, appId, appendList, badge, buckets, button, confirmChange, content, element, facts,
  failure, heading, link, params, readable, stamp, submit, template, url, view, workspace} from "./console-ui.js";

const pages = {queue:"Your Queue", search:"Incident Search", stats:"Incident Stats", health:"Application Health", config:"Configuration"};
const statuses = ["NEW","TRIAGING","AWAITING_APPROVAL","REMEDIATING","VERIFYING","MANUAL","ESCALATED","RESOLVED","SUPPRESSED"];

function clearNavigation() {
  $("#sidebar").hidden = true;
  $("#frame").classList.remove("workspace");
}
function login() {
  clearNavigation();
  $("#account").hidden = true;
  content.replaceChildren(template("login"));
  $("#google").href += "?" + new URLSearchParams({destination: params.toString()});
  if (params.get("signin") === "retry") announce("Google sign-in did not finish. Please try again.");
  if (params.get("signin") === "unavailable") announce("Google sign-in needs deployment configuration. Contact your administrator.");
}
function invite() {
  content.append(template("invite"));
  submit($("#redeem"), async () => {
    await api("/v1/console/redeem", "POST", {code: $("#code").value.trim()});
    if (appId) location.reload();
    else location.assign("/dashboard");
  });
}
function applications(user) {
  heading("Applications");
  if (!user.applications.length) {
    content.append(element("p", "You do not have application access yet. Redeem an invitation below or contact your administrator."));
    invite();
    return;
  }
  const grid = element("div", null, "cards");
  for (const app of user.applications) {
    const card = link("", "/dashboard?" + new URLSearchParams({app: app.id}), "card");
    card.append(element("h2", app.name), facts(app.counts, "metric-row"));
    grid.append(card);
  }
  content.append(grid);
}
function profile(user) {
  heading("Profile and access");
  $("#profile-link").setAttribute("aria-current","page");
  const form = element("form", null, "form panel");
  const label = element("label","Display name");
  const input = element("input");
  label.htmlFor = input.id = "display-name";
  input.value = user.name; input.required = true; input.maxLength = 100;
  form.append(element("p",user.email), label, input, element("button","Save name"));
  content.append(form);
  submit(form, async () => { await api("/v1/console/me","PUT",{name:input.value}); announce("Display name saved."); });
  for (const app of user.applications) {
    const remove = button("Remove my access", async () => {
      if (!await confirmChange("Leave " + app.name + "?", ["You will need a new invitation to regain access."], "Remove access")) return;
      try {
        await api("/v1/console/apps/" + app.id + "/membership","DELETE");
        location.replace("/dashboard?view=profile");
      } catch (error) { failure(error); }
    });
    const group = element("section",null,"panel");
    group.append(element("h2",app.name), element("p",(app.can_write ? "Read/Write" : "Read") + (app.can_configure ? " · Configuration editor" : "")),remove);
    content.append(group);
  }
  invite();
}
function navigation(app) {
  $("#frame").classList.add("workspace");
  $("#sidebar").hidden = false;
  $("#app-name").textContent = app.name;
  $("#workspace-nav").replaceChildren();
  for (const [key,label] of Object.entries(pages)) {
    const a = link(label,url(key));
    if (key === view) a.setAttribute("aria-current","page");
    $("#workspace-nav").append(a);
  }
}
async function incidents() {
  const search = view === "search";
  heading(pages[view]);
  if (search) {
    content.append(template("search-form"));
    $("#filters").elements.app.value = appId;
    $("#q").value = params.get("q") || "";
    for (const status of statuses) $("#status").add(new Option(readable(status), status));
    $("#status").value = params.get("status") || "";
  } else {
    content.append(element("p","Active incidents assigned to you and proposals awaiting your review."));
  }
  const query = new URLSearchParams({queue: String(!search)});
  for (const key of ["status","q","cursor"]) if (params.get(key)) query.set(key,params.get(key));
  const page = await api(workspace + "/incidents?" + query);
  appendList(content, page.items, row => {
    const a = link("",url("incident",{id:row.id}),"item");
    const meta = element("span",null,"metadata");
    meta.append(badge(row.severity), badge(readable(row.status)),element("span","Updated " + stamp(row.updated_at)));
    a.append(element("strong",row.title),element("small",row.id),meta);
    return a;
  },search ? "No incidents match these filters." : "Your queue is clear.");
  if (page.next_cursor) {
    const next = new URLSearchParams(params);
    next.set("cursor",page.next_cursor);
    content.append(link("Next 50 incidents","/dashboard?" + next));
  }
}
async function stats() {
  heading(pages.stats);
  const days = params.get("days") || "7";
  const nav = element("nav"); nav.setAttribute("aria-label","Statistics time range");
  for (const n of [7,30,90]) {
    const a = link(n + " days", url("stats",{days:n}));
    if (String(n) === days) a.setAttribute("aria-current","page");
    nav.append(a);
  }
  content.append(nav);
  const series = await api(workspace + "/stats?days=" + encodeURIComponent(days));
  const totals = Object.fromEntries(buckets.map(k => [k,0]));
  const table = element("table");
  const caption = table.createCaption(); caption.id = "trend-title";
  caption.textContent = "Incidents created each day (UTC), grouped by current status";
  const headers = table.createTHead().insertRow();
  for (const key of ["Date", ...buckets]) { const th = element("th", key); th.scope = "col"; headers.append(th); }
  const body = table.createTBody();
  for (const [day,row] of Object.entries(series).reverse()) {
    const tr = body.insertRow(), th = element("th", day);
    th.scope = "row"; tr.append(th);
    for (const key of buckets) { tr.insertCell().textContent = row[key]; totals[key] += row[key]; }
  }
  const wrap = element("div",null,"table-wrap"); wrap.tabIndex = 0;
  wrap.setAttribute("role","region"); wrap.setAttribute("aria-labelledby",caption.id); wrap.append(table);
  content.append(facts(totals,"metrics"),wrap);
}
async function start() {
  try {
    if (appId) {
      navigation({name:"Loading application…"});
      $("#sidebar").inert = true;
    }
    const user = await api("/v1/console/me");
    $("#account").hidden = false;
    $("#logout").onclick = async () => {
      try { await api("/v1/console/logout","POST"); location.replace("/dashboard"); } catch (error) { failure(error); }
    };
    if (!appId) return view === "profile" ? profile(user) : applications(user);
    const app = user.applications.find(item => item.id === appId);
    if (!app) {
      clearNavigation();
      heading("Application unavailable");
      content.append(element("p","This account has no access to the requested application."),link("View my applications","/dashboard"));
      invite(); return;
    }
    navigation(app);
    $("#sidebar").inert = false;
    if (view === "queue" || view === "search") await incidents();
    else if (view === "stats") await stats();
    else if (view === "incident") await (await import("./incident.js")).detail(app);
    else if (view === "config" || view === "health") await (await import("./settings.js"))[view](app);
    else { heading("Page unavailable"); content.append(link("Open your queue",url("queue"))); }
  } catch (error) {
    if (error.status === 401) login();
    else {
      if ($("#sidebar").inert) clearNavigation();
      heading(error.status === 403 || error.status === 404 ? "Workspace unavailable" : "Could not load console");
      announce(error.message);
      content.append(link("Applications","/dashboard"),button("Retry",() => location.reload()));
    }
  } finally { content.setAttribute("aria-busy","false"); }
}
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
start();

