const state = {
  view: "explore",
  problems: [],
  categories: [],
  selectedId: null,
  detail: null,
  meta: null,
  soundness: null,
  evalReports: null,
  busy: false,
  playgroundProblemId: null,
  captcha: null,
  captchaForm: { tier: "", family: "", seed: null },
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toast(message) {
  const node = $("toast");
  node.hidden = false;
  node.textContent = message;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    node.hidden = true;
  }, 2400);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const payload = await response.json().catch(() => ({ error: "invalid JSON response" }));
  if (!response.ok) {
    throw new Error(payload.error || `request failed (${response.status})`);
  }
  return payload;
}

function setBusy(busy) {
  state.busy = busy;
  document.querySelectorAll("button").forEach((button) => {
    if (button.classList.contains("tab") || button.classList.contains("problem-card")) return;
    button.disabled = busy;
  });
}

function tierChip(tier) {
  return `<span class="chip tier-${escapeHtml(tier)}">tier ${escapeHtml(tier)}</span>`;
}

function sourceChip(source) {
  return `<span class="chip ${escapeHtml(source)}">${escapeHtml(source)}</span>`;
}

async function loadSuite() {
  const tier = $("filter-tier").value;
  const category = $("filter-category").value;
  const params = new URLSearchParams();
  if (tier) params.set("tier", tier);
  if (category) params.set("category", category);
  const data = await api(`/api/problems?${params.toString()}`);
  state.problems = data.problems;
  state.categories = data.categories;
  if (!state.selectedId && state.problems[0]) {
    state.selectedId = state.problems[0].id;
  }
  if (state.selectedId && !state.problems.some((item) => item.id === state.selectedId)) {
    state.selectedId = state.problems[0] ? state.problems[0].id : null;
  }
  renderFilters();
  renderProblemList();
  $("suite-count").textContent = `${state.problems.length} problem${state.problems.length === 1 ? "" : "s"}`;
  if (state.selectedId) {
    await loadDetail(state.selectedId);
  } else {
    state.detail = null;
    renderViews();
  }
}

function scrollStageIntoView() {
  if (window.matchMedia("(max-width: 980px)").matches) {
    document.querySelector(".stage")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

async function loadDetail(problemId, { scroll = false } = {}) {
  state.selectedId = problemId;
  state.detail = await api(`/api/problems/${encodeURIComponent(problemId)}`);
  renderProblemList();
  renderViews();
  if (scroll) scrollStageIntoView();
}

function renderFilters() {
  const select = $("filter-category");
  const current = select.value;
  select.innerHTML = `<option value="">All categories</option>` + state.categories
    .map((category) => `<option value="${escapeHtml(category)}">${escapeHtml(category)}</option>`)
    .join("");
  select.value = current;
}

function renderProblemList() {
  const root = $("problem-list");
  if (!state.problems.length) {
    root.innerHTML = `<div class="empty">No problems match these filters.</div>`;
    return;
  }
  root.innerHTML = state.problems.map((problem) => `
    <button class="problem-card ${problem.id === state.selectedId ? "is-active" : ""}" data-id="${escapeHtml(problem.id)}" role="option">
      <div class="meta-row">${tierChip(problem.tier)}${sourceChip(problem.source)}<span class="chip">${escapeHtml(problem.category)}</span></div>
      <strong>${escapeHtml(problem.title)}</strong>
      <span>${escapeHtml(problem.id)}</span>
    </button>
  `).join("");
}

function selectedOrEmpty(message) {
  if (state.detail) return null;
  return `<div class="empty">${escapeHtml(message)}</div>`;
}

function renderExplore() {
  const empty = selectedOrEmpty("Select a problem to inspect its prompt and verifier.");
  if (empty) {
    $("view-explore").innerHTML = empty;
    return;
  }
  const problem = state.detail;
  $("view-explore").innerHTML = `
    <div class="hero">
      <div>
        <div class="meta-row">${tierChip(problem.tier)}${sourceChip(problem.source)}<span class="chip">${escapeHtml(problem.category)}</span></div>
        <h2>${escapeHtml(problem.title)}</h2>
        <p>The prompt is the hard part. The verifier beside it is the cheap, deterministic check.</p>
      </div>
      <button class="btn primary" data-jump="playground">Open playground</button>
    </div>
    <div class="grid-2">
      <article class="panel">
        <h3>Natural-language prompt</h3>
        <p class="prompt">${escapeHtml(problem.prompt)}</p>
        <h3 style="margin-top:18px">Candidate format</h3>
        <p class="format">${escapeHtml(problem.solution_format)}</p>
        <div class="limits-grid">
          <div class="stat"><b>${escapeHtml(problem.limits.verifier.timeout_seconds)}s</b><span>verifier timeout</span></div>
          <div class="stat"><b>${escapeHtml(problem.limits.verifier.memory_mb)} MB</b><span>verifier memory</span></div>
          <div class="stat"><b>${escapeHtml(problem.limits.solver.timeout_seconds)}s</b><span>solver timeout</span></div>
          <div class="stat"><b>${escapeHtml(problem.limits.solver.memory_mb)} MB</b><span>solver memory</span></div>
        </div>
      </article>
      <article class="panel">
        <h3>verifier.py</h3>
        <pre class="code">${escapeHtml(problem.verifier_source)}</pre>
      </article>
    </div>
  `;
}

function caseButtons(problem) {
  const valid = problem.cases.valid.map((item) =>
    `<button class="btn case-btn" data-case="${escapeHtml(item.id)}">valid · ${escapeHtml(item.id)}</button>`
  );
  const invalid = problem.cases.invalid.map((item) =>
    `<button class="btn case-btn" data-case="${escapeHtml(item.id)}">${escapeHtml(item.kind)} · ${escapeHtml(item.id)}</button>`
  );
  return [...valid, ...invalid].join("");
}

function renderPlayground() {
  const empty = selectedOrEmpty("Select a problem to open the live verifier playground.");
  if (empty) {
    $("view-playground").innerHTML = empty;
    return;
  }
  const problem = state.detail;
  const sameProblem = state.playgroundProblemId === problem.id;
  const previous = sameProblem && $("candidate-input")
    ? $("candidate-input").value
    : (problem.cases.valid[0]?.raw || "");
  state.playgroundProblemId = problem.id;
  $("view-playground").innerHTML = `
    <div class="hero">
      <div>
        <div class="meta-row">${tierChip(problem.tier)}${sourceChip(problem.source)}</div>
        <h2>Verifier playground</h2>
        <p>${escapeHtml(problem.title)}. Load a known case or paste a custom candidate, then run the isolated subprocess verifier.</p>
      </div>
    </div>
    <div class="grid-2">
      <article class="panel">
        <h3>Candidate</h3>
        <div class="actions">${caseButtons(problem)}</div>
        <textarea id="candidate-input" spellcheck="false">${escapeHtml(previous)}</textarea>
        <div class="actions">
          <button class="btn primary" id="verify-btn">Verify</button>
        </div>
      </article>
      <article class="panel">
        <h3>Verifier result</h3>
        <div id="verify-result" class="empty">No verification run yet.</div>
      </article>
    </div>
  `;
}

function renderVerifyResult(result) {
  const root = $("verify-result");
  if (!root) return;
  const passed = Boolean(result.ok);
  root.className = `result ${passed ? "pass" : "fail"}`;
  root.innerHTML = `
    <h4>${passed ? "Accepted" : "Rejected"}</h4>
    <div class="kv">
      <span>code</span><div>${escapeHtml(result.code)}</div>
      <span>reason</span><div>${escapeHtml(result.reason)}</div>
      <span>latency</span><div>${escapeHtml(result.latency_ms)} ms</div>
      <span>metrics</span><div>${escapeHtml(JSON.stringify(result.metrics || {}))}</div>
      <span>timed out</span><div>${escapeHtml(result.timed_out)}</div>
    </div>
  `;
}

function renderSoundness() {
  const reports = state.soundness;
  $("view-soundness").innerHTML = `
    <div class="hero">
      <div>
        <h2>Soundness inspector</h2>
        <p>Runs the real validator: hygiene, determinism, latency budget, valid witnesses, and adversarial cases.</p>
      </div>
      <div class="actions">
        <button class="btn" id="soundness-one">Check selected problem</button>
        <button class="btn primary" id="soundness-suite">Check full suite</button>
      </div>
    </div>
    ${reports ? reports.map(renderSoundnessReport).join("") : `<div class="empty">Run a soundness check to see itemized results.</div>`}
  `;
}

function renderSoundnessReport(report) {
  return `
    <article class="panel" style="margin-bottom:14px">
      <h3>${escapeHtml(report.problem_id)} · ${report.ok ? "PASS" : "FAIL"} · max ${escapeHtml(report.max_verify_latency_ms)} ms</h3>
      <div class="check-list">
        ${report.checks.map((check) => `
          <div class="check ${check.ok ? "ok" : ""}">
            <span class="dot"></span>
            <div>
              <strong>${check.ok ? "PASS" : "FAIL"} · ${escapeHtml(check.name)}</strong>
              <small>${escapeHtml(check.detail)}</small>
            </div>
            <time>${check.latency_ms != null ? `${escapeHtml(check.latency_ms)} ms` : "—"}</time>
          </div>
        `).join("")}
      </div>
    </article>
  `;
}

function renderGenerate() {
  const families = (state.meta?.families || []).map((family) =>
    `<option value="${escapeHtml(family.id)}">Tier ${escapeHtml(family.tier)} · ${escapeHtml(family.id)}</option>`
  ).join("");
  $("view-generate").innerHTML = `
    <div class="hero">
      <div>
        <h2>Fresh instance generator</h2>
        <p>Mint a new offline parametric instance, validate its verifier, and open it immediately. This is the agent-CAPTCHA loop: a new puzzle, a cheap check.</p>
      </div>
    </div>
    <article class="panel stack">
      <label>Tier
        <select id="gen-tier">
          <option value="">Any tier</option>
          <option value="1">Tier 1</option>
          <option value="2">Tier 2</option>
          <option value="3">Tier 3</option>
        </select>
      </label>
      <label>Template
        <select id="gen-family">
          <option value="">Match tier / seed</option>
          ${families}
        </select>
      </label>
      <label>Seed
        <input id="gen-seed" type="number" value="${Date.now() % 100000}" />
      </label>
      <button class="btn primary" id="generate-btn">Generate and validate</button>
      <div id="generate-status" class="empty">No fresh instance yet.</div>
    </article>
  `;
}

function renderCaptcha() {
  if (state.captchaForm.seed == null) {
    state.captchaForm.seed = Math.floor(Math.random() * 100000);
  }
  const families = (state.meta?.families || []).map((family) =>
    `<option value="${escapeHtml(family.id)}" ${state.captchaForm.family === family.id ? "selected" : ""}>Tier ${escapeHtml(family.tier)} · ${escapeHtml(family.id)}</option>`
  ).join("");
  const issued = state.captcha;
  const problem = issued?.problem;
  $("view-captcha").innerHTML = `
    <div class="hero">
      <div>
        <h2>Agent CAPTCHA</h2>
        <p>Issue a fresh problem. The feed returns the prompt and the witness format. It does not return the known witness or the verifier source. Submit a witness and the isolated checker grades it.</p>
      </div>
    </div>
    <article class="panel stack">
      <label>Tier
        <select id="captcha-tier">
          <option value="" ${state.captchaForm.tier === "" ? "selected" : ""}>Any tier</option>
          <option value="1" ${state.captchaForm.tier === "1" ? "selected" : ""}>Tier 1</option>
          <option value="2" ${state.captchaForm.tier === "2" ? "selected" : ""}>Tier 2</option>
          <option value="3" ${state.captchaForm.tier === "3" ? "selected" : ""}>Tier 3</option>
        </select>
      </label>
      <label>Template
        <select id="captcha-family">
          <option value="" ${state.captchaForm.family === "" ? "selected" : ""}>Match tier / seed</option>
          ${families}
        </select>
      </label>
      <label>Seed
        <input id="captcha-seed" type="number" value="${escapeHtml(state.captchaForm.seed)}" />
      </label>
      <button class="btn primary" id="captcha-issue">Issue challenge</button>
    </article>
    ${problem ? `
      <article class="panel" style="margin-top:16px">
        <div class="meta-row">${tierChip(problem.tier)}<span class="chip">${escapeHtml(issued.challenge_id)}</span><span class="chip">${issued.accepted ? "accepted" : "open"}</span></div>
        <h3>${escapeHtml(problem.title)}</h3>
        <p class="prompt">${escapeHtml(problem.prompt)}</p>
        <h3 style="margin-top:18px">Candidate format</h3>
        <p class="format">${escapeHtml(problem.solution_format)}</p>
        <p class="format">Attempts so far: ${escapeHtml(issued.attempts)}</p>
        <textarea id="captcha-candidate" spellcheck="false">${escapeHtml(issued.candidate || "")}</textarea>
        <div class="actions">
          <button class="btn primary" id="captcha-submit">Submit witness</button>
        </div>
        <div id="captcha-result">${captchaResultHtml(issued.result)}</div>
      </article>
    ` : `<div class="empty">No challenge issued yet.</div>`}
  `;
}

function captchaResultHtml(result) {
  if (!result) return `<div class="empty">No submission yet.</div>`;
  const passed = Boolean(result.ok);
  return `
    <div class="result ${passed ? "pass" : "fail"}">
      <h4>${passed ? "Accepted" : "Rejected"}</h4>
      <div class="kv">
        <span>code</span><div>${escapeHtml(result.code)}</div>
        <span>reason</span><div>${escapeHtml(result.reason)}</div>
        <span>latency</span><div>${escapeHtml(result.latency_ms)} ms</div>
        <span>attempts</span><div>${escapeHtml(result.attempts)}</div>
      </div>
    </div>
  `;
}

function renderEval() {
  const reports = state.evalReports;
  $("view-eval").innerHTML = `
    <div class="hero">
      <div>
        <h2>Eval and asymmetry</h2>
        <p>Runs oracle, baseline, and naive solvers against the live suite and records pass rates, failure modes, and solve versus verify latency.</p>
      </div>
      <button class="btn primary" id="eval-btn">Run live eval</button>
    </div>
    ${reports ? renderEvalDashboard(reports) : `<div class="empty">Run the harness to populate the dashboard.</div>`}
  `;
}

function passRateByTier(report) {
  const tiers = { 1: { pass: 0, total: 0 }, 2: { pass: 0, total: 0 }, 3: { pass: 0, total: 0 } };
  for (const item of report.results) {
    tiers[item.tier].total += 1;
    if (item.passed) tiers[item.tier].pass += 1;
  }
  return tiers;
}

function renderEvalDashboard(reports) {
  return reports.map((report) => {
    const tiers = passRateByTier(report);
    const modes = report.modes || {};
    return `
      <article class="panel" style="margin-bottom:16px">
        <h3>${escapeHtml(report.solver)} · ${escapeHtml(report.passed)}/${escapeHtml(report.problems)} passed</h3>
        <div class="grid-2">
          <div>
            <p class="format">Pass rate by tier</p>
            <div class="bars">
              ${[1, 2, 3].map((tier) => {
                const total = tiers[tier].total || 1;
                const pct = Math.round((tiers[tier].pass / total) * 100);
                return `<div class="bar-row"><span>Tier ${tier}</span><div class="bar-track"><div class="bar-fill pass" style="width:${pct}%"></div></div><span class="mono">${pct}%</span></div>`;
              }).join("")}
            </div>
          </div>
          <div>
            <p class="format">Failure modes</p>
            <div class="bars">
              ${Object.entries(modes).map(([mode, count]) => {
                const pct = report.problems ? Math.round((count / report.problems) * 100) : 0;
                const klass = mode === "valid" ? "pass" : "fail";
                return `<div class="bar-row"><span>${escapeHtml(mode)}</span><div class="bar-track"><div class="bar-fill ${klass}" style="width:${pct}%"></div></div><span class="mono">${escapeHtml(count)}</span></div>`;
              }).join("")}
            </div>
          </div>
        </div>
        <table class="table" style="margin-top:16px">
          <thead><tr><th>Problem</th><th>Tier</th><th>Mode</th><th>Solve ms</th><th>Verify ms</th><th>Ratio</th></tr></thead>
          <tbody>
            ${report.results.map((item) => `
              <tr>
                <td class="mono">${escapeHtml(item.problem_id)}</td>
                <td>${escapeHtml(item.tier)}</td>
                <td>${escapeHtml(item.mode)}</td>
                <td class="mono">${escapeHtml(item.solve_latency_ms)}</td>
                <td class="mono">${item.verify_latency_ms == null ? "—" : escapeHtml(item.verify_latency_ms)}</td>
                <td class="mono">${item.asymmetry_ratio == null ? "—" : escapeHtml(Number(item.asymmetry_ratio).toFixed(3))}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </article>
    `;
  }).join("");
}

function renderViews() {
  renderExplore();
  renderPlayground();
  renderSoundness();
  renderGenerate();
  renderCaptcha();
  renderEval();
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("is-active", tab.dataset.view === view);
  });
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("is-active", section.id === `view-${view}`);
  });
}

async function runVerify() {
  if (!state.detail) return;
  const candidate = $("candidate-input").value;
  setBusy(true);
  try {
    const result = await api(`/api/problems/${encodeURIComponent(state.detail.id)}/verify`, {
      method: "POST",
      body: JSON.stringify({ candidate }),
    });
    renderVerifyResult(result);
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

async function runSoundness(scope) {
  setBusy(true);
  try {
    if (scope === "one") {
      if (!state.selectedId) throw new Error("select a problem first");
      const data = await api(`/api/problems/${encodeURIComponent(state.selectedId)}/soundness`, {
        method: "POST",
        body: JSON.stringify({ repeats: 2 }),
      });
      state.soundness = data.reports;
    } else {
      const data = await api("/api/soundness", {
        method: "POST",
        body: JSON.stringify({ repeats: 2 }),
      });
      state.soundness = data.reports;
    }
    renderSoundness();
    toast(state.soundness.every((report) => report.ok) ? "Soundness passed" : "Soundness found failures");
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

async function runGenerate() {
  setBusy(true);
  try {
    const tier = $("gen-tier").value;
    const family = $("gen-family").value;
    const seed = $("gen-seed").value;
    const body = { seed: Number(seed) };
    if (tier) body.tier = Number(tier);
    if (family) body.family = family;
    const data = await api("/api/generate", { method: "POST", body: JSON.stringify(body) });
    $("filter-tier").value = "";
    $("filter-category").value = "";
    await loadSuite();
    await loadDetail(data.problem.id, { scroll: true });
    setView("playground");
    toast(`Generated ${data.problem.id}`);
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

function readCaptchaForm() {
  const tier = $("captcha-tier");
  const family = $("captcha-family");
  const seed = $("captcha-seed");
  const candidate = $("captcha-candidate");
  if (tier) state.captchaForm.tier = tier.value;
  if (family) state.captchaForm.family = family.value;
  if (seed && seed.value !== "") state.captchaForm.seed = Number(seed.value);
  if (candidate && state.captcha) state.captcha.candidate = candidate.value;
}

async function runCaptchaIssue() {
  readCaptchaForm();
  setBusy(true);
  try {
    const body = { seed: Number(state.captchaForm.seed) };
    if (state.captchaForm.tier) body.tier = Number(state.captchaForm.tier);
    if (state.captchaForm.family) body.family = state.captchaForm.family;
    const data = await api("/api/captcha", { method: "POST", body: JSON.stringify(body) });
    state.captcha = { ...data, candidate: "", result: null };
    renderCaptcha();
    toast(`Issued ${data.challenge_id}`);
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

async function runCaptchaSubmit() {
  readCaptchaForm();
  if (!state.captcha) return;
  setBusy(true);
  try {
    const result = await api(`/api/captcha/${encodeURIComponent(state.captcha.challenge_id)}/submit`, {
      method: "POST",
      body: JSON.stringify({ candidate: state.captcha.candidate || "" }),
    });
    state.captcha.attempts = result.attempts;
    state.captcha.accepted = result.accepted;
    state.captcha.result = result;
    renderCaptcha();
    toast(result.ok ? "Witness accepted" : "Witness rejected");
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

async function runEval() {
  setBusy(true);
  try {
    const data = await api("/api/eval", {
      method: "POST",
      body: JSON.stringify({ solvers: ["oracle", "baseline", "naive"] }),
    });
    state.evalReports = data.reports;
    renderEval();
    toast("Eval complete");
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

document.addEventListener("click", async (event) => {
  const tab = event.target.closest(".tab");
  if (tab) {
    setView(tab.dataset.view);
    scrollStageIntoView();
    return;
  }
  const card = event.target.closest(".problem-card");
  if (card) {
    await loadDetail(card.dataset.id, { scroll: true });
    return;
  }
  const jump = event.target.closest("[data-jump]");
  if (jump) {
    setView(jump.dataset.jump);
    return;
  }
  const caseBtn = event.target.closest("[data-case]");
  if (caseBtn && state.detail) {
    const all = [...state.detail.cases.valid, ...state.detail.cases.invalid];
    const match = all.find((item) => item.id === caseBtn.dataset.case);
    if (match && $("candidate-input")) {
      $("candidate-input").value = match.raw;
    }
    return;
  }
  if (event.target.id === "verify-btn") await runVerify();
  if (event.target.id === "soundness-one") await runSoundness("one");
  if (event.target.id === "soundness-suite") await runSoundness("suite");
  if (event.target.id === "generate-btn") await runGenerate();
  if (event.target.id === "captcha-issue") await runCaptchaIssue();
  if (event.target.id === "captcha-submit") await runCaptchaSubmit();
  if (event.target.id === "eval-btn") await runEval();
});

document.addEventListener("input", (event) => {
  if (event.target.id === "captcha-seed" || event.target.id === "captcha-candidate") {
    readCaptchaForm();
  }
});

document.addEventListener("change", (event) => {
  if (event.target.id === "captcha-tier" || event.target.id === "captcha-family" || event.target.id === "captcha-seed") {
    readCaptchaForm();
  }
});

$("filter-tier").addEventListener("change", () => loadSuite().catch((error) => toast(error.message)));
$("filter-category").addEventListener("change", () => loadSuite().catch((error) => toast(error.message)));

(async function boot() {
  try {
    state.meta = await api("/api/meta");
    await loadSuite();
    renderViews();
  } catch (error) {
    toast(error.message);
  }
})();
