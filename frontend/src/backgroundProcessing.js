import { setReportPollingEnabled } from "./reportRequests";
import { createContext, useContext, useEffect, useState } from "react";
import axios from "axios";
import { Alert, Button, CircularProgress } from "@mui/material";
import { API_BASE_URL, getAuthHeaders } from "./auth";

export function processingBuildConfig(env = process.env) {
  const profile = (env.REACT_APP_BACKGROUND_PROCESSING_PROFILE ?? "production").trim().toLowerCase();
  if (!["production", "testing", "optimized"].includes(profile)) throw new Error("Invalid background processing profile");
  const boolean = (name) => {
    const value = env[name];
    if (value === undefined) return profile !== "testing";
    if (!["true", "false"].includes(value.trim().toLowerCase())) throw new Error(`${name} must be true or false`);
    return value.trim().toLowerCase() === "true";
  };
  const globalEnabled = boolean("REACT_APP_BACKGROUND_PROCESSING_ENABLED");
  const polling = boolean("REACT_APP_FRONTEND_POLLING_ENABLED");
  return { frontend_polling_enabled: globalEnabled && polling };
}

const ProcessingContext = createContext(processingBuildConfig());
export const useBackgroundProcessing = () => useContext(ProcessingContext);

export function BackgroundProcessingProvider({ children }) {
  const [settings, setSettings] = useState(null);
  const [failed, setFailed] = useState(false);
  const [refreshStatus, setRefreshStatus] = useState(null);
  useEffect(() => {
    const update = (event) => setRefreshStatus(event.detail);
    window.addEventListener("camoin360:refresh-status", update);
    return () => window.removeEventListener("camoin360:refresh-status", update);
  }, []);
  useEffect(() => { setReportPollingEnabled(settings?.frontend_polling_enabled === true); }, [settings]);
  useEffect(() => {
    let active = true;
    axios.get(`${API_BASE_URL}/processing-config`, { headers: getAuthHeaders(), timeout: 10000 })
      .then(({ data }) => {
        if (active) setSettings({ ...data, frontend_polling_enabled:
          data.background_processing_enabled === true && data.frontend_polling_enabled === true &&
          processingBuildConfig().frontend_polling_enabled });
      })
      .catch(() => {
        if (active) { setFailed(true); setSettings({ frontend_polling_enabled: false }); }
      });
    return () => { active = false; };
  }, []);
  if (settings === null) return <CircularProgress aria-label="Loading application settings" />;
  return <ProcessingContext.Provider value={settings}>
    {failed ? <Alert severity="warning">Processing settings are unavailable. Automatic page updates are paused; manual refresh is available.</Alert> :
      settings.auto_cache_refresh_enabled === false ? <Alert severity="info">Automatic updates are disabled. Saved data may be stale or unavailable. Use Refresh to request current data.</Alert> : null}
    {refreshStatus?.status === "running" && <Alert severity="info">Refreshing report: {refreshStatus.requests_used || 0} requests used of {refreshStatus.request_limit}. {refreshStatus.hasSavedData ? "Showing the last saved data." : "No saved report is available yet."}</Alert>}
    {refreshStatus && ["failed", "timed_out", "interrupted", "superseded", "busy"].includes(refreshStatus.status) && <Alert severity="warning">Report refresh {refreshStatus.status.replaceAll("_", " ")}. Saved data is retained; retry to recover status.</Alert>}
    {refreshStatus?.status === "succeeded" && <Alert severity="success" action={<Button onClick={() => window.location.reload()}>Reload saved view</Button>}>Report refresh completed. Saved results are available.</Alert>}
    {children}
  </ProcessingContext.Provider>;
}
