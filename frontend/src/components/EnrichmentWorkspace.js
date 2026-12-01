import { useEffect, useRef, useState } from "react";
import axios from "axios";
import {
  Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControl, InputLabel, ListSubheader, MenuItem, Paper, Select, Skeleton, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from "@mui/material";
import { API_BASE_URL, getAuthHeaders, handleUnauthorized } from "../auth";
import { getCached, invalidateApiCache } from "../apiClient";

const countryNames = new Intl.DisplayNames(["en"], { type: "region" });
const countries = "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW"
  .split(" ").map((code) => countryNames.of(code)).sort((left, right) => left.localeCompare(right));
const usStateNamesByAbbreviation = {
  AL: "Alabama",
  AK: "Alaska",
  AZ: "Arizona",
  AR: "Arkansas",
  CA: "California",
  CO: "Colorado",
  CT: "Connecticut",
  DE: "Delaware",
  FL: "Florida",
  GA: "Georgia",
  HI: "Hawaii",
  ID: "Idaho",
  IL: "Illinois",
  IN: "Indiana",
  IA: "Iowa",
  KS: "Kansas",
  KY: "Kentucky",
  LA: "Louisiana",
  ME: "Maine",
  MD: "Maryland",
  MA: "Massachusetts",
  MI: "Michigan",
  MN: "Minnesota",
  MS: "Mississippi",
  MO: "Missouri",
  MT: "Montana",
  NE: "Nebraska",
  NV: "Nevada",
  NH: "New Hampshire",
  NJ: "New Jersey",
  NM: "New Mexico",
  NY: "New York",
  NC: "North Carolina",
  ND: "North Dakota",
  OH: "Ohio",
  OK: "Oklahoma",
  OR: "Oregon",
  PA: "Pennsylvania",
  RI: "Rhode Island",
  SC: "South Carolina",
  SD: "South Dakota",
  TN: "Tennessee",
  TX: "Texas",
  UT: "Utah",
  VT: "Vermont",
  VA: "Virginia",
  WA: "Washington",
  WV: "West Virginia",
  WI: "Wisconsin",
  WY: "Wyoming",
  DC: "District of Columbia",
};
const canadaProvinceNamesByAbbreviation = {
  AB: "Alberta",
  BC: "British Columbia",
  MB: "Manitoba",
  NB: "New Brunswick",
  NL: "Newfoundland and Labrador",
  NT: "Northwest Territories",
  NS: "Nova Scotia",
  NU: "Nunavut",
  ON: "Ontario",
  PE: "Prince Edward Island",
  QC: "Quebec",
  SK: "Saskatchewan",
  YT: "Yukon",
};
const stateOptions = { "United States": usStateNamesByAbbreviation, Canada: canadaProvinceNamesByAbbreviation };
const supportsStateFilter = (country) => ["United States", "Canada"].includes(country);
const SEARCH_URL = `${API_BASE_URL}/accounts/data-quality/search`;
const RUN_URL = `${API_BASE_URL}/accounts/enrichment-run`;
export const enrichmentFields = [
  ["websiteurl", "Website"], ["telephone1", "Phone"], ["description", "Description"],
  ["numberofemployees", "Employees"], ["address1_city", "City"], ["address1_stateorprovince", "State"],
  ["address1_country", "Country"], ["address1_postalcode", "Postal Code"], ["cr73c_naicscode", "NAICS"],
];
const fieldLabels = Object.fromEntries(enrichmentFields);
const statusLabels = { updated: "Updated", no_updates_needed: "No fields added", no_match: "No usable match", skipped_credit_limit: "Credit limit", failed: "Failed" };
const panel = { p: { xs: 2, sm: 3 }, border: "1px solid", borderColor: "divider", borderRadius: 2, minWidth: 0 };
const filterFieldSx = {
  minWidth: 0,
  "& .MuiOutlinedInput-root": {
    borderRadius: 2.5, bgcolor: "background.paper", minHeight: 46,
    transition: "border-color 150ms ease, box-shadow 150ms ease",
    "&:hover .MuiOutlinedInput-notchedOutline": { borderColor: "primary.main" },
    "&.Mui-focused": { boxShadow: "0 0 0 3px rgba(25, 118, 210, 0.10)" },
    "&.Mui-disabled": { bgcolor: "action.hover" },
  },
  "& .MuiSelect-select": { display: "flex", alignItems: "center", gap: 0.75, minWidth: 0 },
  "& .MuiInputLabel-root": { fontSize: "0.875rem", fontWeight: 600 },
  "& .MuiSelect-icon": { color: "text.secondary", right: 10 },
};
const filterMenuProps = {
  PaperProps: { elevation: 0, sx: {
    mt: 0.75, p: 0.5, borderRadius: 3, border: "1px solid", borderColor: "divider",
    boxShadow: "0 12px 36px rgba(15, 23, 42, 0.14)", maxHeight: 340,
    "& .MuiMenuItem-root": { borderRadius: 1.5, minHeight: 40, mx: 0.5, my: 0.25, fontSize: "0.875rem" },
    "& .MuiMenuItem-root.Mui-selected": { fontWeight: 600 },
  } },
};
const healthOptions = [
  ["all", "All", "text.disabled"], ["poor", "Poor", "error.main"],
  ["needs_enrichment", "Needs Enrichment", "warning.main"],
  ["good", "Good", "info.main"], ["excellent", "Excellent", "success.main"],
];
const healthLabel = (value) => {
  const option = healthOptions.find(([key]) => key === value) || healthOptions[0];
  return <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 1 }}>
    <Box component="span" aria-hidden="true" sx={{ width: 7, height: 7, borderRadius: "50%", bgcolor: option[2], flexShrink: 0 }} />{option[1]}
  </Box>;
};
const selectedFieldsLabel = (values, placeholder) => values.length ? <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, overflow: "hidden" }}>
  <Chip label={fieldLabels[values[0]]} size="small" sx={{ borderRadius: 1.5, fontWeight: 600, bgcolor: "action.selected", maxWidth: 135 }} />
  {values.length > 1 && <Chip label={`+${values.length - 1}`} size="small" sx={{ borderRadius: 1.5 }} />}
</Box> : <Box component="span" sx={{ color: "text.secondary" }}>{placeholder}</Box>;
const number = (value) => typeof value === "number" && Number.isFinite(value) ? value.toLocaleString("en-US") : "—";
const blank = (value) => value == null || (typeof value === "string" && !value.trim());

export default function EnrichmentWorkspace() {
  const [filters, setFilters] = useState({ search: "", missing: [], missingOperator: "and", country: "", state: "", city: "", sector: "", dataHealth: "all" });
  const [query, setQuery] = useState(null);
  const [rows, setRows] = useState([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState([]);
  const [fields, setFields] = useState([]);
  const [detail, setDetail] = useState(null);
  const [confirm, setConfirm] = useState(false);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState("");
  const [result, setResult] = useState(null);
  const requestVersion = useRef(0);
  const loadMoreTarget = useRef(null);
  const fetching = useRef(false);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  useEffect(() => {
    if (!query) return undefined;
    const version = ++requestVersion.current;
    fetching.current = true;
    setLoading(true); setError("");
    if (query.page === 0) {
      setSelected([]); setRows([]); setHasMore(false);
      if (loadMoreTarget.current) loadMoreTarget.current.parentElement.scrollTop = 0;
    }
    const { force, ...params } = query;
    getCached(SEARCH_URL, { headers: getAuthHeaders(), params, ttl: 60000, timeout: 300000, force: Boolean(force) })
      .then(({ data }) => { if (version === requestVersion.current) {
        const accounts = data.data || [];
        setRows((previous) => {
          if (query.page === 0) return accounts;
          const ids = new Set(previous.map((row) => row.accountid).filter(Boolean));
          return [...previous, ...accounts.filter((row) => {
            if (!row.accountid) return true;
            if (ids.has(row.accountid)) return false;
            ids.add(row.accountid); return true;
          })];
        });
        setHasMore(Boolean(data.has_more) && accounts.length > 0);
      } })
      .catch((err) => { if (version === requestVersion.current && !handleUnauthorized(err)) setError(query.page === 0 ? "Unable to search Accounts. Try again or narrow your filters." : "Unable to load more Accounts. Try again."); })
      .finally(() => { if (version === requestVersion.current) { fetching.current = false; setLoading(false); } });
    return () => { requestVersion.current += 1; };
  }, [query]);

  useEffect(() => {
    if (!query || !hasMore || loading || running || error || query.page >= 199 || !loadMoreTarget.current) return undefined;
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting) || fetching.current) return;
      fetching.current = true;
      setQuery((previous) => ({ ...previous, page: previous.page + 1, force: false }));
    }, { root: loadMoreTarget.current.parentElement, rootMargin: "0px 0px 200px 0px" });
    observer.observe(loadMoreTarget.current);
    return () => observer.disconnect();
  }, [query, hasMore, loading, running, error]);

  function search(event) {
    event.preventDefault();
    setResult(null); setRunError("");
    setQuery({ enrichment_fields: true, search: filters.search.trim(), missing_fields: filters.missing.join("|"), missing_operator: filters.missingOperator,
      data_health: filters.dataHealth,
      needs_attention: filters.missing.length === 0, country: filters.country.trim() || "all",
      states: supportsStateFilter(filters.country) ? filters.state.trim() : "", cities: filters.city.trim(), sector: filters.sector.trim() || "all", page: 0, page_size: 25 });
  }
  function changeFilter(key) {
    return (event) => {
      const value = event.target.value;
      setFilters((previous) => ({ ...previous, [key]: value, ...(key === "country" ? { state: "" } : {}) }));
    };
  }
  function toggle(id) { setSelected((previous) => previous.includes(id) ? previous.filter((item) => item !== id) : [...previous, id]); }
  async function run() {
    if (!selected.length || !fields.length || running) return;
    setRunning(true); setRunError("");
    try {
      const { data } = await axios.post(RUN_URL, { account_ids: selected, fields_to_update: fields }, { headers: getAuthHeaders(), timeout: 300000 });
      if (!mounted.current) return;
      setResult(data); setConfirm(false); setFields([]);
      invalidateApiCache(SEARCH_URL);
      setQuery((previous) => ({ ...previous, page: 0, force: true }));
    } catch (err) {
      if (mounted.current && !handleUnauthorized(err)) setRunError("Unable to complete enrichment. Review the Accounts before retrying.");
    } finally { if (mounted.current) setRunning(false); }
  }
  const eligibleIds = rows.map((row) => row.accountid).filter(Boolean);
  const allSelected = eligibleIds.length > 0 && eligibleIds.every((id) => selected.includes(id));

  return <Stack spacing={3} sx={{ minWidth: 0 }}>
    <Paper elevation={0} sx={panel} component="section" aria-labelledby="accounts-to-enrich-title">
      <Typography id="accounts-to-enrich-title" component="h2" variant="h6">Accounts to Enrich</Typography>
      <Box component="form" onSubmit={search} sx={{ mt: 2 }}>
        <Box sx={{ display: "grid", gap: 1.5, alignItems: "center", gridTemplateColumns: "minmax(0, 1fr) auto" }}>
          <TextField fullWidth label="Search Accounts" size="small" value={filters.search} onChange={changeFilter("search")} disabled={running} />
          <Button type="submit" variant="contained" sx={{ minHeight: 44 }} disabled={running || loading}>Search Dynamics</Button>
        </Box>
        <Box sx={{ display: "grid", gap: 1.5, mt: 2, alignItems: "start", gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "repeat(2, minmax(0, 1fr))", lg: "repeat(5, minmax(0, 1fr))" } }}>
          <TextField select label="Missing Information" size="small" sx={filterFieldSx} InputLabelProps={{ shrink: true }}
            SelectProps={{ multiple: true, displayEmpty: true, MenuProps: filterMenuProps, renderValue: (values) => selectedFieldsLabel(values, "Any missing") }}
            value={filters.missing} onChange={changeFilter("missing")} disabled={running}
            helperText={filters.missing.length ? `Missing ${filters.missingOperator === "and" ? "all" : "any"} selected fields · Search to apply` : undefined}>
            <ListSubheader component="div" sx={{ bgcolor: "background.paper", py: 1, lineHeight: "normal" }} onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
              <Typography variant="caption" component="p" sx={{ mb: 1 }}>Match missing fields</Typography>
              <ToggleButtonGroup exclusive size="small" value={filters.missingOperator} aria-label="Missing fields operator"
                onChange={(_event, value) => { if (value) setFilters((previous) => ({ ...previous, missingOperator: value })); }}>
                <ToggleButton value="and">AND · All</ToggleButton>
                <ToggleButton value="or">OR · Any</ToggleButton>
              </ToggleButtonGroup>
            </ListSubheader>
            {enrichmentFields.map(([key, label]) => <MenuItem key={key} value={key}><Checkbox size="small" checked={filters.missing.includes(key)} />{label}</MenuItem>)}
          </TextField>
          <TextField select label="Country" size="small" sx={filterFieldSx} SelectProps={{ displayEmpty: true, MenuProps: filterMenuProps }} value={filters.country} onChange={changeFilter("country")} disabled={running} InputLabelProps={{ shrink: true }}>
            <MenuItem value="">All countries</MenuItem>{countries.map((country) => <MenuItem key={country} value={country}>{country}</MenuItem>)}
          </TextField>
          <TextField select label="State / Province" size="small" sx={filterFieldSx} SelectProps={{ displayEmpty: true, MenuProps: filterMenuProps }} InputLabelProps={{ shrink: true }} value={filters.state} onChange={changeFilter("state")} disabled={running || !supportsStateFilter(filters.country)}
            helperText={!supportsStateFilter(filters.country) ? "Select United States or Canada" : undefined}>
            <MenuItem value="">All states / provinces</MenuItem>
            {Object.entries(stateOptions[filters.country] || {}).sort((left, right) => left[1].localeCompare(right[1])).map(([code, name]) => <MenuItem key={code} value={code}>{name}</MenuItem>)}
          </TextField>
          {[ ["city", "City"], ["sector", "Sector"] ].map(([key, label]) => <TextField key={key} label={label} size="small" sx={filterFieldSx} value={filters[key]} onChange={changeFilter(key)} disabled={running} />)}
          <TextField select label="Data Health" size="small" sx={filterFieldSx} SelectProps={{ MenuProps: filterMenuProps, renderValue: healthLabel }} InputLabelProps={{ shrink: true }} value={filters.dataHealth} onChange={changeFilter("dataHealth")} disabled={running}>
            {healthOptions.map(([value]) => <MenuItem key={value} value={value}>{healthLabel(value)}</MenuItem>)}
          </TextField>
        </Box>
      </Box>

      {selected.length > 0 && <Box sx={{ mt: 2, p: 2, bgcolor: "action.hover", borderRadius: 1 }} aria-label="Selected Account actions">
        <Stack direction={{ xs: "column", sm: "row" }} spacing={2} alignItems={{ xs: "stretch", sm: "center" }}>
          <Typography variant="body2" fontWeight={650}>{selected.length} Accounts selected</Typography>
          <FormControl size="small" sx={{ ...filterFieldSx, flex: 1 }}><InputLabel id="manual-fields-label">Fields to enrich</InputLabel>
            <Select multiple label="Fields to enrich" labelId="manual-fields-label" value={fields} onChange={(event) => setFields(event.target.value)} disabled={running} MenuProps={filterMenuProps} renderValue={(values) => selectedFieldsLabel(values, "Choose fields")}>
              {enrichmentFields.map(([key, label]) => <MenuItem key={key} value={key}><Checkbox size="small" checked={fields.includes(key)} />{label}</MenuItem>)}
            </Select></FormControl>
          <Button variant="contained" sx={{ minHeight: 44 }} disabled={!fields.length || running} onClick={() => { setRunError(""); setConfirm(true); }}>Enrich Selected</Button>
        </Stack>
        {!fields.length && <Typography variant="caption" color="text.secondary">Choose at least one field to enrich.</Typography>}
      </Box>}
      {result && <Box sx={{ mt: 2 }} role="status">
        <Typography variant="subtitle2">Enrichment complete</Typography>
        <Typography variant="body2">{number(result.processed)} Accounts processed · {number(result.updated)} updated{Object.entries(statusLabels).filter(([key]) => key !== "updated").map(([key, label]) => {
          const count = (result.results || []).filter((item) => item.status === key).length;
          return count ? ` · ${count} ${label.toLowerCase()}` : "";
        })}</Typography>
        <Box component="details" sx={{ mt: 1 }}><Typography component="summary" variant="body2" sx={{ cursor: "pointer" }}>View Account outcomes</Typography>
          <TableContainer sx={{ mt: 1, overflowX: "auto" }}><Table size="small" aria-label="Manual enrichment outcomes"><TableHead><TableRow>{["Account", "Result", "Fields Added / Reason"].map((label) => <TableCell key={label}>{label}</TableCell>)}</TableRow></TableHead>
            <TableBody>{(result.results || []).map((item, index) => <TableRow key={`${item.account_id}-${index}`}><TableCell>{item.account_name || item.account_id}</TableCell><TableCell>{item.completion_uncertain ? "Failed — update unconfirmed" : statusLabels[item.status] || "Outcome unavailable"}</TableCell><TableCell>{item.fields_updated?.length ? item.fields_updated.map((key) => fieldLabels[key] || key).join(", ") : item.reason || "No fields added"}</TableCell></TableRow>)}</TableBody>
          </Table></TableContainer>
        </Box>
      </Box>}
      {error && <Alert severity="error" sx={{ mt: 2 }} action={<Button onClick={() => setQuery((previous) => ({ ...previous, force: true }))}>Retry</Button>}>{error}</Alert>}
      <TableContainer component={Box} tabIndex={0} role="region" aria-label="Accounts to Enrich table" aria-busy={loading} sx={{ mt: 2, maxHeight: 600, overflow: "auto" }}>
        <Table stickyHeader aria-label="Accounts to Enrich" sx={{ minWidth: 720 }}><TableHead><TableRow>
          <TableCell padding="checkbox"><Checkbox size="small" inputProps={{ "aria-label": "Select all loaded Accounts" }} checked={allSelected} indeterminate={selected.length > 0 && !allSelected} disabled={running || !eligibleIds.length} onChange={() => setSelected(allSelected ? [] : eligibleIds)} /></TableCell>
          {["Account", "Location", "Missing Information", "Completeness", "Health Score", "Details"].map((label) => <TableCell key={label}>{label}</TableCell>)}
        </TableRow></TableHead><TableBody>
          {rows.map((row, index) => {
            const missing = enrichmentFields.filter(([key]) => blank(row[key])).map(([, label]) => label);
            return <TableRow key={row.accountid || index} hover>
              <TableCell padding="checkbox"><Checkbox size="small" inputProps={{ "aria-label": `Select ${row.name || "unnamed Account"}` }} checked={selected.includes(row.accountid)} disabled={running || !row.accountid} onChange={() => toggle(row.accountid)} /></TableCell>
              <TableCell sx={{ minWidth: 150, maxWidth: 230, overflowWrap: "anywhere", fontWeight: 650 }}>{row.name || "Unnamed Account"}</TableCell>
              <TableCell sx={{ minWidth: 140, maxWidth: 190, overflowWrap: "anywhere" }}>{[row.address1_city, row.address1_stateorprovince, row.address1_country].filter((value) => !blank(value)).join(", ") || "—"}</TableCell>
              <TableCell sx={{ minWidth: 180, maxWidth: 280, overflowWrap: "anywhere" }}>{missing.join(", ") || "Complete"}</TableCell>
              <TableCell><Tooltip title="Completeness of Website, Phone, Description, Employees and location. This is not enrichment eligibility or success."><Typography variant="body2">{typeof row.data_quality_score === "number" ? `${row.data_quality_score}%` : "—"}</Typography></Tooltip></TableCell>
              <TableCell>{typeof row.cr73c_datahealthscore === "number" ? `${row.cr73c_datahealthscore} / 100` : "Unscored"}</TableCell>
              <TableCell><Button size="small" aria-label={`Details for ${row.name || "unnamed Account"}`} onClick={() => setDetail(row)}>Details</Button></TableCell>
            </TableRow>;
          })}
          {loading && Array.from({ length: 4 }, (_, index) => <TableRow key={`loading-${index}`}>{Array.from({ length: 7 }, (_, cell) => <TableCell key={cell}><Skeleton aria-label="Loading Account" /></TableCell>)}</TableRow>)}
          {!loading && !rows.length && <TableRow><TableCell colSpan={7} sx={{ py: 5, textAlign: "center", color: "text.secondary" }}>{query ? error ? "Account search unavailable." : "No Accounts matched your search." : "Search Dynamics to find Accounts that need enrichment."}</TableCell></TableRow>}
        </TableBody></Table>
        <Box ref={loadMoreTarget} sx={{ height: 1 }} />
      </TableContainer>
      {query && <Typography role="status" variant="caption" color="text.secondary" component="p" sx={{ mt: 2 }}>
        {rows.length} Accounts loaded{loading ? " · Loading Accounts…" : error ? "" : hasMore ? query.page >= 199 ? " · Search limit reached. Narrow your filters to see more Accounts." : " · Scroll for more" : rows.length ? " · All matching Accounts loaded" : ""}
      </Typography>}
    </Paper>

    <Dialog open={confirm} onClose={() => { if (!running) setConfirm(false); }} fullWidth maxWidth="sm"><DialogTitle>Confirm enrichment</DialogTitle><DialogContent>
      <Typography variant="body2">{selected.length} Accounts will be checked for: {fields.map((key) => fieldLabels[key]).join(", ")}.</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>Only blank Dynamics values will be filled. Existing values will not be overwritten.</Typography>
      {runError && <Alert severity="error" sx={{ mt: 2 }}>{runError}</Alert>}
    </DialogContent><DialogActions><Button disabled={running} onClick={() => setConfirm(false)}>Cancel</Button><Button variant="contained" disabled={running || !fields.length || !selected.length} onClick={run}>{running ? "Enriching…" : "Run Enrichment"}</Button></DialogActions></Dialog>
    <Dialog open={Boolean(detail)} onClose={() => setDetail(null)} fullWidth maxWidth="sm"><DialogTitle>{detail?.name || "Account details"}</DialogTitle><DialogContent><Stack spacing={1.5}>
      {detail && [...enrichmentFields, ["new_sector", "Sector"], ["new_subsector", "Subsector"]].map(([key, label]) => <Box key={key}><Typography variant="caption" color="text.secondary">{label}</Typography><Typography variant="body2" sx={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{blank(detail[key]) ? "Missing" : String(detail[key])}</Typography></Box>)}
    </Stack></DialogContent><DialogActions><Button onClick={() => setDetail(null)}>Close</Button></DialogActions></Dialog>
  </Stack>;
}
