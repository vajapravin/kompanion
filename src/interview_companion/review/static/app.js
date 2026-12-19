const $ = (id) => document.getElementById(id);
let currentSessionId = null;

function esc(v) {
  const d = document.createElement("div");
  d.textContent = v ?? "";
  return d.innerHTML;
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function loadSessions() {
  const list = await api("/api/sessions");
  const sel = $("session-select");
  sel.innerHTML = "";
  for (const s of list) {
    const opt = document.createElement("option");
    opt.value = s.id;
    opt.textContent = `${s.id} (${s.state})`;
    sel.appendChild(opt);
  }
  const params = new URLSearchParams(location.search);
  const initial = params.get("session") || (list[0] && list[0].id);
  if (initial) {
    sel.value = initial;
    await loadSession(initial);
  } else {
    $("summary").textContent = "No sessions recorded yet.";
  }
}

async function loadSession(id) {
  currentSessionId = id;
  $("export-json").href = `/api/sessions/${encodeURIComponent(id)}/export/json`;
  $("export-html").href = `/api/sessions/${encodeURIComponent(id)}/export/html`;
  $("export-wb").href = `/api/sessions/${encodeURIComponent(id)}/export/workbook`;

  const data = await api(`/api/sessions/${encodeURIComponent(id)}`);
  const videoCard = $("video-card");
  if (data.has_video) {
    videoCard.classList.remove("hidden");
    $("player").src = `/api/sessions/${encodeURIComponent(id)}/video`;
  } else {
    videoCard.classList.add("hidden");
  }

  const r = data.result;
  if (!r) {
    $("summary").innerHTML = `<h2>${esc(id)}</h2><p>State: ${esc(data.meta.state)}</p>`;
    $("answers").innerHTML = "";
    return;
  }

  const cal = r.calibration || { count: 0 };
  const calText = cal.count > 0
    ? ` | Human agreement (n=${cal.count}): MAE ${cal.mae}, within 1 pt ${cal.within_one_pct}%, r=${cal.pearson_r ?? "n/a"}, rho=${cal.spearman_r ?? "n/a"}`
    : "";
  const debrief = r.debrief || {};
  const secAvg = Object.entries(debrief.section_averages || {})
    .map(([k, v]) => `${esc(k)}: ${v}/5`).join(" · ");
  const strengths = (debrief.strengths || []).map((x) => `<li>${esc(x)}</li>`).join("");
  const gaps = (debrief.gaps || []).map((x) => `<li>${esc(x)}</li>`).join("");
  const steps = (debrief.next_steps || []).map((x) => `<li>${esc(x)}</li>`).join("");
  $("summary").innerHTML = `
    <span class="score-pill">${r.interview_score ?? "N/A"} / 5</span>
    <h2>${esc(id)}</h2>
    <p><strong>${esc(debrief.headline || "")}</strong></p>
    ${secAvg ? `<p class="meta">Sections: ${secAvg}</p>` : ""}
    <p class="meta">Cost: $${Number(r.estimated_cost_usd || 0).toFixed(4)} (${r.total_input_tokens} in / ${r.total_output_tokens} out)${esc(calText)}</p>
    ${(strengths || gaps || steps) ? `<details><summary>Debrief details</summary>
      ${strengths ? `<p><strong>Strengths:</strong></p><ul>${strengths}</ul>` : ""}
      ${gaps ? `<p><strong>Gaps:</strong></p><ul>${gaps}</ul>` : ""}
      ${steps ? `<p><strong>Next steps:</strong></p><ul>${steps}</ul>` : ""}
    </details>` : ""}
  `;

  const wrap = $("answers");
  wrap.innerHTML = "";
  for (const ans of r.answers) {
    const card = document.createElement("div");
    card.className = "card";
    const rows = Object.entries(ans.scores || {}).map(([k, cs]) => `
      <tr>
        <td>${esc(k.replace("_", " "))}</td>
        <td><strong>${cs.score}/5</strong></td>
        <td>${esc(cs.evidence)} ${cs.evidence_flagged ? '<span class="flag">[flagged]</span>' : ""}</td>
        <td>${esc(cs.comment)}</td>
      </tr>`).join("");
    const inj = ans.injection_detected ? `<div class="warn">Possible prompt injection: ${esc(ans.injection_note)}</div>` : "";
    const jumpBtn = data.has_video ? `<button class="btn" data-seek="${ans.start}">Jump ${ans.start.toFixed(1)}s</button>` : "";
    card.innerHTML = `
      <span class="score-pill">${ans.answer_score ?? "Unscored"}/5 (wb: ${ans.workbook_score ?? "-"})</span>
      <h3>#${ans.exchange_id} ${esc(ans.qid || "Unmatched")} — ${esc(ans.section)} ${jumpBtn}</h3>
      <p><strong>Q:</strong> ${esc(ans.question_text)}</p>
      <p><strong>A:</strong> ${esc(ans.answer_text)}</p>
      <p class="meta">${ans.metrics.words} words · ${ans.metrics.wpm} WPM · ${ans.metrics.fillers} fillers (${ans.metrics.filler_rate_per_min}/min) · pause ${ans.metrics.longest_pause_s}s · ${ans.metrics.numbers_mentioned} numbers${ans.metrics.time_vs_suggested ? ` · ${Math.round(ans.metrics.time_vs_suggested * 100)}% of suggested time` : ""}</p>
      ${inj}
      <table><thead><tr><th>Criterion</th><th>Score</th><th>Evidence</th><th>Comment</th></tr></thead><tbody>${rows}</tbody></table>
      <div class="human-row">
        <label>Your score (1-5): <input class="human-input" type="number" min="1" max="5" step="0.5" value="${ans.human_score ?? ""}" /></label>
        <button class="btn save-human">Save human score</button>
        <label>Q#: <input class="qid-input" type="text" value="${esc(ans.qid ?? "")}" style="width:120px;padding:4px;" /></label>
        <button class="btn save-qid">Reassign Q#</button>
        <button class="btn merge-next">Merge next</button>
      </div>
    `;
    const seekBtn = card.querySelector("[data-seek]");
    if (seekBtn) {
      seekBtn.onclick = () => {
        const p = $("player");
        p.currentTime = Number(seekBtn.dataset.seek || 0);
        p.play().catch(() => {});
      };
    }
    card.querySelector(".save-human").onclick = async () => {
      const val = Number(card.querySelector(".human-input").value);
      if (!(val >= 1 && val <= 5)) return;
      await api(`/api/sessions/${encodeURIComponent(id)}/answers/${ans.exchange_id}/human-score`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ human_score: val }),
      });
      await loadSession(id);
    };
    card.querySelector(".save-qid").onclick = async () => {
      const qid = card.querySelector(".qid-input").value.trim() || null;
      await api(`/api/sessions/${encodeURIComponent(id)}/exchanges/${ans.exchange_id}/reassign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ matched_qid: qid }),
      });
      await loadSession(id);
    };
    card.querySelector(".merge-next").onclick = async () => {
      await api(`/api/sessions/${encodeURIComponent(id)}/exchanges/${ans.exchange_id}/merge-next`, {
        method: "POST",
      });
      await loadSession(id);
    };
    wrap.appendChild(card);
  }
}

$("session-select").onchange = (e) => loadSession(e.target.value);
$("toggle-data-sent").onclick = async () => {
  const card = $("data-sent-card");
  if (!card.classList.contains("hidden")) {
    card.classList.add("hidden");
    return;
  }
  if (!currentSessionId) return;
  const log = await api(`/api/sessions/${encodeURIComponent(currentSessionId)}/data-sent`);
  $("data-sent-pre").textContent = JSON.stringify(log, null, 2);
  card.classList.remove("hidden");
};

loadSessions().catch((err) => {
  $("summary").textContent = `Error loading sessions: ${err.message}`;
});
