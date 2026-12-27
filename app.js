const FAMILIES = {
  1: [
    { id: "balanced_partition", label: "Balanced partition" },
    { id: "hop_sequence", label: "Hop sequence" },
  ],
  2: [
    { id: "independent_set", label: "Independent set" },
    { id: "nonogram", label: "Nonogram" },
  ],
  3: [
    { id: "argon2_pow", label: "Argon2id proof of work" },
    { id: "hybrid_preimage", label: "Hybrid Argon2id preimage" },
    { id: "wide_subset_sum", label: "Wide subset sum" },
  ],
};

const state = {
  tier: 1,
  family: "balanced_partition",
  session: null,
  timer: null,
  busy: false,
};

const $ = (id) => document.getElementById(id);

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

function publicOrigin() {
  return window.location.origin;
}

function challengeUrl(session) {
  return session ? `${publicOrigin()}/c/${session.session_id}` : "";
}

function agentPrompt(session) {
  if (!session) return "";
  const url = challengeUrl(session);
  return [
    `Open ${url}`,
    "Read the challenge brief, solve the hard problem, and POST the JSON witness to the submit endpoint listed on that page.",
    "The server verifies the answer deterministically. Do not ask a human for the witness.",
  ].join("\n");
}

function fillFamilies() {
  const select = $("family-select");
  const options = FAMILIES[state.tier] || [];
  select.innerHTML = options
    .map((family) => `<option value="${family.id}">${family.label}</option>`)
    .join("");
  if (!options.some((family) => family.id === state.family)) {
    state.family = options[0]?.id || "";
  }
  select.value = state.family;
}

function setTier(tier) {
  state.tier = Number(tier);
  document.querySelectorAll(".tier-btn").forEach((button) => {
    button.classList.toggle("is-active", Number(button.dataset.tier) === state.tier);
  });
  fillFamilies();
}

function renderSession(session) {
  state.session = session;
  const url = challengeUrl(session);
  const prompt = agentPrompt(session);
  $("challenge-url").value = url;
  $("agent-prompt").value = prompt;
  $("copy-url").disabled = !session;
  $("copy-prompt").disabled = !session;

  const unlocked = Boolean(session?.unlocked);
  const waiting = Boolean(session) && !unlocked;
  const pill = $("status-pill");
  pill.textContent = !session ? "Idle" : unlocked ? "Unlocked" : "Waiting";
  pill.className = `status-pill ${!session ? "" : unlocked ? "unlocked" : "waiting"}`;

  const gate = $("live-gate");
  if (!session) {
    gate.className = "gate idle";
    gate.innerHTML = "<strong>Ready</strong><p>Start a session, then hand the URL to an agent. This page watches for the result.</p>";
  } else if (unlocked) {
    const latency = session.last_result?.latency_ms;
    gate.className = "gate unlocked";
    gate.innerHTML = `<strong>Unlocked</strong><p>The agent witness verified${latency != null ? ` in ${latency} ms` : ""}. Credits are topping up as the feed continues.</p>`;
  } else {
    gate.className = "gate locked";
    gate.innerHTML = "<strong>Waiting</strong><p>Give the challenge URL or agent prompt to any AI agent. This page is watching for the result.</p>";
  }

  $("latency-stat").textContent = session?.last_result?.latency_ms != null ? `${session.last_result.latency_ms} ms` : "—";
  $("credits-stat").textContent = String(session?.credits || 0);
  $("solves-stat").textContent = String(session?.history?.length || 0);
  $("next-btn").hidden = !unlocked;

  const brief = $("challenge-brief");
  if (!session) {
    brief.className = "brief empty";
    brief.textContent = "No active challenge yet.";
    return;
  }
  brief.className = "brief";
  brief.innerHTML = "";
  const title = document.createElement("strong");
  title.textContent = session.challenge.title;
  const meta = document.createElement("p");
  meta.className = "meta";
  meta.textContent = `Tier ${session.challenge.tier} · ${session.challenge.category} · ${waiting ? "awaiting agent" : "feed advanced"}`;
  const promptNode = document.createElement("p");
  promptNode.className = "prompt";
  promptNode.textContent = session.challenge.prompt;
  brief.append(title, meta, promptNode);
}

async function copyText(value, okMessage) {
  if (!value) return;
  try {
    await navigator.clipboard.writeText(value);
    toast(okMessage);
  } catch (error) {
    toast(value);
  }
}

async function startSession() {
  if (state.busy) return;
  state.busy = true;
  $("start-btn").disabled = true;
  try {
    const session = await api("/api/captcha/sessions", {
      method: "POST",
      body: JSON.stringify({ tier: state.tier, family: state.family }),
    });
    renderSession(session);
    startPolling();
    toast("Challenge session ready");
  } catch (error) {
    toast(error.message);
  } finally {
    state.busy = false;
    $("start-btn").disabled = false;
  }
}

async function pollStatus() {
  if (!state.session) return;
  try {
    const status = await api(`/c/${encodeURIComponent(state.session.session_id)}/status`);
    const wasLocked = !state.session.unlocked;
    renderSession(status);
    if (wasLocked && status.unlocked) {
      toast(`Unlocked in ${status.last_result?.latency_ms ?? "?"} ms`);
    }
  } catch (error) {
    toast(error.message);
  }
}

function startPolling() {
  clearInterval(state.timer);
  state.timer = setInterval(pollStatus, 1000);
}

document.querySelectorAll(".tier-btn").forEach((button) => {
  button.addEventListener("click", () => setTier(button.dataset.tier));
});
$("family-select").addEventListener("change", (event) => {
  state.family = event.target.value;
});
$("start-btn").addEventListener("click", startSession);
$("next-btn").addEventListener("click", startSession);
$("copy-url").addEventListener("click", () => copyText($("challenge-url").value, "Challenge URL copied"));
$("copy-prompt").addEventListener("click", () => copyText($("agent-prompt").value, "Agent prompt copied"));

fillFamilies();
renderSession(null);
