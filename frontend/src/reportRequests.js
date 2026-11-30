import axios from "axios";

let automaticPolling = true;
export function setReportPollingEnabled(enabled) { automaticPolling = enabled === true; }
const REQUEST_TIMEOUT_MS = 15000;
const MAX_POLL_MS = 605000;

function reportError(message, status = 503) {
  const error = new Error(message);
  error.response = { status, data: { detail: message } };
  return error;
}
function announce(refresh, hasSavedData) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("camoin360:refresh-status", { detail: { ...refresh, hasSavedData } }));
}
function snapshot(response, onSnapshot) {
  if (onSnapshot && response.data?.has_saved_data) onSnapshot(response);
  if (response.data?.refresh) announce(response.data.refresh, response.data?.has_saved_data);
}

// Individual HTTP connections are short. Waiting here is bounded status polling,
// not a single open provider request. Lost browser connections never own execution.
export async function getReport(url, options = {}, onSnapshot) {
  const settings = { ...options, timeout: Math.min(options.timeout || REQUEST_TIMEOUT_MS, REQUEST_TIMEOUT_MS) };
  const initial = await axios.get(url, settings);
  if (initial.data?.refresh?.status === "running" && initial.data?.has_saved_data &&
      !options.params?.refresh && !onSnapshot && automaticPolling) {
    // Display saved data immediately in simple panels; the shared banner reports
    // completion and offers a read-only page reload. Manual refresh always awaits status.
    followReport(initial, url, options, onSnapshot, settings).catch((error) => {
      announce({ ...initial.data.refresh, status: "failed", error_code: error.message }, true);
    });
    return initial;
  }
  return followReport(initial, url, options, onSnapshot, settings);
}

async function followReport(initial, url, options, onSnapshot, settings) {
  let state = initial.data?.refresh;
  if (!state || typeof state !== "object") return initial;
  snapshot(initial, onSnapshot);
  const manual = options.params?.refresh === true;
  if (state.status !== "running" || (!manual && !automaticPolling)) {
    if (!manual && initial.data?.has_saved_data) return initial;
    if (["failed", "timed_out", "interrupted", "superseded", "busy"].includes(state.status)) {
      throw reportError(`Report refresh ${state.status.replaceAll("_", " ")}. Saved data is retained. ${state.error_code || ""}`);
    }
    if (state.status === "running" && !initial.data?.has_saved_data) throw reportError("No saved report is available. A refresh is running; select Refresh to follow its status.");
    return initial;
  }
  const remaining = Number(state.remaining_seconds);
  if (!Number.isFinite(remaining) || remaining < 0 || remaining > 600) throw reportError("Invalid refresh deadline.");
  const deadline = Date.now() + Math.min(MAX_POLL_MS, remaining * 1000 + 1000);
  const statusUrl = new URL(state.status_url, new URL(url, window.location.href).origin).toString();
  while (state.status === "running") {
    if (options.signal?.aborted) throw reportError("Refresh status polling stopped; server execution remains bounded.");
    let available = deadline - Date.now();
    if (available <= 0) throw reportError("Refresh deadline reached. Saved data is retained; retry to recover status.", 504);
    await new Promise((resolve) => setTimeout(resolve, Math.min(2000, available)));
    available = deadline - Date.now();
    if (available <= 0) throw reportError("Refresh deadline reached. Saved data is retained.", 504);
    let response;
    try {
      response = await axios.get(statusUrl, { headers: options.headers, timeout: Math.min(REQUEST_TIMEOUT_MS, available), signal: options.signal });
    } catch (error) {
      if (error.response?.status === 401 || error.response?.status === 403) throw error;
      throw reportError("Refresh status is unavailable. Work may still be running; retry to recover its existing status.");
    }
    state = response.data?.refresh;
    if (!state || typeof state !== "object") throw reportError("Refresh status is unavailable.");
    announce(state, initial.data?.has_saved_data);
  }
  // Read-only re-fetch retains all original filters and cannot force or schedule work.
  const saved = await axios.get(url, { ...settings, params: { ...options.params, refresh: false }, headers: { ...options.headers, "X-Report-Saved-Only": "true" } });
  snapshot(saved, onSnapshot);
  if (state.status !== "succeeded") throw reportError(`Report refresh ${state.status.replaceAll("_", " ")}. Saved data is retained. ${state.error_code || ""}`);
  return saved;
}
