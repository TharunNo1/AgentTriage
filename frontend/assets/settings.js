import {$, announce, api, badge, button, confirmChange, content, element, facts, failure, heading, link, panel,
  stamp, submit, template, url, workspace} from "./console-ui.js";

export async function health(app) {
  const path = workspace + "/health";
  let data = await api(path);
  heading("Application Health");
  const results = element("div",null,"settings-grid");
  const last = element("p");
  function render() {
    last.textContent = data.checked_at ? "Last run " + stamp(data.checked_at) + " · " + data.state : "Connectivity checks have not run yet.";
    results.replaceChildren();
    for (const c of data.checks) {
      const section = panel(c.name,badge(c.status),element("p",c.result),
        element("small",c.checked_at ? "Checked " + stamp(c.checked_at) : "No active check recorded"));
      if (c.section === "alerts") section.append(element("p","Last alert received · " + (data.last_alert ? stamp(data.last_alert) : "No events received")));
      section.append(element("div"));
      section.lastChild.append(link("View settings",url("config") + "#" + c.section));
      results.append(section);
    }
  }
  content.append(last);
  if (app.can_write) {
    const run = button("Run connectivity checks", async () => {
      run.disabled = true;
      announce("Checks pending. Previous results are shown below.");
      try {
        data = await api(path,"POST"); render();
        announce(data.state === "timed-out" ? "Checks finished with a timeout." : "Connectivity checks completed.");
      } catch (error) { failure(error); }
      finally { run.disabled = false; }
    });
    content.append(run);
  }
  content.append(results); render();
}
export async function config(app) {
  const path = workspace + "/config";
  const data = await api(path);
  heading("Configuration");
  const groups = element("div",null,"settings-grid");
  const sections = [
    ["alerts","Alert sources",{"Webhook service":data.service,"Accepted sources":data.alert_sources.join(", "),"Silence threshold":data.silence_minutes ? data.silence_minutes + " min" : "Disabled"}],
    ["telemetry","Telemetry",{"Logs and metrics":"No source adapter configured"}],
    ["ticketing","Ticketing",{"Deployment adapter":data.ticketing,"Credential":data.ticket_credential ? "Present" : "Absent"}],
    ["notifications","Notifications",{"Deployment adapter":data.notifications,"Credential":data.notification_credential ? "Present" : "Absent"}],
    ["triage","Triage behavior",{"Analysis agent":data.agent,"Execution mode":data.mode,"Approval window":(data.effective_approval_seconds ?? data.approval_seconds ?? data.approval_default) + " seconds"}]
  ];
  for (const [id,title,values] of sections) {
    const block = panel(title,facts(values)); block.id = id; groups.append(block);
  }
  content.append(element("p","Integration adapters and credentials are managed by the deployment administrator."),groups);
  if (app.can_configure) {
    content.append(template("settings-form"));
    const silence = $("#silence"), windowInput = $("#window");
    silence.value = data.silence_minutes ?? ""; windowInput.value = data.approval_seconds ?? "";
    windowInput.placeholder = String(data.approval_default);
    windowInput.max = String(Math.min(Number(windowInput.max), data.approval_default));
    $("#window-help").textContent = "Leave blank to inherit the deployment limit of " + data.approval_default + " seconds. Applies to new proposals.";
    submit($("#settings"),async () => {
      const draft = {silence_minutes:silence.value === "" ? null : silence.valueAsNumber,
        approval_seconds:windowInput.value === "" ? null : windowInput.valueAsNumber};
      const lines = [];
      if (draft.silence_minutes !== data.silence_minutes) lines.push("Alert silence threshold · " + (data.silence_minutes ?? "Disabled") + " → " + (draft.silence_minutes ?? "Disabled") + " (minutes)");
      if (draft.approval_seconds !== data.approval_seconds) lines.push("Approval window · " + (data.approval_seconds ?? "Inherited") + " → " + (draft.approval_seconds ?? "Inherited") + " (seconds)");
      if (!lines.length) { announce("There are no changes to save."); return; }
      if (!await confirmChange("Review pending changes",lines,"Save changes")) return;
      try {
        await api(path,"PUT",{...draft,version:data.version});
      } catch (error) {
        if (error.status === 409) {
          if (!$("#reload-settings")) {
            const reload = button("Reload latest settings",() => location.reload()); reload.id = "reload-settings";
            $("#settings").append(reload);
          }
          announce("Another editor saved a newer version. Your input is still here. Reload the latest settings to review again."); return;
        }
        throw error;
      }
      await config(app); announce("Settings saved. You can now recheck application health."); $("#main").focus();
    });
  }
  if (data.changes.length) {
    const log = element("ol",null,"timeline");
    for (const c of data.changes) log.append(element("li",stamp(c.at) + " · " + c.actor + " · " + c.fields.map(k => k.replaceAll("_"," ")).join(", ")));
    content.append(panel("Recent configuration changes",log));
  }
  content.append(link("Open Application Health",url("health")));
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

