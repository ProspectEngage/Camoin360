import React, { act } from "react";
import { createRoot } from "react-dom/client";
import axios from "axios";
import { BackgroundProcessingProvider, processingBuildConfig } from "./backgroundProcessing";
import SurveyComponent from "./components/SurveyComponent";
import MarketingSource from "./components/MarketingSource";
import EmployeeProductivity from "./components/EmployeeProductivity";
import ContractBacklogSelected from "./components/ContractBacklogSelected";
import ProductivityProjects from "./components/ProductivityProjects";

window.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("axios");
jest.mock("./auth", () => ({ API_BASE_URL: "http://localhost", getAuthHeaders: () => ({ Authorization: "Bearer synthetic" }), handleUnauthorized: () => false, getApiErrorMessage: (error, fallback) => error.response?.data?.detail || fallback }));
jest.mock("recharts", () => ({ ResponsiveContainer: ({ children }) => children, BarChart: () => <div />, LineChart: ({ data }) => <div data-report-rows={JSON.stringify(data)} />, Line: () => null, Legend: () => null, CartesianGrid: () => null, Bar: () => null, Tooltip: () => null, XAxis: () => null, YAxis: () => null }));
let root, container;
beforeEach(() => {
  jest.useFakeTimers(); axios.get.mockReset();
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); jest.useRealTimers(); });

test("production defaults, testing profile, global veto and validation", () => {
  expect(processingBuildConfig({}).frontend_polling_enabled).toBe(true);
  expect(processingBuildConfig({ REACT_APP_BACKGROUND_PROCESSING_PROFILE: "testing" }).frontend_polling_enabled).toBe(false);
  expect(processingBuildConfig({ REACT_APP_BACKGROUND_PROCESSING_ENABLED: "false", REACT_APP_FRONTEND_POLLING_ENABLED: "true" }).frontend_polling_enabled).toBe(false);
  expect(() => processingBuildConfig({ REACT_APP_FRONTEND_POLLING_ENABLED: "yes" })).toThrow();
  expect(() => processingBuildConfig({ REACT_APP_BACKGROUND_PROCESSING_PROFILE: "unknown" })).toThrow();
  expect(() => processingBuildConfig({ REACT_APP_BACKGROUND_PROCESSING_PROFILE: "" })).toThrow();
});
function mockReports(enabled) {
  axios.get.mockImplementation((url) => Promise.resolve({ data: url.endsWith("/processing-config") ? {
    profile: enabled ? "production" : "testing", background_processing_enabled: enabled,
    frontend_polling_enabled: enabled, auto_cache_refresh_enabled: enabled,
  } : { months: [], contracted_projects: [], proposed_opportunities: [], service_lines: [], updated_at: "" } }));
}
test("backend testing policy stops actual report intervals and preserves manual Refresh", async () => {
  mockReports(false);
  await act(async () => root.render(<BackgroundProcessingProvider><ProductivityProjects /></BackgroundProcessingProvider>));
  const calls = axios.get.mock.calls.length;
  expect(container.textContent).toContain("Saved data may be stale");
  await act(async () => jest.advanceTimersByTime(30 * 60 * 1000));
  expect(axios.get).toHaveBeenCalledTimes(calls);
  const refresh = [...container.querySelectorAll("button")].find((button) => button.textContent === "Refresh");
  await act(async () => refresh.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(axios.get.mock.calls.at(-1)[1].params).toEqual({ refresh: true });
});
test("production policy retains report polling", async () => {
  mockReports(true);
  await act(async () => root.render(<BackgroundProcessingProvider><ProductivityProjects /></BackgroundProcessingProvider>));
  const calls = axios.get.mock.calls.length;
  await act(async () => jest.advanceTimersByTime(10 * 60 * 1000));
  expect(axios.get).toHaveBeenCalledTimes(calls + 1);
  expect(axios.get.mock.calls.at(-1)[1].params).toBeUndefined();
});
test("failed settings pauses polling while manual functionality remains accessible", async () => {
  axios.get.mockImplementation((url) => url.endsWith("/processing-config") ? Promise.reject(new Error("offline")) : Promise.resolve({ data: { months: [], contracted_projects: [] } }));
  await act(async () => root.render(<BackgroundProcessingProvider><ProductivityProjects /></BackgroundProcessingProvider>));
  expect(container.textContent).toContain("Automatic page updates are paused");
  const calls = axios.get.mock.calls.length;
  await act(async () => jest.advanceTimersByTime(30 * 60 * 1000));
  expect(axios.get).toHaveBeenCalledTimes(calls);
});


test.each([MarketingSource, EmployeeProductivity])("testing disables syncing progress polls as well as periodic polls (%p)", async (Component) => {
  axios.get.mockImplementation((url) => Promise.resolve({ data: url.endsWith("/processing-config") ? {
    profile: "testing", background_processing_enabled: false, frontend_polling_enabled: false, auto_cache_refresh_enabled: false,
  } : { source_months: [], employees: [], sync: { status: "syncing", is_stale: true } } }));
  await act(async () => root.render(<BackgroundProcessingProvider><Component /></BackgroundProcessingProvider>));
  const calls = axios.get.mock.calls.length;
  await act(async () => jest.advanceTimersByTime(30 * 60 * 1000));
  expect(axios.get).toHaveBeenCalledTimes(calls);
});


test("manual refresh failure keeps the previously saved report visible", async () => {
  const rows = [{ month_key: "2026-11", year: 2026, total_project_fee: 42 }];
  axios.get.mockResolvedValueOnce({ data: { monthly_totals: rows } }).mockRejectedValueOnce({ response: { data: { detail: "Refresh failed" } } });
  await act(async () => root.render(<ContractBacklogSelected />));
  expect(JSON.parse(container.querySelector("[data-report-rows]").dataset.reportRows)).toEqual(rows);
  await act(async () => container.querySelector("button").dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(axios.get.mock.calls.at(-1)[1].params).toEqual({ refresh: true });
  expect(container.textContent).toContain("Refresh failed");
  expect(JSON.parse(container.querySelector("[data-report-rows]").dataset.reportRows)).toEqual(rows);
});


test("missing saved surveys explain availability and explicit Refresh requests provider work", async () => {
  axios.get.mockRejectedValueOnce({ response: { data: { detail: "No saved report is available. Select Refresh to load data." } } });
  await act(async () => root.render(<SurveyComponent />));
  expect(container.textContent).toContain("No saved report is available");
  axios.get.mockResolvedValueOnce({ data: { rows: [], total: 0 } });
  const button = [...container.querySelectorAll("button")].find((node) => node.textContent === "Refresh surveys");
  await act(async () => button.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(axios.get.mock.calls.at(-1)[1].params).toEqual({ refresh: true });
  expect(container.textContent).not.toContain("No saved report is available");
});
