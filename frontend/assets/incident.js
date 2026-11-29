import {$, announce, api, appendList, badge, button, content, element, facts, failure, heading, link, panel,
  params, readable, stamp, submit, template, workspace} from "./console-ui.js";

export async function detail(app) {
  const path = workspace + "/incidents/" + encodeURIComponent(params.get("id") || "");
  const data = await api(path);
  const row = data.incident;
  heading(row.title);
  content.append(badge(row.severity),facts({"Incident number":row.id, "Workflow stage":readable(row.status),
    Assignee:row.assignee || "Unassigned","Last updated":stamp(row.updated_at)}));
  const findings = panel("Agent findings",element("p",row.rca_summary || "No findings recorded yet."));
  const triage = data.analysis || {};
  if (triage.proposed_action) {
    findings.append(element("h3","Proposed action"),element("pre",JSON.stringify(triage.proposed_action,null,2)));
  }
  findings.append(element("h3","Evidence"));
  const evidence = element("ul");
  for (const item of triage.evidence || []) evidence.append(element("li",item));
  findings.append(evidence.children.length ? evidence : element("p","No agent evidence was recorded."));
  if (row.ticket_id) {
    let ticket;
    try { ticket = new URL(row.ticket_url); } catch { /* Historical tickets may have only an identifier. */ }
    findings.append(element("h3","Linked ticket"),ticket?.protocol === "https:" ? link(row.ticket_id,ticket.href) : element("p",row.ticket_id));
  }
  content.append(findings);
  const proposal = data.proposal;
  if (proposal) {
    const review = panel("Pending approval",facts({Action:readable(proposal.action),"Execution mode":readable(proposal.mode),
      Expires:stamp(proposal.expires_at)}),element("h3","Target"),element("pre",JSON.stringify(proposal.target,null,2)),
      element("p",proposal.rationale));
    content.append(review);
    if (app.can_write) {
      review.append(template("decision"));
      const choice = $("#decision-choice"), reason = $("#reason");
      choice.onchange = () => { reason.required = choice.value === "reject"; $("#reason-field").hidden = !reason.required; };
      submit($("#approval"), async () => {
        let message = "Decision recorded.";
        try {
          await api(path + "/approval","POST",{decision:choice.value,reason:choice.value === "reject" ? reason.value : null,
            approval_id:proposal.approval_id, note:$("#decision-note").value});
        } catch (error) {
          if (error.status !== 409) throw error;
          message = "The proposal expired, changed, or was already decided. The incident has been refreshed.";
        }
        await detail(app); announce(message); $("#main").focus();
      });
    }
  }
  if (app.can_write && !["RESOLVED","SUPPRESSED"].includes(row.status)) {
    content.append(template("transition-form"));
    submit($("#transition"), async () => {
      await api(path + "/transition","POST",{status:$("#next-status").value,note:$("#transition-note").value});
      await detail(app); announce("Incident status updated."); $("#main").focus();
    });
  }
  const alerts = panel("Related alerts");
  appendList(alerts,data.signals,signal => element("p",signal.title + " · " + signal.source + " · " + signal.status + " · " + stamp(signal.received_at),"item"),
    "No attached alerts.");
  content.append(alerts);
  const list = element("ol",null,"timeline");
  const timeline = panel("Audit timeline",list);
  let after = 0;
  function add(events) {
    for (const event of events) {
      const li = element("li");
      li.append(element("strong",readable(event.type)),element("p",stamp(event.created_at) + " · " + event.actor));
      if (event.to_status) li.append(element("p",readable(event.from_status) + " → " + readable(event.to_status)));
      if (event.data?.reason) li.append(element("p",readable(event.data.reason)));
      list.append(li); after = event.id;
    }
  }
  add(data.events);
  if (!after) timeline.append(element("p","No events recorded yet."));
  if (data.more_events) {
    const more = button("Load more events", async () => {
      more.disabled = true;
      try { const next = await api(path + "?after=" + after); add(next.events); more.hidden = !next.more_events; announce("Timeline updated."); }
      catch (error) { failure(error); } finally { more.disabled = false; }
    });
    timeline.append(more);
  }
  content.append(timeline);
}

