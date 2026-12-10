// SocialRadar frontend.
// Plain JavaScript, no libraries. Every number and list on the page comes
// from the FastAPI backend through fetch().

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

const $ = (selector) => document.querySelector(selector);

const PLATFORM_NAMES = { bluesky: "Bluesky", threads: "Threads" };
const STATUS_NAMES = { new: "New", saved: "Saved", contacted: "Contacted", dismissed: "Dismissed" };
// Button text for moving a lead to a status.
const STATUS_ACTIONS = { new: "Restore", saved: "Save", contacted: "Mark contacted", dismissed: "Dismiss" };

// ---------------------------------------------------------------------------
// Session: keep JWTs for this tab. Browsers that block storage can still
// sign in for the current page. Never persist passwords or tokens in URLs.
// ---------------------------------------------------------------------------

const TOKEN_KEY = "socialradar_token";
let sessionToken = null;
let currentUser = null;
let sessionVersion = 0;
const activeRequests = new Set();
try {
  sessionToken = sessionStorage.getItem(TOKEN_KEY);
  // Remove tokens written by the older persistent-storage implementation.
  localStorage.removeItem(TOKEN_KEY);
} catch (error) { /* Storage may be blocked; use memory for this page. */ }
const getToken = () => sessionToken;
const isAdmin = () => currentUser?.role === "admin";

class SessionChangedError extends Error {
  constructor() { super(""); this.silent = true; }
}

function saveToken(token) {
  sessionToken = token;
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch (error) { /* The in-memory session still works. */ }
}

/** Fetch JSON with a deadline, including authentication form requests. */
async function request(path, config = {}, version = sessionVersion) {
  const controller = new AbortController();
  activeRequests.add(controller);
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(path, { ...config, signal: controller.signal, cache: "no-store" });
    const data = response.status === 204 ? null : await response.json().catch(() => null);
    if (version !== sessionVersion) throw new SessionChangedError();
    return { response, data };
  } catch (error) {
    if (version !== sessionVersion) throw new SessionChangedError();
    if (error.silent) throw error;
    throw new Error(error.name === "AbortError"
      ? "The server took too long to respond. Please try again."
      : "Cannot reach the server. Check your connection and try again.");
  } finally {
    clearTimeout(timer);
    activeRequests.delete(controller);
  }
}

/** Call the authenticated API and return parsed JSON. */
async function api(path, options = {}) {
  const token = getToken();
  if (!token) throw new SessionChangedError();
  const config = { method: options.method || "GET", headers: { Authorization: `Bearer ${token}` } };
  if (options.body !== undefined) {
    config.headers["Content-Type"] = "application/json";
    config.body = JSON.stringify(options.body);
  }
  const { response, data } = await request(path, config);
  if (response.status === 401) {
    endSession("Your session has expired. Please log in again.");
    throw new SessionChangedError();
  }
  if (!response.ok) throw new Error(readError(data, response.status));
  if (response.status !== 204 && data === null) throw new Error("The server returned an unreadable response. Please try again.");
  return data;
}

/** Turn a FastAPI error body into one line of text. */
function readError(data, status) {
  if (data && typeof data.detail === "string") {
    return data.detail; // business error: {"detail": "Tracker not found"}
  }
  if (data && Array.isArray(data.detail)) {
    // validation error: {"detail": [{"loc": [...], "msg": "..."}]}
    return data.detail
      .map((item) => {
        const field = item.loc.filter((part) => part !== "body").join(".");
        const message = item.msg.replace(/^Value error, /, "");
        return field ? `${field}: ${message}` : message;
      })
      .join("; ");
  }
  return `Request failed (${status})`;
}

/** Escape text before putting it into innerHTML. */
function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatTime(isoString) {
  return new Date(isoString).toLocaleString([], {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "a, b\nc" -> ["a", "b", "c"] */
function parseList(text) {
  return text
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter((item) => item !== "");
}

// --- notice line (result of the last action) --------------------------------

let noticeTimer = null;
let notificationBaseline = null;
let pollingNotifications = false;

function showNotice(text, isError = false) {
  if (!currentUser) return;
  const notice = $("#notice");
  clearTimeout(noticeTimer);
  notice.textContent = text;
  notice.classList.toggle("error", isError);
  notice.hidden = false;
  if (!isError) noticeTimer = setTimeout(clearNotice, 6000);
}

function clearNotice() {
  clearTimeout(noticeTimer);
  $("#notice").hidden = true;
}

// --- loading / error / empty states -----------------------------------------

// A slower earlier refresh must not replace the result of a newer one.
const loadVersions = new Map();
function beginLoad(name) {
  const version = (loadVersions.get(name) || 0) + 1;
  const session = sessionVersion;
  loadVersions.set(name, version);
  return () => loadVersions.get(name) === version && sessionVersion === session;
}

function showLoading(container) {
  // Only on the first load, so the page does not flicker on every refresh.
  if (container.innerHTML === "") {
    container.innerHTML = '<p class="state">Loading…</p>';
  }
}

function showLoadError(container, error) {
  if (error.silent || !currentUser) return;
  container.innerHTML = `<p class="state error">Could not load data<span>${escapeHtml(error.message)}</span></p>`;
}

/** A short title and, optionally, a second line that says what to do next. */
function emptyState(title, hint = "") {
  return `<p class="state">${title}${hint ? `<span>${hint}</span>` : ""}</p>`;
}

function showFormError(element, message) {
  element.textContent = message;
  element.hidden = message === "";
}

/**
 * Two-step confirmation for delete buttons instead of a popup.
 * First click: the button changes to "Confirm delete" and we return false.
 * Second click within 4 seconds: we return true.
 */
function confirmClick(button) {
  if (button.dataset.armed === "yes") return true;
  const originalText = button.textContent;
  button.dataset.armed = "yes";
  button.textContent = "Confirm delete";
  button.classList.add("danger-armed");
  setTimeout(() => {
    if (!button.isConnected) return;
    button.dataset.armed = "";
    button.textContent = originalText;
    button.classList.remove("danger-armed");
  }, 4000);
  return false;
}

/** Run an action that changes data, then refresh the current view. */
async function runAction(action, successMessage) {
  const version = sessionVersion;
  try {
    const result = await action();
    if (version !== sessionVersion) return;
    const message = typeof successMessage === "function" ? successMessage(result) : successMessage;
    if (message) showNotice(message);
  } catch (error) {
    if (error.silent || version !== sessionVersion) return;
    showNotice(error.message, true);
  }
  await refresh();
}

// ---------------------------------------------------------------------------
// Shared rendering
// ---------------------------------------------------------------------------

function platformLabel(platform) {
  return `<span class="meta">${PLATFORM_NAMES[platform]}</span>`;
}

function demoTag(post) {
  const label = post.source === "demo" ? "demo" : post.source === "bluesky" ? "Bluesky API" : "manual";
  return `<span class="tag tag-demo">${label}</span>`;
}

/**
 * Escape the post text and wrap the matched keywords in <mark>.
 * Keywords are stored in lowercase with single spaces, so the search
 * ignores case and allows any whitespace between the words.
 */
function highlightKeywords(text, keywords) {
  if (keywords.length === 0) return escapeHtml(text);

  const patterns = keywords.map((keyword) =>
    keyword
      .split(" ")
      .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .join("\\s+")
  );
  const regex = new RegExp(patterns.join("|"), "giu");

  let result = "";
  let position = 0;
  for (const found of text.matchAll(regex)) {
    result += escapeHtml(text.slice(position, found.index));
    result += `<mark>${escapeHtml(found[0])}</mark>`;
    position = found.index + found[0].length;
  }
  return result + escapeHtml(text.slice(position));
}

function postLink(post) {
  const label = post.source === "demo" ? "Demo link" : post.source === "manual" ? "Provided link (manual)" : "Original post";
  return `<a href="${escapeHtml(post.url)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
}

/** One matched post. `withActions` adds the lead status buttons. */
function renderMatch(match, withActions) {
  const keywords = escapeHtml(match.matched_keywords.join(", "));
  const buttons = withActions
    ? match.allowed_statuses
        .map(
          (status) =>
            `<button type="button" data-action="set-status" data-id="${match.id}" data-status="${status}">${STATUS_ACTIONS[status]}</button>`
        )
        .join("")
    : "";

  return `
    <li class="lead-${match.status}">
      <div class="row-head">
        <span class="author">${escapeHtml(match.post.author)}</span>
        ${platformLabel(match.post.platform)}
        <span class="time">${formatTime(match.post.published_at || match.created_at)}</span>
        ${demoTag(match.post)}
        <span class="status status-${match.status}">${STATUS_NAMES[match.status]}</span>
      </div>
      <p class="post-text">${highlightKeywords(match.post.text, match.matched_keywords)}</p>
      <details class="priority-explanation"><summary>Priority ${match.priority_score}/100 · ${match.still_matches ? "Why this lead?" : "Retained history"}</summary><ul>${match.priority_reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join("")}</ul><p class="hint">Rule-based priority, not a conversion probability.</p></details>
      <p class="match-line">${escapeHtml(match.tracker_name)}<span class="meta">${keywords}</span></p>
      <div class="actions ${withActions ? "" : "actions-bare"}">
        ${buttons}
        ${postLink(match.post)}
      </div>
    </li>`;
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

let assistantProposal = null;
let assistantBusy = false;
let discoveryBusy = false;

async function loadAssistantStatus() {
  const isLatest = beginLoad("assistantStatus");
  try {
    const status = await api("/api/assistant/status");
    if (!isLatest()) return;
    $("#assistant-status").textContent = status.enabled
      ? `Gemini connected · up to ${status.daily_user_limit} new suggestions per day · review before saving.`
      : "Gemini is not connected yet. Configure a tracker manually while the free project is being set up.";
    $("#assistant-submit").disabled = !status.enabled || assistantBusy;
  } catch (error) {
    if (!error.silent && isLatest()) $("#assistant-status").textContent = "Could not check the AI assistant. Try refreshing.";
  }
}

$("#assistant-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#assistant-submit");
  if (button.disabled || assistantBusy || !event.currentTarget.reportValidity()) return;
  const isLatest = beginLoad("assistantProposal");
  const description = $("#assistant-description").value.trim();
  button.disabled = true;
  assistantBusy = true;
  button.textContent = "Preparing suggestions…";
  assistantProposal = null;
  $("#assistant-proposal").hidden = true;
  showFormError($("#assistant-error"), "");
  try {
    const result = await api("/api/assistant/suggest", {method: "POST", body: {
      description, language: $("#assistant-language").value,
    }});
    if (!isLatest()) return;
    assistantProposal = result;
    const box = $("#assistant-proposal");
    box.innerHTML = `<h3>${escapeHtml(result.name)}</h3>
      <p><strong>Keywords:</strong> ${result.keywords.map(escapeHtml).join(" · ")}</p>
      <p><strong>Exclusions:</strong> ${result.excluded_keywords.length ? result.excluded_keywords.map(escapeHtml).join(" · ") : "None suggested"}</p>
      <p>${escapeHtml(result.explanation)}</p>
      <p class="hint">Generated by Gemini${result.cached ? " · reused your recent suggestion" : ""}. Suggestions can be wrong. Nothing has been saved yet.</p>
      <button type="button" id="assistant-apply" class="primary">Review in tracker form →</button>`;
    box.hidden = false;
  } catch (error) {
    if (!error.silent && isLatest()) showFormError($("#assistant-error"), error.message);
  } finally {
    if (isLatest()) { assistantBusy = false; button.disabled = false; button.textContent = "Suggest name & keywords"; }
  }
});

$("#assistant-proposal").addEventListener("click", (event) => {
  if (!event.target.closest("#assistant-apply") || !assistantProposal) return;
  resetTrackerForm();
  $("#tracker-name").value = assistantProposal.name;
  $("#tracker-keywords").value = assistantProposal.keywords.join("\n");
  $("#tracker-excluded").value = assistantProposal.excluded_keywords.join("\n");
  $("#tracker-request-only").checked = true;
  window.location.hash = "trackers";
  $("#tracker-form").scrollIntoView({block: "nearest"});
});

async function loadDiscoveryShortcuts() {
  const isLatest = beginLoad("discoveryShortcuts");
  try {
    const list = await api("/api/trackers");
    if (!isLatest()) return;
    $("#dashboard-searches").innerHTML = list.filter(t => t.is_active && t.platforms.includes("bluesky")).map(t =>
      `<div class="discovery-shortcut"><span>${escapeHtml(t.name)}</span><button type="button" data-discover="${t.id}">Find client requests</button></div>`
    ).join("") || '<p class="hint">Start with the assistant above, or <a href="#trackers">create your first tracker</a>.</p>';
  } catch (error) {
    if (!error.silent && isLatest()) showLoadError($("#dashboard-searches"), error);
  }
}

$("#dashboard-searches").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-discover]");
  if (button) runDiscovery(Number(button.dataset.discover), button);
});

async function runDiscovery(id, button) {
  if (button.disabled || discoveryBusy) return;
  discoveryBusy = true;
  const isLatest = beginLoad("discoveryResult");
  button.disabled = true;
  button.textContent = "Finding requests…";
  const box = $("#discovery-result");
  box.hidden = false;
  box.textContent = "Searching the last 72 hours on Bluesky and checking request intent…";
  try {
    const result = await api(`/api/trackers/${id}/discover`, {method: "POST"});
    if (!isLatest()) return;
    // Render the result before refreshing other panels; the scan has already
    // committed and should remain visible if a subsequent list request fails.
    box.innerHTML = `<h2>${result.candidates} potential client requests</h2>
      <p>${result.checked} unique posts checked · ${result.rejected} rejected · ${result.matches_created} new leads and in-app notifications.</p>
      <p class="hint">Published ${escapeHtml(formatTime(result.since))} – ${escapeHtml(formatTime(result.until))}. Search phrases: ${result.queries.map(escapeHtml).join(" · ")}.</p>
      <p class="hint">${result.limited ? "More search pages exist; this is a limited sample." : "A bounded sample from the Bluesky search index; coverage is not guaranteed."}${result.keywords_not_searched ? ` ${result.keywords_not_searched} phrases were not searched; use up to 3.` : ""} Request filtering uses English/Russian rules; review each original post.</p>
      ${result.candidates ? '<p><a href="#feed">Review and save leads in Feed →</a> · <a href="#notifications">Open notifications</a></p>' : '<p>No explicit requests matched this sample. Try more specific service phrases or another language in your tracker.</p>'}
      <div id="discovery-preview"></div>`;
    box.scrollIntoView({block: "start", behavior: "smooth"});
    await refresh();
    if (result.candidates) {
      const leads = await api(`/api/matches?tracker_id=${id}`);
      if (!isLatest()) return;
      const recent = leads.filter(m => m.post.source === "bluesky" && m.demand_detected && m.still_matches &&
        m.post.published_at >= result.since && m.post.published_at <= result.until && m.status !== "dismissed")
        .sort((a, b) => b.priority_score - a.priority_score).slice(0, 5);
      $("#discovery-preview").innerHTML = `<ul class="list">${recent.map(m => renderMatch(m, false)).join("")}</ul>`;
    }
  } catch (error) {
    if (!error.silent && isLatest()) {
      if (!$("#discovery-preview")) box.textContent = error.message;
      else showNotice(error.message, true);
    }
  } finally {
    discoveryBusy = false;
    if (button.isConnected) { button.disabled = false; button.textContent = "Find client requests"; }
  }
}

async function loadDashboard() {
  const isLatest = beginLoad("loadDashboard");
  const statsBox = $("#dashboard-stats");
  const recentBox = $("#dashboard-recent");
  showLoading(statsBox);

  let stats;
  let matches;
  loadAssistantStatus();
  loadDiscoveryShortcuts();
  try {
    // The pipeline needs every lead, not only the five recent ones.
    [stats, matches] = await Promise.all([api("/api/stats"), api("/api/matches")]);
  } catch (error) {
    if (error.silent || !isLatest()) return;
    showLoadError(statsBox, error);
    $("#dashboard-pipeline").innerHTML = "";
    recentBox.innerHTML = "";
    return;
  }

  if (!isLatest()) return;
  $("#dashboard-pipeline").innerHTML = renderPipeline(matches);

  statsBox.innerHTML = `
    <dl class="stats">
      <div><dt>Trackers</dt><dd>${stats.trackers_total}</dd></div>
      <div><dt>Active trackers</dt><dd>${stats.trackers_active}</dd></div>
      <div><dt>Matches found</dt><dd>${stats.matches_total}</dd></div>
      <div><dt>Unread notifications</dt><dd>${stats.notifications_unread}</dd></div>
    </dl>`;

  if (stats.recent_matches.length === 0) {
    recentBox.innerHTML = emptyState(
      "No matches yet",
      'Describe your service above, or run a 72-hour search with a tracker in <a href="#trackers">Trackers</a>.'
    );
  } else {
    const items = stats.recent_matches.map((match) => renderMatch(match, false)).join("");
    recentBox.innerHTML = `<ul class="list">${items}</ul>`;
  }
}

/**
 * Lead pipeline: one stacked bar that shows how many leads are in each
 * status. The width of a segment is its share of all leads.
 */
function renderPipeline(matches) {
  if (matches.length === 0) return "";

  const statuses = ["new", "saved", "contacted", "dismissed"];
  const counts = {};
  statuses.forEach((status) => {
    counts[status] = matches.filter((match) => match.status === status).length;
  });

  const segments = statuses
    .filter((status) => counts[status] > 0)
    .map((status) => `<span class="seg-${status}" style="flex-grow: ${counts[status]}"></span>`)
    .join("");
  const legend = statuses
    .map(
      (status) => `
      <div>
        <dt><i class="seg-${status}"></i>${STATUS_NAMES[status]}</dt>
        <dd>${counts[status]}</dd>
      </div>`
    )
    .join("");

  return `
    <section class="panel pipeline">
      <div class="pipeline-head">
        <h2>Lead pipeline</h2>
        <span class="meta">${matches.length} leads</span>
      </div>
      <div class="pipeline-bar">${segments}</div>
      <dl class="pipeline-legend">${legend}</dl>
    </section>`;
}

// ---------------------------------------------------------------------------
// Trackers
// ---------------------------------------------------------------------------

let trackers = []; // last loaded list, used to fill the edit form
let editingTrackerId = null; // null = the form creates a new tracker

async function loadTrackers() {
  const isLatest = beginLoad("loadTrackers");
  const box = $("#tracker-list");
  showLoading(box);

  try {
    const result = await api("/api/trackers");
    if (!isLatest()) return;
    trackers = result;
  } catch (error) {
    if (error.silent || !isLatest()) return;
    showLoadError(box, error);
    return;
  }

  if (trackers.length === 0) {
    box.innerHTML = emptyState("No trackers yet", "Use the form to create the first one");
    return;
  }

  box.innerHTML = `<ul class="list">${trackers.map(renderTracker).join("")}</ul>`;
}

function renderTracker(tracker) {
  const tags = (words, className) =>
    words.map((word) => `<span class="tag ${className}">${escapeHtml(word)}</span>`).join("");
  const platforms = tracker.platforms.map((platform) => PLATFORM_NAMES[platform]).join(", ");
  const excluded = tracker.excluded_keywords.length
    ? tags(tracker.excluded_keywords, "tag-excluded")
    : '<span class="meta">none</span>';
  const state = tracker.is_active
    ? '<span class="status status-active">Active</span>'
    : '<span class="status status-paused">Paused</span>';

  return `
    <li class="${tracker.is_active ? "" : "tracker-paused"}">
      <div class="row-head">
        <h3>${escapeHtml(tracker.name)}</h3>
        ${state}
      </div>
      <dl class="details">
        <dt>Keywords</dt><dd class="tags">${tags(tracker.keywords, "")}</dd>
        <dt>Excluded</dt><dd class="tags">${excluded}</dd>
        <dt>Platforms</dt><dd>${platforms}</dd>
        <dt>Matches</dt><dd class="number">${tracker.match_count}</dd>
      </dl>
      <p class="hint">${tracker.request_only ? "Explicit client requests only" : "Stored matches may include general keyword mentions"}. Last search: ${tracker.last_scanned_at ? formatTime(tracker.last_scanned_at) : "not run yet"}.</p>
      <p class="hint">72-hour window · up to 100 results per phrase · 3 phrases · 60-second cooldown.</p>
      <div class="actions">
        ${tracker.is_active && tracker.platforms.includes("bluesky") ? `<button type="button" class="primary" data-action="scan-tracker" data-id="${tracker.id}">Find client requests</button>` : ""}
        <button type="button" data-action="edit-tracker" data-id="${tracker.id}">Edit</button>
        <button type="button" data-action="toggle-tracker" data-id="${tracker.id}">${tracker.is_active ? "Pause" : "Activate"}</button>
        <button type="button" data-action="delete-tracker" data-id="${tracker.id}">Delete</button>
      </div>
    </li>`;
}

function readTrackerForm() {
  const platforms = [...document.querySelectorAll('input[name="platform"]:checked')].map(
    (input) => input.value
  );
  return {
    name: $("#tracker-name").value,
    keywords: parseList($("#tracker-keywords").value),
    excluded_keywords: parseList($("#tracker-excluded").value),
    platforms: platforms,
    is_active: $("#tracker-active").checked,
    monitoring_enabled: false,
    request_only: $("#tracker-request-only").checked,
  };
}

function startEditingTracker(tracker) {
  editingTrackerId = tracker.id;
  $("#tracker-name").value = tracker.name;
  $("#tracker-keywords").value = tracker.keywords.join("\n");
  $("#tracker-excluded").value = tracker.excluded_keywords.join("\n");
  document.querySelectorAll('input[name="platform"]').forEach((input) => {
    input.checked = tracker.platforms.includes(input.value);
  });
  $("#tracker-active").checked = tracker.is_active;
  $("#tracker-request-only").checked = tracker.request_only;

  $("#tracker-form-title").textContent = `Edit "${tracker.name}"`;
  $("#tracker-submit").textContent = "Save changes";
  $("#tracker-cancel").hidden = false;
  showFormError($("#tracker-form-error"), "");
  $("#tracker-form").scrollIntoView({ block: "nearest" });
  $("#tracker-name").focus();
}

function resetTrackerForm() {
  editingTrackerId = null;
  $("#tracker-form").reset();
  $("#tracker-form-title").textContent = "New tracker";
  $("#tracker-submit").textContent = "Create tracker";
  $("#tracker-cancel").hidden = true;
  showFormError($("#tracker-form-error"), "");
}

$("#tracker-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorBox = $("#tracker-form-error");
  const submitButton = $("#tracker-submit");
  if (submitButton.disabled) return;
  const data = readTrackerForm();
  const isEditing = editingTrackerId !== null;

  submitButton.disabled = true;
  try {
    if (isEditing) {
      await api(`/api/trackers/${editingTrackerId}`, { method: "PATCH", body: data });
    } else {
      await api("/api/trackers", { method: "POST", body: data });
    }
  } catch (error) {
    if (error.silent) { submitButton.disabled = false; return; }
    // Validation and conflict errors are shown next to the form.
    showFormError(errorBox, error.message);
    submitButton.disabled = false;
    return;
  }
  submitButton.disabled = false;

  resetTrackerForm();
  showNotice(isEditing ? "Tracker updated, stored posts re-checked" : "Tracker created");
  await refresh();
});

$("#tracker-cancel").addEventListener("click", resetTrackerForm);

$("#tracker-list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const id = Number(button.dataset.id);
  const tracker = trackers.find((item) => item.id === id);
  if (!tracker) return;

  if (button.dataset.action === "scan-tracker") {
    await runDiscovery(id, button);
    return;
  }

  if (button.dataset.action === "edit-tracker") {
    startEditingTracker(tracker);
  }

  if (button.dataset.action === "toggle-tracker") {
    const body = { is_active: !tracker.is_active };
    await runAction(
      () => api(`/api/trackers/${id}`, { method: "PATCH", body: body }),
      tracker.is_active ? "Tracker paused" : "Tracker activated"
    );
  }

  if (button.dataset.action === "delete-tracker") {
    if (!confirmClick(button)) return;
    if (editingTrackerId === id) resetTrackerForm();
    await runAction(
      () => api(`/api/trackers/${id}`, { method: "DELETE" }),
      "Tracker deleted with its matches and notifications"
    );
  }
});

// ---------------------------------------------------------------------------
// Feed
// ---------------------------------------------------------------------------

/** Render public post data as escaped text, with a link to the original. */
function renderBlueskyPost(post) {
  const name = post.display_name || post.author;
  const handle = post.display_name ? `<span class="meta">@${escapeHtml(post.author)}</span>` : "";
  const time = post.created_at ? `<span class="time">${escapeHtml(formatTime(post.created_at))}</span>` : "";
  const original = typeof post.url === "string" && post.url.startsWith("https://bsky.app/profile/")
    ? `<a href="${escapeHtml(post.url)}" target="_blank" rel="noopener noreferrer">Original post on Bluesky</a>`
    : "";
  return `<li>
    <div class="row-head">
      <span class="author">${escapeHtml(name)}</span>${handle}${time}
    </div>
    <p class="post-text">${escapeHtml(post.text)}</p>
    <p class="meta">${escapeHtml(post.like_count)} likes · ${escapeHtml(post.repost_count)} reposts · ${escapeHtml(post.reply_count)} replies</p>
    <div class="actions actions-bare">${original}</div>
  </li>`;
}

$("#bluesky-search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#bluesky-search-submit");
  const errorBox = $("#bluesky-search-error");
  const statusBox = $("#bluesky-search-status");
  const resultsBox = $("#bluesky-search-results");
  if (button.disabled || !currentUser || !form.reportValidity()) return;
  const query = $("#bluesky-query").value.trim();
  if (!query) {
    showFormError(errorBox, "Enter a keyword to search Bluesky.");
    $("#bluesky-query").focus();
    return;
  }
  const isLatest = beginLoad("blueskySearch");
  showFormError(errorBox, "");
  resultsBox.replaceChildren();
  statusBox.textContent = "Searching public Bluesky posts…";
  button.disabled = true;
  button.textContent = "Searching…";
  form.setAttribute("aria-busy", "true");
  try {
    const params = new URLSearchParams({ q: query, limit: "20" });
    const result = await api(`/api/bluesky/search?${params}`);
    if (!isLatest()) return;
    statusBox.textContent = result.posts.length
      ? `${result.posts.length} public ${result.posts.length === 1 ? "post" : "posts"} from Bluesky for “${result.query}”.`
      : `No public posts found for “${result.query}”. Try another keyword.`;
    if (result.posts.length) {
      resultsBox.innerHTML = `<ul class="list">${result.posts.map(renderBlueskyPost).join("")}</ul>`;
    }
  } catch (error) {
    if (error.silent || !isLatest()) return;
    statusBox.textContent = "";
    showFormError(errorBox, error.message);
  } finally {
    if (isLatest()) {
      button.disabled = false;
      button.textContent = "Search Bluesky";
      form.removeAttribute("aria-busy");
    }
  }
});

async function loadFeed() {
  const version = sessionVersion;
  await Promise.all([loadTrackerFilter(), loadPosts()]);
  if (version !== sessionVersion || !currentUser) return;
  await loadMatches();
}

/** Fill the "Tracker" filter with the current trackers. */
async function loadTrackerFilter() {
  const isLatest = beginLoad("loadTrackerFilter");
  const select = $("#filter-tracker");
  try {
    const list = await api("/api/trackers");
    if (!isLatest()) return;
    const selected = select.value;
    const options = list
      .map((tracker) => `<option value="${tracker.id}">${escapeHtml(tracker.name)}</option>`)
      .join("");
    select.innerHTML = `<option value="">All</option>${options}`;
    // Keep the previous choice if that tracker still exists.
    select.value = list.some((tracker) => String(tracker.id) === selected) ? selected : "";
  } catch (error) {
    // The match list below will show the error.
  }
}

async function loadMatches() {
  const isLatest = beginLoad("loadMatches");
  const box = $("#feed-list");
  showLoading(box);

  // Filters are sent to the API as query parameters.
  const params = new URLSearchParams();
  if ($("#filter-platform").value) params.set("platform", $("#filter-platform").value);
  if ($("#filter-tracker").value) params.set("tracker_id", $("#filter-tracker").value);
  if ($("#filter-status").value) params.set("status", $("#filter-status").value);

  let matches;
  try {
    matches = await api(`/api/matches?${params}`);
  } catch (error) {
    if (error.silent || !isLatest()) return;
    showLoadError(box, error);
    return;
  }

  if (!isLatest()) return;
  if ($("#filter-demand").value === "requests") matches = matches.filter((match) => match.demand_detected && match.still_matches);
  if (matches.length === 0) {
    const hasFilters = params.toString() !== "" || $("#filter-demand").value === "requests";
    box.innerHTML = hasFilters
      ? emptyState("No matches for these filters")
      : emptyState(
          "No matches yet",
          "A match appears when a post contains a keyword of an active tracker"
        );
    return;
  }

  if ($("#filter-sort").value === "priority") matches.sort((a, b) => b.priority_score - a.priority_score || b.id - a.id);
  box.innerHTML = `<ul class="list">${matches.map((match) => renderMatch(match, true)).join("")}</ul>`;
}

async function loadPosts() {
  const isLatest = beginLoad("loadPosts");
  const box = $("#post-list");
  showLoading(box);

  let posts;
  try {
    posts = await api("/api/posts");
  } catch (error) {
    if (error.silent || !isLatest()) return;
    showLoadError(box, error);
    return;
  }

  if (!isLatest()) return;
  if (posts.length === 0) {
    box.innerHTML = emptyState("No posts yet", isAdmin()
      ? "Use the Add a post manually form, or import demo posts"
      : "Use the Add a post manually form to add your first post");
    return;
  }

  const rows = posts
    .map(
      (post) => `
      <tr>
        <td>${PLATFORM_NAMES[post.platform]}</td>
        <td>${escapeHtml(post.author)}</td>
        <td class="text-cell">${escapeHtml(post.text)}</td>
        <td class="meta">${post.source}</td>
        <td class="number">${post.match_count}</td>
        ${isAdmin() ? `<td><button type="button" data-action="delete-post" data-id="${post.id}">Delete</button></td>` : ""}
      </tr>`
    )
    .join("");

  box.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Platform</th><th>Author</th><th>Text</th><th>Source</th><th class="number">Matches</th>${isAdmin() ? "<th>Actions</th>" : ""}</tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

["#filter-platform", "#filter-tracker", "#filter-status", "#filter-sort", "#filter-demand"].forEach((selector) => {
  $(selector).addEventListener("change", loadMatches);
});

$("#feed-list").addEventListener("click", async (event) => {
  const button = event.target.closest('button[data-action="set-status"]');
  if (!button) return;
  const status = button.dataset.status;
  await runAction(
    () => api(`/api/matches/${button.dataset.id}/status`, { method: "PATCH", body: { status: status } }),
    `Lead marked as ${STATUS_NAMES[status].toLowerCase()}`
  );
});

$("#post-list").addEventListener("click", async (event) => {
  const button = event.target.closest('button[data-action="delete-post"]');
  if (!button) return;
  if (!confirmClick(button)) return;
  await runAction(
    () => api(`/api/posts/${button.dataset.id}`, { method: "DELETE" }),
    "Post deleted with its matches and notifications"
  );
});

$("#seed-button").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = "Importing…";
  await runAction(
    () => api("/api/demo/seed", { method: "POST" }),
    (result) =>
      `${result.imported} demo posts imported, ${result.skipped} already there, ${result.matches_created} new matches`
  );
  button.disabled = false;
  button.textContent = "Import demo posts";
});

$("#post-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorBox = $("#post-form-error");
  const submitButton = $("#post-submit");
  if (submitButton.disabled) return;
  submitButton.disabled = true;
  const data = {
    platform: $("#post-platform").value,
    author: $("#post-author").value,
    external_id: $("#post-external-id").value,
    text: $("#post-text").value,
    url: $("#post-url").value,
  };

  let result;
  try {
    result = await api("/api/posts", { method: "POST", body: data });
  } catch (error) {
    if (error.silent) return;
    showFormError(errorBox, error.message);
    return;
  } finally {
    submitButton.disabled = false;
  }

  showFormError(errorBox, "");
  $("#post-form").reset();
  showNotice(
    result.matches_created === 0
      ? "Post added, no active tracker matched it"
      : `Post added, ${result.matches_created} ${result.matches_created === 1 ? "match" : "matches"} created`
  );
  await refresh();
});

// ---------------------------------------------------------------------------
// Notifications
// ---------------------------------------------------------------------------

async function loadNotifications() {
  const isLatest = beginLoad("loadNotifications");
  const box = $("#notification-list");
  showLoading(box);

  const filter = $("#filter-read").value;
  const query = filter === "" ? "" : `?is_read=${filter}`;

  let notifications;
  try {
    notifications = await api(`/api/notifications${query}`);
  } catch (error) {
    if (error.silent || !isLatest()) return;
    showLoadError(box, error);
    return;
  }

  if (!isLatest()) return;

  if (notifications.length === 0) {
    box.innerHTML =
      filter === ""
        ? emptyState("No notifications yet", "One is created for every new match")
        : emptyState("No notifications for this filter");
    return;
  }

  box.innerHTML = `<ul class="list">${notifications.map(renderNotification).join("")}</ul>`;
}

function renderNotification(notification) {
  const isRead = notification.is_read;
  return `
    <li class="notification ${isRead ? "" : "unread"}">
      <div class="row-head">
        <span class="time">${formatTime(notification.created_at)}</span>
        ${demoTag(notification.post)}
        <span class="status ${isRead ? "status-read" : "status-unread"}">${isRead ? "Read" : "Unread"}</span>
      </div>
      <p class="notification-message">${escapeHtml(notification.message)}</p>
      <blockquote>${escapeHtml(notification.post.text)}</blockquote>
      <div class="actions">
        <button type="button" data-action="toggle-read" data-id="${notification.id}" data-read="${!isRead}">
          ${isRead ? "Mark as unread" : "Mark as read"}
        </button>
        <button type="button" data-action="delete-notification" data-id="${notification.id}">Delete</button>
        ${postLink(notification.post)}
      </div>
    </li>`;
}

$("#filter-read").addEventListener("change", loadNotifications);

$("#notification-list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const id = button.dataset.id;

  if (button.dataset.action === "toggle-read") {
    const isRead = button.dataset.read === "true";
    await runAction(
      () => api(`/api/notifications/${id}`, { method: "PATCH", body: { is_read: isRead } }),
      ""
    );
  }

  if (button.dataset.action === "delete-notification") {
    if (!confirmClick(button)) return;
    await runAction(() => api(`/api/notifications/${id}`, { method: "DELETE" }), "Notification deleted");
  }
});

// ---------------------------------------------------------------------------
// Theme (light / dark)
// ---------------------------------------------------------------------------
// The theme is the data-theme attribute on <html>; style.css has a set of
// colours for each value. The choice is saved in the browser, so it stays
// after a reload. The first value is set by a small script in index.html.

const THEME_KEY = "socialradar-theme";

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const label = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
  $("#theme-toggle").setAttribute("aria-label", label);
  $("#theme-toggle").title = label;
}

$("#theme-toggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch (error) {
    // Storage can be blocked (private mode). The theme still changes for this visit.
  }
});

applyTheme(document.documentElement.dataset.theme || "dark");

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------

const VIEWS = {
  dashboard: loadDashboard,
  trackers: loadTrackers,
  feed: loadFeed,
  notifications: loadNotifications,
};

function currentView() {
  const name = window.location.hash.replace("#", "");
  return VIEWS[name] ? name : "dashboard";
}

/** Show the unread count next to "Notifications" in the navigation. */
async function loadUnreadCount() {
  const isLatest = beginLoad("loadUnreadCount");
  try {
    const stats = await api("/api/stats");
    if (!isLatest()) return;
    $("#nav-unread").textContent = stats.notifications_unread > 0 ? stats.notifications_unread : "";
    if (notificationBaseline !== null && stats.notifications_unread > notificationBaseline) {
      showNotice(`${stats.notifications_unread - notificationBaseline} new lead notification(s). Open Notifications to review.`);
      if (currentView() === "notifications") loadNotifications();
      if (currentView() === "feed") loadMatches();
    }
    notificationBaseline = stats.notifications_unread;
  } catch (error) {
    if (error.silent || !isLatest()) return;
    $("#nav-unread").textContent = "";
  }
}

/** Reload the data of the visible view. Called after every action. */
async function refresh() {
  if (!currentUser) return;
  await Promise.all([VIEWS[currentView()](), loadUnreadCount()]);
}

function showView() {
  if (!currentUser) return;
  const name = currentView();
  document.querySelectorAll(".view").forEach((section) => {
    section.hidden = section.id !== `view-${name}`;
  });
  document.querySelectorAll(".site-nav a").forEach((link) => {
    if (link.dataset.view === name) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
  clearNotice();
  refresh();
}

// ---------------------------------------------------------------------------
// Login / register form
// ---------------------------------------------------------------------------

let registerMode = false;
let authBusy = false;

function setAuthMode(register) {
  registerMode = register;
  $("#auth-title").textContent = register ? "Create account" : "Log in";
  $("#auth-submit").textContent = register ? "Create account" : "Log in";
  $("#auth-switch").textContent = register ? "Have an account? Log in" : "No account? Register";
  $("#auth-login-label").textContent = register ? "Username" : "Email or username";
  $("#auth-description").textContent = register
    ? "Create your account to start finding leads."
    : "Sign in to manage your trackers and leads.";
  $("#auth-email-row").hidden = !register;
  $("#auth-email").disabled = !register;
  $("#auth-email").required = register;
  $("#auth-login").maxLength = register ? 50 : 255;
  $("#auth-login").minLength = register ? 3 : 1;
  $("#auth-login").pattern = register ? "[A-Za-z0-9_.\\-]+" : ".*";
  $("#auth-login").title = register ? "Letters, digits, underscores, periods and hyphens" : "Email or username";
  $("#auth-password").autocomplete = register ? "new-password" : "current-password";
  $("#auth-password").minLength = register ? 8 : 1;
  $("#auth-password-hint").hidden = !register;
  $("#auth-password").value = "";
  showFormError($("#auth-error"), "");
}

function showAuthScreen(message = "") {
  $(".app").hidden = true;
  $("#auth-screen").hidden = false;
  $("#auth-password").value = "";
  $("#auth-status").hidden = true;
  if (message) showAuthError(message);
}

function showAuthError(message) {
  showFormError($("#auth-error"), message);
}

/** Clear private content before any other account can enter this tab. */
function endSession(message = "") {
  sessionVersion += 1;
  activeRequests.forEach((controller) => controller.abort());
  saveToken(null);
  currentUser = null;
  notificationBaseline = null;
  $(".app").hidden = true;
  $("#user-name").textContent = "";
  $("#nav-unread").textContent = "";
  ["#dashboard-stats", "#dashboard-pipeline", "#dashboard-recent", "#tracker-list",
    "#feed-list", "#post-list", "#notification-list", "#bluesky-search-results", "#dashboard-searches", "#assistant-proposal", "#assistant-status", "#discovery-result"].forEach((selector) => { $(selector).replaceChildren(); });
  trackers = [];
  resetTrackerForm();
  assistantProposal = null;
  assistantBusy = false;
  discoveryBusy = false;
  $("#assistant-form").reset();
  $("#assistant-submit").disabled = false;
  $("#assistant-submit").textContent = "Suggest name & keywords";
  $("#assistant-proposal").hidden = true;
  $("#discovery-result").hidden = true;
  showFormError($("#assistant-error"), "");
  $("#bluesky-search-form").reset();
  $("#bluesky-search-form").removeAttribute("aria-busy");
  $("#bluesky-search-submit").disabled = false;
  $("#bluesky-search-submit").textContent = "Search Bluesky";
  $("#bluesky-search-status").textContent = "";
  showFormError($("#bluesky-search-error"), "");
  $("#post-form").reset();
  showFormError($("#post-form-error"), "");
  $("#filter-tracker").innerHTML = '<option value="">All</option>';
  ["#filter-platform", "#filter-status", "#filter-read"].forEach((selector) => { $(selector).value = ""; });
  $("#demo-panel").hidden = true;
  $("#tracker-submit").disabled = false;
  $("#post-submit").disabled = false;
  $("#seed-button").disabled = false;
  $("#seed-button").textContent = "Import demo posts";
  clearNotice();
  setAuthMode(false);
  showAuthScreen(message);
  $("#auth-login").focus();
}

/** POST to /auth/login (form data, as OAuth2 requires). */
async function logIn(login, password) {
  const { response, data } = await request("/auth/login", {
    method: "POST",
    body: new URLSearchParams({ username: login, password }),
  });
  if (!response.ok) throw new Error(readError(data, response.status));
  if (!data || typeof data.access_token !== "string") throw new Error("The server returned an invalid login response.");
  saveToken(data.access_token);
}

$("#auth-switch").addEventListener("click", () => {
  if (authBusy) return;
  setAuthMode(!registerMode);
  $(registerMode ? "#auth-email" : "#auth-login").focus();
});

$("#auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (authBusy || !$("#auth-form").reportValidity()) return;
  const login = $("#auth-login").value.trim();
  const password = $("#auth-password").value;
  if (registerMode && new TextEncoder().encode(password).length > 72) {
    return showAuthError("Password is too long (at most 72 UTF-8 bytes).");
  }
  authBusy = true;
  $("#auth-submit").disabled = true;
  $("#auth-switch").disabled = true;
  $("#auth-form").setAttribute("aria-busy", "true");
  $("#auth-submit").textContent = registerMode ? "Creating account…" : "Logging in…";
  // Discard any pending bootstrap response before starting a new login.
  sessionVersion += 1;
  activeRequests.forEach((controller) => controller.abort());
  saveToken(null);
  currentUser = null;
  notificationBaseline = null;
  showAuthError("");
  try {
    if (registerMode) {
      const { response, data } = await request("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: $("#auth-email").value.trim(), username: login, password }),
      });
      if (!response.ok) throw new Error(readError(data, response.status));
      // If login fails after successful registration, the user can retry login.
      setAuthMode(false);
      $("#auth-status").textContent = "Account created. Signing you in…";
      $("#auth-status").hidden = false;
    }
    await logIn(login, password);
    await start();
  } catch (error) {
    if (!error.silent) showAuthError(error.message);
  } finally {
    authBusy = false;
    $("#auth-submit").disabled = false;
    $("#auth-switch").disabled = false;
    $("#auth-form").removeAttribute("aria-busy");
    $("#auth-submit").textContent = registerMode ? "Create account" : "Log in";
    $("#auth-status").hidden = true;
    $("#auth-password").value = "";
  }
});

$("#logout").addEventListener("click", () => endSession());

/** Verify the saved token before displaying protected pages or controls. */
async function start() {
  if (!getToken()) return showAuthScreen();
  $("#auth-status").textContent = "Checking your session…";
  $("#auth-status").hidden = false;
  const version = sessionVersion;
  try {
    currentUser = await api("/auth/me");
    if (version !== sessionVersion) return;
  } catch (error) {
    if (!error.silent) showAuthScreen(error.message);
    return;
  }
  $("#user-name").textContent = isAdmin() ? `${currentUser.username} (admin)` : currentUser.username;
  $("#demo-panel").hidden = !isAdmin();
  $("#auth-password").value = "";
  $("#auth-screen").hidden = true;
  $(".app").hidden = false;
  showView();
}

window.addEventListener("hashchange", () => { if (currentUser) showView(); });
setAuthMode(false);
start();

// Poll only the user's notification counter; scanning runs on the server.
// One request at a time, suspended in hidden tabs, cleared by sessionVersion.
setInterval(async () => {
  if (!currentUser || document.hidden || pollingNotifications) return;
  pollingNotifications = true;
  try { await loadUnreadCount(); } finally { pollingNotifications = false; }
}, 30000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && currentUser && !pollingNotifications) loadUnreadCount();
});
