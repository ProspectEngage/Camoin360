import axios from "axios";
import { getReport, setReportPollingEnabled } from "./reportRequests";
jest.mock("axios");
const url = "https://synthetic.invalid/company-financials";
const headers = { Authorization: "Bearer synthetic" };
function saved(status = "running", hasSaved = true) {
  return { data: { rows: hasSaved ? [42] : [], has_saved_data: hasSaved,
    refresh: { status, execution_id: "run1", status_url: "/refresh-status/key?execution_id=run1", remaining_seconds: 30 } } };
}
async function tick(ms = 2000) {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  jest.advanceTimersByTime(ms);
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
}
beforeEach(() => { jest.useFakeTimers(); axios.get.mockReset(); setReportPollingEnabled(false); });
afterEach(() => { jest.clearAllTimers(); jest.useRealTimers(); });
test("explicit refresh polls in testing mode, shows saved data and uses a saved-only final read", async () => {
  axios.get.mockResolvedValueOnce(saved()).mockResolvedValueOnce(saved("running"))
    .mockResolvedValueOnce(saved("succeeded")).mockResolvedValueOnce(saved("succeeded"));
  const snapshot = jest.fn();
  const result = getReport(url, { headers, params: { refresh: true, year: 2026 } }, snapshot);
  await tick();
  expect(snapshot.mock.calls[0][0].data.rows).toEqual([42]);
  await tick();
  expect((await result).data.refresh.status).toBe("succeeded");
  expect(axios.get).toHaveBeenCalledTimes(4);
  expect(axios.get.mock.calls[1][0]).toBe("https://synthetic.invalid/refresh-status/key?execution_id=run1");
  expect(axios.get.mock.calls[3][1]).toMatchObject({ params: { refresh: false, year: 2026 }, headers: { ...headers, "X-Report-Saved-Only": "true" } });
  await tick(600000); expect(axios.get).toHaveBeenCalledTimes(4);
});
test("testing navigation never starts status polling even when another process owns a refresh", async () => {
  axios.get.mockResolvedValue(saved());
  expect((await getReport(url, { headers })).data.rows).toEqual([42]);
  await tick(600000); expect(axios.get).toHaveBeenCalledTimes(1);
});
test("navigation continues displaying saved data after a previous refresh failure", async () => {
  axios.get.mockResolvedValue(saved("failed"));
  expect((await getReport(url, { headers })).data.rows).toEqual([42]);
  await tick(600000); expect(axios.get).toHaveBeenCalledTimes(1);
});
test.each(["failed", "timed_out", "interrupted", "superseded"])("%s stops manual polling and preserves saved data", async (status) => {
  axios.get.mockResolvedValueOnce(saved()).mockResolvedValueOnce(saved(status)).mockResolvedValueOnce(saved(status));
  const snapshot = jest.fn();
  const outcome = getReport(url, { headers, params: { refresh: true } }, snapshot).catch((error) => error);
  await tick();
  expect((await outcome).message).toContain("Saved data is retained");
  expect(snapshot).toHaveBeenCalledTimes(2);
  expect(snapshot.mock.calls[1][0].data.rows).toEqual([42]);
  await tick(600000); expect(axios.get).toHaveBeenCalledTimes(3);
});
test("missing data remains missing while manual refresh status is displayed", async () => {
  axios.get.mockResolvedValueOnce(saved("running", false)).mockResolvedValueOnce(saved("succeeded")).mockResolvedValueOnce(saved("succeeded"));
  const snapshot = jest.fn();
  const result = getReport(url, { headers, params: { refresh: true } }, snapshot);
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  expect(snapshot).not.toHaveBeenCalled();
  await tick();
  expect((await result).data.rows).toEqual([42]);
  expect(snapshot).toHaveBeenCalledTimes(1);
});
test("deadline, browser abort and status errors never submit another forced refresh", async () => {
  axios.get.mockResolvedValueOnce({ data: { ...saved().data, refresh: { ...saved().data.refresh, remaining_seconds: 0 } } });
  let result = getReport(url, { headers, params: { refresh: true }, timeout: 600000 }).catch((error) => error);
  await tick(1100); expect((await result).response.status).toBe(504);
  expect(axios.get.mock.calls[0][1].timeout).toBe(15000);
  expect(axios.get).toHaveBeenCalledTimes(1);
  axios.get.mockReset().mockResolvedValueOnce(saved());
  const controller = new AbortController(); controller.abort();
  result = getReport(url, { headers, signal: controller.signal, params: { refresh: true } }).catch((error) => error);
  expect((await result).message).toContain("polling stopped");
  expect(axios.get).toHaveBeenCalledTimes(1);
  axios.get.mockReset().mockResolvedValueOnce(saved()).mockRejectedValueOnce(new Error("Disconnected"));
  result = getReport(url, { headers, params: { refresh: true } }).catch((error) => error);
  await tick(); expect((await result).message).toContain("existing status");
  expect(axios.get).toHaveBeenCalledTimes(2);
});
test("automatic enabled refresh serves saved data immediately and bounds its status follow-up", async () => {
  setReportPollingEnabled(true);
  axios.get.mockResolvedValueOnce(saved()).mockResolvedValueOnce(saved("succeeded")).mockResolvedValueOnce(saved("succeeded"));
  expect((await getReport(url, { headers })).data.rows).toEqual([42]);
  await tick(); expect(axios.get).toHaveBeenCalledTimes(3);
  await tick(600000); expect(axios.get).toHaveBeenCalledTimes(3);
});
