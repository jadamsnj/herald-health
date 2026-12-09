import { showSpotMeasurements } from "./spot-measurements.js";
import { showMonitoringPlan } from "./monitoring-plan.js";
import { activityPanel, capacityScenario } from './practice.js';
import { hasDataGap, inQueue, isFlagged, isPending, trendGeometry } from './review.js';

const icons = {
  performance: '<path d="M4 20V9m6 11V4m6 16v-7m5 7H2"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  wave: '<path d="m3 7 4 11 5-13 5 13 4-11"/>',
  rounds: '<rect x="4" y="5" width="16" height="16" rx="3"/><path d="M9 5V3h6v2M8 11h8m-8 4h5"/>',
  gap: '<path d="M3 12h4l2-5 3 10 2-5h2m3 0h2"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
  pulse: '<path d="M2 12h5l3-7 4 14 3-7h5"/>',
  building: '<path d="M4 21h16M6 21V7l6-4 6 4v14M9 10h.01M15 10h.01M9 14h.01M15 14h.01M11 21v-3h2v3"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.3"/><rect x="14" y="3" width="7" height="7" rx="1.3"/><rect x="3" y="14" width="7" height="7" rx="1.3"/><rect x="14" y="14" width="7" height="7" rx="1.3"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/><circle cx="9" cy="7" r="4"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/>',
  activity: '<path d="M3 19h18M5 15l4-4 4 2 6-8M15 5h4v4"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M10 3h4l.6 2.4 2 .9 2.2-.9 2 3.5-1.7 1.6v2.4l1.7 1.7-2 3.5-2.2-.8-2 .9L14 21h-4l-.6-2.7-2-.9-2.2.8-2-3.5 1.7-1.7v-2.4L3.2 9l2-3.5 2.2.9 2-.9z"/>',
  'chevron-right': '<path d="m9 6 6 6-6 6"/>',
  'chevron-down': '<path d="m6 9 6 6 6-6"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 6M20 5v6h-6"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  warning: '<path d="M10.3 4.8 3.3 17a2 2 0 0 0 1.7 3h14a2 2 0 0 0 1.7-3l-7-12.2a2 2 0 0 0-3.4 0ZM12 9v4m0 3h.01"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  'sync-off': '<path d="M3 3l18 18M8 16a8 8 0 0 0 12-6m0-5v5h-5M4 19v-5h5M4 14a8 8 0 0 1 .6-4.7M9 4.6A8 8 0 0 1 17 6"/>',
  phone: '<path d="M21 16.5v2.8a2 2 0 0 1-2.2 2 17 17 0 0 1-7.5-2.7 17 17 0 0 1-5.2-5.2A17 17 0 0 1 3.4 6 2 2 0 0 1 5.4 3.8h2.8a2 2 0 0 1 2 1.7l.5 2.7a2 2 0 0 1-.5 2.1L9 11.5a13 13 0 0 0 4.5 4.5l1.2-1.2a2 2 0 0 1 1.5-.5l2.7.5a2 2 0 0 1 1.7 2Z"/>',
  external: '<path d="M13 5h6v6m0-6-8 8m7 1v5H5V6h5"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  ledger: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h6"/>',
  sparkle: '<path d="M12 2l1.6 5.4L19 9l-5.4 1.6L12 16l-1.6-5.4L5 9l5.4-1.6L12 2Zm7 13 1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2ZM5 14l1 3 3 1-3 1-1 3-1-3-3-1 3-1 1-3Z"/>',
};

const tiers = {
  ACTION_REQUIRED: ['Action required', 'red'],
  WATCH_LIST: ['Watch list', 'amber'],
  STABLE: ['Stable', 'green'],
  INSUFFICIENT_DATA: ['Insufficient data', 'slate'],
  MISSING_SYNC: ['Missing sync', 'slate'],
  UNSCORED: ['Unscored', 'slate'],
};

const views = {
  agent: ['Clinical assistant', 'Daily clinical review', 'Ask questions about the selected day’s patient records and history.'],
  digest: ['Morning rounds', 'Remote patient monitoring', 'Review signals and outstanding outreach.', 'Patient worklist', 'Ordered by priority for the selected day'],
  impact: ['Practice impact', 'Practice operations', 'Review monitoring activity and model the value of staff time.', '', ''],
  patients: ['Patients', 'Patient directory', 'Find a monitored patient and review their wearable history.', 'Patient directory', 'Active patients in the clinic'],
  cohort: ['Cohort explorer', 'Cohort analysis', 'Search across triage scores, wearable sources, and patient check-ins.', 'Matching patients', 'Results for the selected report date'],
  rpm: ['RPM tracker', 'Remote patient monitoring', 'Review transmission days, logged call minutes, and code eligibility.', 'Monitoring activity', 'Rolling 30-day transmissions · monthly call minutes'],
};

const providers = {
  winslow_band_v1: 'Herald Health Band',
  oura: 'Oura',
  whoop: 'WHOOP',
  fitbit: 'Fitbit',
  amazfit_zepp: 'Amazfit Zepp',
};

const state = {
  config: null, date: '', view: 'digest', rows: [], queue: new Map(), counts: {}, digest: null,
  filter: 'all', name: '', selected: null, trend: 'auto', activity: 'transmissions', mine: false,
  scenario: {annualCost:'10000', hourlyValue:'', hoursPerWeek:'', weeks:'52'},
  cohort: { query: '', filters: {}, rows: [], applied: {}, ready: false },
};

const $ = (selector) => document.querySelector(selector);
const view = $('#view');
const dialog = $('#dialog');
const dialogBody = $('#dialog-body');
let dashboardRequest;
let cohortRequest;
let dialogRequest;
let toastTimer;
let agentRequest;

function icon(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
}

for (const node of document.querySelectorAll('[data-icon]')) node.innerHTML = icon(node.dataset.icon);

function escapeHtml(value) {
  const replacements = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(value ?? '').replace(/[&<>"']/g, (character) => replacements[character]);
}

function localDate() {
  const today = new Date();
  return [today.getFullYear(), today.getMonth() + 1, today.getDate()].map((part) => String(part).padStart(2, '0')).join('-');
}

function formatDate(value, compact = false) {
  if (!value) return '—';
  return new Date(`${value}T12:00:00Z`).toLocaleDateString('en-US', {
    ...(compact ? {} : { weekday: 'short', year: 'numeric' }),
    month: 'short', day: 'numeric', timeZone: 'UTC',
  });
}

function number(value, digits = 0) {
  return value == null ? '—' : Number(value).toLocaleString('en-US', { maximumFractionDigits: digits });
}

function providerName(value) {
  if (value?.startsWith('ow:')) return (providers[value.slice(3)] ?? value.slice(3)) + ' · Open Wearables';
  return providers[value] ?? value ?? 'No wearable data';
}

function toneFor(tier) {
  return tiers[tier]?.[1] ?? 'slate';
}

function tierBadge(tier) {
  return `<span class="badge ${toneFor(tier)}"><i class="status-dot"></i>${escapeHtml(tiers[tier]?.[0] ?? tier)}</span>`;
}

function initials(name) {
  return name.trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join('').toUpperCase();
}

function avatar(patient) {
  const variation = [...patient.patient_id].reduce((sum, letter) => sum + letter.charCodeAt(0), 0) % 5;
  return `<span class="avatar v${variation}" aria-hidden="true">${escapeHtml(initials(patient.full_name))}</span>`;
}

async function request(path, { method = 'GET', body, signal, file = false } = {}) {
  const response = await fetch(path, {
    method, signal, cache: 'no-store',
    ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const message = Array.isArray(payload.detail)
      ? payload.detail.map((problem) => problem.msg).join('. ')
      : payload.detail;
    throw new Error(message || `The server returned ${response.status}.`);
  }
  return file ? response : response.json();
}

function url(path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value != null));
  return `/api/v1/${path}${query.size ? `?${query}` : ''}`;
}

function clinicParams() {
  return { clinic_id: state.config.clinic_id, target_date: state.date };
}

function cohortBody(filters = {}, query = '') {
  return {
    ...clinicParams(), clinician_id: state.config.clinician_id,
    filters: Object.keys(filters).length ? filters : null,
    natural_language_query: query || null,
  };
}

function displayStatus(message, error = false) {
  const indicator = error ? icon('warning') : '<span class="spinner" aria-hidden="true"></span>';
  return `<div class="panel notice ${error ? 'error' : ''}" role="${error ? 'alert' : 'status'}">
    ${indicator}${escapeHtml(message)}${error ? '<button class="button" data-action="refresh">Retry</button>' : ''}</div>`;
}

function toast(message) {
  $('#toast').textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('#toast').textContent = ''; }, 3800);
}

function setViewFromHash() {
  const hash = location.hash.slice(1);
  if (hash === 'content') return;
  const next = Object.hasOwn(views, hash) ? hash : 'digest';
  if (state.view !== next) {
    state.name = '';
    state.filter = 'all';
    state.selected = null;
  }
  agentRequest?.abort();
  state.view = next;
  state.mine = false;
  document.querySelector('[data-action="export"]').hidden = ['agent','impact'].includes(next);
  document.querySelector('[data-action="handoff"]').hidden = next !== 'digest';
  const [title, kicker, description] = views[next];
  $('#mobile-view-name').textContent = title;
  $('#page-heading').textContent = title;
  $('#page-kicker').textContent = next === 'digest' ? 'Remote patient monitoring' : kicker;
  $('#page-description').textContent = description;
  document.title = `${title} · Herald Health`;
  for (const anchor of document.querySelectorAll('[data-view]')) {
    if (anchor.dataset.view === next) anchor.setAttribute('aria-current', 'page');
    else anchor.removeAttribute('aria-current');
    anchor.title = views[anchor.dataset.view][0];
  }
  if (state.digest) {
    render();
    if (next === 'cohort' && !state.cohort.ready) loadCohort();
  }
}

async function start() {
  try {
    state.config = await request(url('workspace'));
    state.date = state.config.demo_date || localDate();
    $('#clinic-name').textContent = state.config.clinic_name;
    $('#clinician-name').textContent = state.config.clinician_name;
    $('#clinician-initial').textContent = initials(state.config.clinician_name.replace(/^Dr\.\s+/i, ''));
    if (state.config.source_setup_url) {
      const sourceLink = $('#source-link');
      sourceLink.href = state.config.source_setup_url;
      sourceLink.hidden = false;
    }
    $('#demo-label').hidden = !state.config.demo_date;
    setViewFromHash();
    await loadDashboard();
  } catch (error) {
    view.setAttribute('aria-busy', 'false');
    view.innerHTML = displayStatus(`Unable to open the workspace. ${error.message}`, true);
  }
}

async function loadDashboard({ silent = false } = {}) {
  agentRequest?.abort();
  dashboardRequest?.abort();
  cohortRequest?.abort();
  const controller = new AbortController();
  dashboardRequest = controller;
  const { signal } = controller;
  $('#report-date').value = state.date;
  $('#date-label').textContent = formatDate(state.date);
  view.setAttribute('aria-busy', 'true');
  if (!silent) {
    state.digest = null;
    view.innerHTML = displayStatus('Loading patient data…');
  }
  try {
    const [digest, cohort] = await Promise.all([
      request(url('doctor/morning-digest', { ...clinicParams(), include_watch_list: true }), { signal }),
      request(url('doctor/cohort-search'), { method: 'POST', body: cohortBody(), signal }),
    ]);
    if (signal.aborted) return;
    state.digest = digest;
    state.rows = cohort.patients;
    state.counts = Object.fromEntries(Object.keys(tiers).map((tier) => [tier, 0]));
    for (const patient of state.rows) state.counts[patient.tier] = (state.counts[patient.tier] ?? 0) + 1;
    state.queue = new Map(digest.prioritized_call_queue.map((entry) => [entry.patient.patient_id, entry]));
    state.cohort.ready = false;
    state.cohort.rows = [];
    state.cohort.applied = {};
    render();
    if (state.view === 'cohort') await loadCohort();
  } catch (error) {
    if (signal.aborted) return;
    if (silent) toast(`Unable to refresh patient data. ${error.message}`);
    else view.innerHTML = displayStatus(`Unable to load patient data. ${error.message}`, true);
  } finally {
    if (!signal.aborted) view.setAttribute('aria-busy', 'false');
  }
}

function physicianLabel(patient) {
  const owner = patient.assigned_clinician_id;
  if (!owner) return 'Unassigned';
  if (owner === state.config.clinician_id) return state.config.clinician_name;
  const match = /^dr_([a-z]+)_\d+$/i.exec(owner);
  return match ? `Dr. ${match[1][0].toUpperCase()}${match[1].slice(1)}` : owner;
}

function renderImpact() {
  const activity = state.digest.weekly_activity;
  const tx = activity.reduce((n,day) => n + day.transmissions, 0);
  const checkins = activity.reduce((n,day) => n + day.checkins, 0);
  const flagged = state.rows.filter(isFlagged);
  const done = flagged.filter(p => !isPending(p)).length;
  const fields = [
    ['annualCost','Annual software cost ($)',1,100000000,'10000'],
    ['hourlyValue','Value per staff hour ($)',0.01,100000,'e.g. 50'],
    ['hoursPerWeek','Hours freed per week',0,168,'e.g. 4'],
    ['weeks','Working weeks per year',1,52,'52'],
  ];
  view.innerHTML = `<div class="impact-top">${activityPanel(activity, state.rows.length, state.activity, formatDate)}<section class="impact-observed"><div class="observed-title"><h2>Practice activity</h2><p>${formatDate(state.date)}</p></div>
    <dl><div><dt>Wearable patient-days</dt><dd>${tx}</dd><small>4+ hours of wear · last 7 days</small></div>
    <div><dt>Patient check-ins</dt><dd>${checkins}</dd><small>Submitted · last 7 days</small></div>
    <div><dt>Flagged outreach completed</dt><dd>${done}<small> / ${flagged.length}</small></dd><small>Selected report date</small></div></dl></section></div>
    <section class="scenario"><div class="scenario-intro"><p class="eyebrow">Planning tool</p><h2>Staff capacity model</h2><p>Enter your practice’s costs and expected time savings to estimate the value of recovered staff capacity.</p>
      <details><summary>How the model works</summary><p>Annual capacity value equals hours freed per week × working weeks × hourly value. Net value subtracts the annual software cost. This scenario excludes reimbursement and implementation costs.</p></details></div>
      <form id="capacity-form" class="scenario-inputs">${fields.map(([k,label,min,max,hint]) =>
      `<label class="field">${label}<input name="${k}" type="number" min="${min}" max="${max}" step="any" placeholder="${hint}" required value="${escapeHtml(state.scenario[k])}"></label>`).join('')}</form>
      <div id="capacity-result" class="capacity-result" aria-live="polite"></div></section>`;
  updateScenario();
}

function updateScenario() {
  const form = $('#capacity-form');
  state.scenario = Object.fromEntries(new FormData(form));
  const result = form.checkValidity() ? capacityScenario(state.scenario) : null;
  const output = $('#capacity-result');
  if (!result) {
    output.innerHTML = '<b>Scenario estimate</b><p>Enter valid values in all four fields to calculate break-even and annual net value.</p>';
    return;
  }
  const money = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0});
  output.innerHTML = `<div><small>Estimated annual net value</small><strong>${money.format(result.net)}</strong></div>
    <div><small>Modeled return on software cost</small><strong>${number(result.roi,1)}%</strong></div>
    <div><small>Weekly hours to break even</small><strong>${number(result.breakEven,2)} h</strong></div>`;
}

function searchField() {
  return `<label class="search-field">${icon('search')}<input type="search" id="patient-search" placeholder="Find a patient" aria-label="Find a patient" value="${escapeHtml(state.name)}"></label>`;
}

function queueTabs() {
  const roster = state.mine ? state.rows.filter(p => p.assigned_clinician_id === state.config.clinician_id) : state.rows;
  const options = [
    ['all','All patients', roster.length],
    ['outreach','Pending outreach',roster.filter(isPending).length],
    ['gaps','Data gaps',roster.filter(hasDataGap).length],
  ];
  const tierOptions = Object.entries(tiers).map(([key,[label]]) =>
    `<option value="${key}" ${state.filter === key ? 'selected' : ''}>${label} (${roster.filter(p => p.tier === key).length})</option>`).join('');
  return `<div class="queue-tools"><div class="tabs" aria-label="Work queue">${options.map(([key,label,count]) =>
    `<button class="tab" data-filter="${key}" aria-pressed="${state.filter === key}">${label} <b>${count}</b></button>`).join('')}</div>
    <div class="queue-extra"><label class="mine"><input type="checkbox" id="my-roster" ${state.mine ? 'checked' : ''}>My patients</label><select class="tier-select" aria-label="Filter by priority"><option value="all">Priority</option>${tierOptions}</select></div></div>`;
}

function plot(groups, radius, color) {
  return groups.map(points => {
    const coordinates = points.map(([x,y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' ');
    const markers = points.map(([x,y]) => 
      `<circle cx="${x}" cy="${y}" r="${radius}" fill="${color}"/>`).join('');
    return `<polyline fill="none" stroke="${color}" stroke-width="1.8" vector-effect="non-scaling-stroke" points="${coordinates}" stroke-linecap="round" stroke-linejoin="round"/>
      ${markers}`;
  }).join('');
}

function scoreMarkup(patient) {
  if (hasDataGap(patient) || patient.priority_score == null) return '—';
  return `<span class="score ${toneFor(patient.tier)}">${number(patient.priority_score)}<small>/100</small></span>`;
}

function queueRow(patient) {
  const selected = patient.patient_id === state.selected;
  const id = escapeHtml(patient.patient_id);
  const patientCell = `<div class="patient-cell">${avatar(patient)}<div>
    <button class="patient-link" data-action="select-patient" data-id="${id}" aria-controls="inspector" aria-pressed="${selected}">${escapeHtml(patient.full_name)}</button>
    <span class="patient-sub">${number(patient.age)} yrs · ${escapeHtml(providerName(patient.provider))}</span>
    </div></div>`;
  let cells = `<td>${tierBadge(patient.tier)}</td><td>${scoreMarkup(patient)}</td>`;
  if (state.view === 'rpm') {
    cells = `<td>${number(patient.transmitted_days_30d)} days</td><td>${number(patient.interactive_minutes_month)} min</td>
      <td>${escapeHtml(patient.device_supply_code?.replace('CPT_', '') ?? '—')}</td><td>${escapeHtml(patient.care_mgmt_code?.replace('CPT_', '') ?? '—')}</td>`;
  } else if (state.view === 'digest') {
    const status = patient.call_status === 'COMPLETED' ? ' · Call logged' : '';
    return `<tr data-patient="${id}" class="${selected ? 'selected' : ''}"><td><div class="index-name"><button class="patient-link" data-action="select-patient" data-id="${id}" aria-controls="inspector" aria-pressed="${selected}">${escapeHtml(patient.full_name)}</button>
      <span class="index-score">${scoreMarkup(patient)}</span></div>
      <div class="index-status">${tierBadge(patient.tier)}<span>${status}</span></div></td></tr>`;
  }
  return `<tr data-patient="${id}" class="${selected ? 'selected' : ''}"><td>${patientCell}</td>${cells}<td aria-hidden="true"><span class="row-arrow">${icon('chevron-right')}</span></td></tr>`;
}

function displayRows() {
  const patients = state.view === 'cohort' ? state.cohort.rows : state.rows;
  const search = state.name.trim().toLowerCase();
  const matches = patients.filter((patient) =>
    (!state.mine || patient.assigned_clinician_id === state.config.clinician_id) &&
    inQueue(patient, state.filter) &&
    `${patient.full_name} ${patient.patient_id}`.toLowerCase().includes(search));
  if (state.view === 'patients') matches.sort((a, b) => a.full_name.localeCompare(b.full_name));
  if (state.view === 'rpm') matches.sort((a, b) => b.interactive_minutes_month - a.interactive_minutes_month);
  return matches;
}

function updateTables() {
  const tbody = $('#patient-rows');
  if (!tbody) return;
  const rows = displayRows();
  if (!rows.some(patient => patient.patient_id === state.selected)) {
    state.selected = rows[0]?.patient_id ?? null;
    state.trend = 'auto';
  }
  const columns = state.view === 'rpm' ? 6 : state.view === 'digest' ? 1 : 4;
  const empty = state.view === 'cohort' && !state.cohort.ready ? 'Loading cohort results…' : 'No patients match this view.';
  tbody.innerHTML = rows.length ? rows.map(queueRow).join('') : `<tr><td class="table-empty" colspan="${columns}">${empty}</td></tr>`;
  $('#row-count').textContent = `Showing ${rows.length} ${rows.length === 1 ? 'patient' : 'patients'}`;
  renderInspector(rows.find((patient) => patient.patient_id === state.selected));
}

function metric(label, unit, today, baseline) {
  return `<tr><th scope="row">${label} <small>(${unit})</small></th>
    <td>${number(today, 1)}</td><td>${number(baseline, 1)}</td></tr>`;
}

const signalSpec = {
  rhr: ['Resting heart rate', 'RHR', 'bpm', 'rhr_bpm', 'rhr_mean', 'rhr_spark_7d'],
  hrv: ['Heart rate variability', 'HRV', 'ms', 'hrv_rmssd_ms', 'hrv_mean', 'hrv_spark_7d'],
  spo2: ['Oxygen saturation', 'SpO₂', '%', 'spo2_mean_pct', 'spo2_mean', 'spo2_spark_7d'],
};

function trendCard(patient) {
  const reason = patient.headline_summary || '';
  const preferred = /spo2/i.test(reason) ? 'spo2' : /hrv/i.test(reason) ? 'hrv' : 'rhr';
  const key = state.trend === 'auto' ? preferred : state.trend;
  const [label,,unit,todayKey,baseKey,seriesKey] = signalSpec[key];
  const values = patient[seriesKey] || [];
  const base = patient[baseKey];
  const chart = trendGeometry(values, 460, 86, base);
  const date = new Date(`${state.date}T12:00:00Z`);
  const days = Array.from({length:7}, (_,i) => {
    const day = new Date(date);
    day.setUTCDate(day.getUTCDate() + i - 6);
    return formatDate(day.toISOString().slice(0,10),true);
  });
  const switches = Object.entries(signalSpec).map(([code, [,short]]) =>
    `<button type="button" data-trend="${code}" aria-pressed="${key === code}">${short}</button>`).join('');
  const rangeLabels = chart ? (chart.high === chart.low ? [chart.low] : [chart.high,(chart.high+chart.low)/2,chart.low]) : [];
  return `<figure class="signal-plate"><figcaption><strong>${label}</strong><span class="signal-switch" aria-label="Signal">${switches}</span></figcaption>
    <div class="signal-chart">
      <div class="chart-reading"><small>Report day</small><strong>${number(patient[todayKey],1)}<em>${unit}</em></strong>
        <span class="baseline-swatch">21-day baseline</span><b>${number(base,1)} ${unit}</b></div>
      <div class="chart-plot">${chart ? `<div class="plot-field"><div class="axis-labels">${rangeLabels.map(v => `<span>${number(v,1)}</span>`).join('')}</div>
        <svg viewBox="0 0 460 86" preserveAspectRatio="none" role="img" aria-label="${label} in ${unit}, ${chart.count} recorded days">
        <path d="M0 5H460 M0 43H460 M0 81H460" stroke="#8ca0a6" stroke-opacity=".32" stroke-dasharray="1 4" fill="none"/>
        ${chart.baselineY == null ? '' : `<path d="M0 ${chart.baselineY}H460" stroke="#afbdc1" stroke-dasharray="5 5"/>`}
        ${plot(chart.groups,2.7,'#d4e7dc')}</svg></div>` : '<p class="no-readings">No readings in this window.</p>'}
        <div class="plot-dates">${days.map(d => `<span>${d}</span>`).join('')}</div></div>
    </div><details class="reading-data"><summary>Daily values <span class="trend-footer">${chart?.count ?? 0}/7 days recorded</span></summary>
      <table><caption>${label} (${unit})</caption><thead><tr>${days.map(d=>`<th>${d}</th>`).join('')}</tr></thead>
      <tbody><tr>${days.map((_,i)=>`<td>${number(values[i],1)}</td>`).join('')}</tr></tbody></table></details></figure>`;
}

function renderInspector(patient) {
  const inspector = $('#inspector');
  if (!patient) {
    inspector.innerHTML = '<div class="panel-head"><h2>Patient overview</h2></div><p class="notice">Select a patient to review their details.</p>';
    return;
  }
  const queue = state.queue.get(patient.patient_id);
  const tag = patient.tags?.[0] ?? providerName(patient.provider);
  const checkIn = queue?.patient_daily_inputs;
  const symptoms = checkIn?.symptoms ?? patient.symptoms ?? [];
  const lifestyle = checkIn?.lifestyle_tags ?? patient.lifestyle_tags ?? [];
  const note = checkIn?.note ?? patient.checkin_note;
  const tone = toneFor(patient.tier);
  const outreach = patient.call_status === 'COMPLETED' ? `${icon('check')} Call logged` :
    patient.call_status === 'PENDING_OUTREACH' && ['ACTION_REQUIRED', 'WATCH_LIST'].includes(patient.tier) ? `${icon('clock')} Outreach pending` : '';
  const headline = queue?.triage.headline_summary
    ?? (patient.tier === 'MISSING_SYNC' ? 'No wearable summary for this report date.' : patient.headline_summary);
  const pending = state.rows.filter(isPending);
  const pendingHere = pending.filter(p => !state.mine || p.assigned_clinician_id === state.config.clinician_id);
  const current = pendingHere.findIndex(p => p.patient_id === patient.patient_id);
  const next = pendingHere.length ? pendingHere[(current + 1) % pendingHere.length] : null;
  inspector.innerHTML = `<div class="folio-top panel-head"><h2 class="panel-head-label">Patient brief</h2>
      <button class="back-queue" data-action="back-queue">Back to queue</button>
      ${next && next.patient_id !== patient.patient_id && state.view === 'digest' ? `<button data-review="${escapeHtml(next.patient_id)}" class="next-review">Next pending ${icon('chevron-right')}</button>` : ''}
    </div><div class="inspector-body">
      <div class="case-identity"><div><h2>${escapeHtml(patient.full_name)}</h2>
      <p>${number(patient.age)} years <span>·</span> ${escapeHtml(tag)}</p></div>
      <div class="patient-score">${scoreMarkup(patient)}<small>Priority score</small></div></div>
      <div class="case-meta"><span><small>Patient ID</small>${escapeHtml(patient.patient_id)}</span><span><small>Assigned clinician</small>${escapeHtml(physicianLabel(patient))}</span>
      <span><small>Review status</small>${tierBadge(patient.tier)}</span></div>
      <div class="case-finding ${tone}"><strong>${isFlagged(patient) ? 'Reason for review' : 'Triage note'}</strong><p>${escapeHtml(headline?.replace(/^ACUTE GUARDRAIL: /, '') ?? 'No triage note recorded.')}</p></div>
      ${trendCard(patient)}
      <div class="case-actions"><button class="button action" data-action="log-call">${icon('phone')}Log call</button>
        <button class="button" data-action="summary">${icon('sparkle')}Summary</button>
        <button class="button" data-action="ledger">${icon('ledger')}Ledger</button>
        <button class="button" data-action="monitoring-plan">Monitoring plan</button>
        <button class="button" data-action="spot-measurements">Spot measurements</button>
        ${outreach ? `<span class="outreach">${outreach}</span>` : ''}</div>
      ${patient.latest_attempt ? `<section class="attempt-note"><h3>Last unsuccessful attempt</h3>
        <p>${escapeHtml(lastAttemptText(patient))}</p>
        <p><b>${patient.call_status === 'COMPLETED' ? 'Plan at time of attempt' : 'Next step'}</b> ${escapeHtml(patient.latest_attempt.next_step)}</p></section>` : ''}
      <div class="case-support"><section>
      <div class="section-title"><h3>Wearable signals</h3><span>vs. 21-day baseline</span></div>
      <table class="signals-table" aria-label="Wearable signals compared with 21-day baseline">
        <thead><tr><th scope="col">Signal</th><th scope="col">Today</th><th scope="col">Baseline</th></tr></thead><tbody>
        ${metric('Resting HR', 'bpm', patient.rhr_bpm, patient.rhr_mean)}
        ${metric('HRV', 'ms', patient.hrv_rmssd_ms, patient.hrv_mean)}
        ${metric('Resp. rate', 'brpm', patient.resp_rate_brpm, patient.resp_mean)}
        ${metric('Oxygen saturation', '%', patient.spo2_mean_pct, patient.spo2_mean)}
      </tbody></table>
      </section><section><div class="section-title"><h3>Patient check-in</h3><span>${formatDate(state.date, true)}</span></div>
      <div class="checkin">
      ${symptoms.length || lifestyle.length ? `<div class="chips">${[...symptoms, ...lifestyle].map((item) => `<span class="chip">${escapeHtml(item.replaceAll('_', ' '))}</span>`).join('')}</div>` : ''}
      ${note ? `<q>${escapeHtml(note)}</q>` : !symptoms.length && !lifestyle.length ? (patient.checkin_received ? 'Check-in received. No symptoms, lifestyle tags, or note reported.' : 'No check-in received for this date.') : ''}
      </div></section></div>
    </div>`;
}

function cohortControls() {
  const { query, filters } = state.cohort;
  const sources = [...new Set(state.rows.map((patient) => patient.provider).filter(Boolean))].sort();
  return `<section class="panel filters" aria-labelledby="cohort-search-title">
    <h2 id="cohort-search-title">Find a cohort</h2>
    <p>Use a search phrase, structured filters, or both.</p>
    <form id="cohort-form">
      <div class="nl-field">
        <label class="search-field">${icon('search')}<input name="query" type="search" aria-label="Search phrase" placeholder="Flagged patients with 3+ days of drift" value="${escapeHtml(query)}"></label>
        <button class="button action" type="submit">Search</button>
        <button class="button" type="button" data-action="reset-cohort">Reset</button>
      </div>
      ${state.config.bedrock_configured ? '' : '<p class="mode-note">Local search supports priority, age, drift days, outreach, alcohol tags, and billing.</p>'}
      <div class="filter-fields">
        <label class="field">Priority<select name="tier"><option value="">Any priority</option>${Object.entries(tiers).map(([key, value]) =>
          `<option value="${key}" ${filters.tiers?.includes(key) ? 'selected' : ''}>${value[0]}</option>`).join('')}</select></label>
        <label class="field">Wearable source<select name="provider"><option value="">Any source</option>${sources.map((provider) =>
          `<option value="${escapeHtml(provider)}" ${filters.providers?.includes(provider) ? 'selected' : ''}>${escapeHtml(providerName(provider))}</option>`).join('')}</select></label>
        <label class="field">Minimum score<input name="min-score" type="number" min="0" max="100" placeholder="Any score" value="${escapeHtml(filters.min_priority_score)}"></label>
        <label class="field">Reported symptom<input name="symptom" placeholder="Any symptom" value="${escapeHtml(filters.must_have_symptom)}"></label>
      </div>
    </form>
    <p id="cohort-status" class="status-message" role="status"></p>
  </section>`;
}

function appliedFilters() {
  const labels = {
    tiers: 'Priority', providers: 'Source', min_priority_score: 'Min. score', min_streak_days: 'Min. drift days',
    min_age: 'Min. age', max_age: 'Max. age', call_status: 'Outreach', must_have_symptom: 'Symptom',
    exclude_lifestyle_tag: 'Excluded lifestyle tag', min_rpm_call_mins: 'Min. RPM minutes', max_rpm_call_mins: 'Max. RPM minutes',
    cohort_tag: 'Cohort', min_rhr_bpm: 'Min. resting HR', max_hrv_rmssd_ms: 'Max. HRV',
    min_resp_rate_brpm: 'Min. respiratory rate', max_spo2_pct: 'Max. SpO₂', min_rpm_tx_days_30d: 'Min. transmission days',
  };
  return Object.entries(state.cohort.applied).filter(([field]) => Object.hasOwn(labels, field))
    .map(([field, value]) => {
      if (field === 'tiers') value = value.map((tier) => tiers[tier]?.[0] ?? tier);
      if (field === 'providers') value = value.map(providerName);
      if (field === 'call_status') value = value.replaceAll('_', ' ').toLowerCase();
      return `<span class="chip">${labels[field]} · ${escapeHtml(Array.isArray(value) ? value.join(', ') : value)}</span>`;
    }).join('');
}

function render() {
  if (state.view === 'digest') {
    const pending = state.rows.filter(isPending).length;
    const gaps = state.rows.filter(hasDataGap).length;
    $('#page-description').textContent = `${state.rows.length} monitored patients · ${pending} pending outreach · ${gaps} with data gaps`;
  }
  if (state.view === 'impact') {
    renderImpact();
    return;
  }
  if (state.view === 'agent') {
    renderClinicalAgent();
    return;
  }
  const isDigest = state.view === 'digest';
  const isCohort = state.view === 'cohort';
  const isRpm = state.view === 'rpm';
  const [, , , title, subtitle] = views[state.view];
  const filterChips = isCohort ? appliedFilters() : '';
  if (isDigest) {
    const expanded = !matchMedia('(max-width: 740px)').matches;
    view.innerHTML = `<div class="rounds-desk"><details class="patient-index" ${expanded ? 'open' : ''}><summary><span id="queue-title">Patient worklist</span><span class="index-total">${state.rows.length} patients ${icon('chevron-down')}</span></summary>
      <div class="index-filters">${searchField()}${queueTabs()}</div>
      <div class="index-scroll"><table class="index-table" aria-label="Patient worklist in priority order"><tbody id="patient-rows"></tbody></table></div>
      <div class="table-foot"><span id="row-count" aria-live="polite"></span><span>By priority</span></div></details>
      <article id="inspector" class="case-folio" aria-label="Patient brief"></article></div>`;
    updateTables();
    return;
  }
  const columns = isRpm
    ? '<th scope="col">Tx days</th><th scope="col">Call time</th><th scope="col">Device CPT</th><th scope="col">Care CPT</th>'
    : '<th scope="col">Priority</th><th scope="col">Score</th>';
  view.innerHTML = `
    ${isCohort ? cohortControls() : ''}
    <div class="workspace-grid">
      <section class="panel" aria-labelledby="queue-title">
        <div class="panel-head"><div><h2 id="queue-title">${title}</h2><p>${subtitle}</p></div>${searchField()}</div>
        ${isCohort ? `<div id="applied-filters" class="applied-filters" ${filterChips ? '' : 'hidden'}>${filterChips}</div>` : ''}
        <div class="table-wrap">
          <table aria-labelledby="queue-title">
            <thead><tr><th scope="col">Patient</th>${columns}<th scope="col" aria-label="Details"></th></tr></thead>
            <tbody id="patient-rows"></tbody>
          </table>
        </div>
        <div class="table-foot"><span id="row-count" aria-live="polite"></span><span>${formatDate(state.date, true)}</span></div>
      </section>
      <aside class="panel inspector" id="inspector" aria-label="Patient overview"></aside>
    </div>`;
  updateTables();
}

function renderClinicalAgent() {
  const agent = state.config.clinical_agent;
  const configured = agent?.configured;
  const badge = agent?.mode === 'bedrock_converse' ? 'Amazon Bedrock · Direct model'
    : configured ? 'Amazon Bedrock · Managed agent' : 'Local preview';
  view.innerHTML = `
    <section class="panel agent-panel" aria-labelledby="assistant-heading">
      <div class="panel-head">
        <div><h2 id="assistant-heading">Review the day with Herald Health</h2>
          <p>Patient records, personal baselines, and daily check-ins.</p></div>
        <span class="badge ${configured ? 'green' : 'slate'}">${badge}</span>
      </div>
      <div class="agent-body">
        <p class="status-message">${configured
          ? 'Questions use the selected clinic and report date. AWS connection errors appear here.'
          : 'AWS setup is pending. Try a sample question using the local preview.'}</p>
        <div class="agent-suggestions" aria-label="Sample questions">
          <button class="button" data-agent-question="Which patients are action required?">Action required</button>
          ${state.rows[0] ? `<button class="button" data-agent-question="Summarize ${escapeHtml(state.rows[0].full_name)}">Review ${escapeHtml(state.rows[0].full_name)}</button>` : ''}
          <button class="button" data-agent-question="Show the watch list">Watch list</button>
        </div>
        <form id="agent-form" class="dialog-form">
          <label class="field" for="agent-question">Your question</label>
          <textarea id="agent-question" name="question" rows="3" maxlength="2000" required placeholder="Which patients need outreach today?"></textarea>
          <div class="agent-submit"><span class="status-message">${formatDate(state.date)} · ${escapeHtml(state.config.clinic_name)}</span>
            <button class="button action" type="submit">${icon('sparkle')}Ask Herald Health</button></div>
        </form>
        <div id="agent-answer" aria-live="polite"></div>
      </div>
    </section>`;
}

async function askClinicalAgent(form) {
  agentRequest?.abort();
  const controller = new AbortController();
  agentRequest = controller;
  const button = form.querySelector('[type="submit"]');
  const output = $('#agent-answer');
  const question = new FormData(form).get('question').trim();
  if (!question) return;
  button.disabled = true;
  output.innerHTML = loading('Reviewing the selected records…');
  try {
    const result = await request(url('agent/chat'), {
      method: 'POST', signal: controller.signal,
      body: { ...clinicParams(), question },
    });
    if (controller.signal.aborted) return;
    output.innerHTML = `<div class="section-title"><h3>${result.mode === 'local' ? 'Local preview response' : 'Amazon Bedrock response'}</h3></div>
      <div class="summary-text">${escapeHtml(result.answer)}</div>`;
  } catch (error) {
    if (!controller.signal.aborted) output.innerHTML = `<p class="status-message error" role="alert">${escapeHtml(error.message)}</p>`;
  } finally {
    button.disabled = false;
  }
}

async function loadCohort() {
  cohortRequest?.abort();
  const controller = new AbortController();
  cohortRequest = controller;
  const body = cohortBody(state.cohort.filters, state.cohort.query);
  const setStatus = (message, error = false) => {
    const node = $('#cohort-status');
    if (node) {
      node.textContent = message;
      node.classList.toggle('error', error);
    }
  };
  setStatus('Searching…');
  try {
    const result = await request(url('doctor/cohort-search'), { method: 'POST', body, signal: controller.signal });
    if (controller.signal.aborted) return;
    state.cohort.rows = result.patients;
    state.cohort.applied = result.applied_filters;
    state.cohort.ready = true;
    if (state.view === 'cohort') {
      const applied = $('#applied-filters');
      applied.innerHTML = appliedFilters();
      applied.hidden = !applied.innerHTML;
      setStatus('');
      updateTables();
    }
  } catch (error) {
    if (controller.signal.aborted) return;
    state.cohort.ready = false;
    state.cohort.rows = [];
    state.cohort.applied = {};
    if (state.view === 'cohort') {
      $('#applied-filters').hidden = true;
      updateTables();
      $('#patient-rows .table-empty').textContent = 'Cohort results unavailable.';
      setStatus(`Search failed. ${error.message}`, true);
    }
  }
}

function openDialog(kicker, title, content, wide = false) {
  dialogRequest?.abort();
  dialogRequest = new AbortController();
  dialog.classList.toggle('wide', wide);
  $('#dialog-kicker').textContent = kicker;
  $('#dialog-title').textContent = title;
  dialogBody.innerHTML = content;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  return dialogRequest;
}

function loading(label) {
  return `<div class="notice" role="status"><span class="spinner" aria-hidden="true"></span>${label}</div>`;
}

function dialogError(error) {
  dialogBody.innerHTML = `<p class="status-message error" role="alert">${escapeHtml(error.message)}</p>`;
}

function selectPatient(id, focus) {
  if (!displayRows().some((patient) => patient.patient_id === id)) return;
  state.trend = 'auto';
  state.selected = id;
  if (matchMedia('(max-width:740px)').matches && $('.patient-index')) $('.patient-index').open = false;
  updateTables();
  if (focus) {
    const selected = $('.selected .patient-link');
    selected?.focus({ preventScroll: true });
  }
  if (matchMedia('(max-width: 790px)').matches) {
    $('#inspector').scrollIntoView({ block: 'start' });
    $('#inspector .back-queue')?.focus({ preventScroll: true });
  }
}

async function openLedger(patient) {
  const controller = openDialog('Daily ledger', patient.full_name, `
    <div class="ledger-head">
      <p id="ledger-count" class="status-message" role="status"></p>
      <label class="field">History window<select id="ledger-window"><option value="7">7 days</option>
        <option value="14">14 days</option><option value="30" selected>30 days</option>
        <option value="90">90 days</option><option value="365">365 days</option></select></label>
    </div>
    <div id="ledger-data"></div>`, true);
  const data = $('#ledger-data');
  const count = $('#ledger-count');
  const endDate = state.date;
  let loadId = 0;

  async function load(days) {
    const id = ++loadId;
    count.textContent = '';
    data.innerHTML = loading('Loading daily history…');
    try {
      const result = await request(url(`doctor/patients/${encodeURIComponent(patient.patient_id)}/daily-ledger`, {
        days, end_date: endDate,
      }), { signal: controller.signal });
      if (controller.signal.aborted || id !== loadId) return;
      count.textContent = `${result.total_logged_days} recorded days through ${formatDate(endDate)}`;
      data.innerHTML = `<div class="table-wrap"><table class="ledger-table" aria-label="Daily ledger">
        <thead><tr><th>Date</th><th>Priority</th><th>Resting HR</th><th>HRV</th><th>Resp. rate</th><th>SpO₂</th><th>Check-in</th></tr></thead>
        <tbody>${result.daily_ledger.map(ledgerRow).join('') ||
          '<tr><td colspan="7" class="table-empty">No entries in this window.</td></tr>'}</tbody>
      </table></div>`;
    } catch (error) {
      if (!controller.signal.aborted && id === loadId) {
        data.innerHTML = `<p class="status-message error" role="alert">${escapeHtml(error.message)}</p>`;
      }
    }
  }

  $('#ledger-window').addEventListener('change', (event) => load(event.target.value));
  await load(30);
}

function ledgerRow(entry) {
  const source = entry.wearable_inputs;
  const checkIn = entry.patient_subjective_inputs;
  const unitValue = (value, unit) => value == null ? '—' : `${number(value, 1)} ${unit}`;
  const details = checkIn ? `<details><summary>${escapeHtml(checkIn.symptoms?.join(', ') || 'View check-in')}</summary>
    <p>Energy ${number(checkIn.energy_rating)}/5 · Soreness ${number(checkIn.soreness_rating)}/5 · Stress ${number(checkIn.stress_rating)}/5</p>
    ${checkIn.lifestyle_tags?.length ? `<p>${escapeHtml(checkIn.lifestyle_tags.join(', '))}</p>` : ''}
    ${checkIn.note ? `<p>${escapeHtml(checkIn.note)}</p>` : ''}</details>` : '—';
  const observations = entry.source_readings || [];
  const provenance = observations.length ? `<details><summary>Device sources (${observations.length})</summary>
    ${observations.map(row => {
      const metrics = row.measurements;
      const origin = metrics.source?.source || metrics.source?.device;
      const method = metrics.hrv_rmssd_ms != null ? 'RMSSD ' + unitValue(metrics.hrv_rmssd_ms, 'ms') : '';
      const sdnn = metrics.hrv_sdnn_ms != null ? 'SDNN ' + unitValue(metrics.hrv_sdnn_ms, 'ms') : '';
      return `<p><strong>${escapeHtml(row.provider)}</strong> · ${row.selected_for_rounds ? 'Used in rounds' : 'Additional source'}<br>
        ${origin ? escapeHtml(origin) + ' · ' : ''}RHR ${unitValue(metrics.rhr_bpm, 'bpm')} · Wear ${unitValue(metrics.wear_time_hours, 'h')}
        ${[method, sdnn].filter(Boolean).map(value => ' · ' + value).join('')}</p>`;
    }).join('')}</details>` : '';
  return `<tr><td>${entry.date}${provenance}</td><td>${tierBadge(entry.triage.tier)} ${scoreMarkup(entry.triage)}</td>
    <td>${unitValue(source?.rhr_bpm, 'bpm')}</td><td>${unitValue(source?.hrv_rmssd_ms, 'ms')}</td>
    <td>${unitValue(source?.resp_rate_brpm, 'brpm')}</td><td>${unitValue(source?.spo2_mean_pct, '%')}</td><td>${details}</td></tr>`;
}

async function openSummary(patient) {
  const controller = openDialog('Clinical summary', patient.full_name, `
    <form id="summary-form" class="ledger-head">
      <label class="field">Summary format<select name="style"><option value="">My preference</option><option value="soap">SOAP</option><option value="bullets">Brief bullets</option></select></label>
      <button class="button" type="submit">${icon('refresh')}Regenerate</button>
    </form>
    <p class="status-message">Based on the record for ${formatDate(state.date)}.</p>
    <div id="summary-data"></div>`);
  const summaryForm = $('#summary-form');
  const output = $('#summary-data');
  const params = { ...clinicParams(), clinician_id: state.config.clinician_id };

  async function load(refresh = false) {
    const submit = summaryForm.querySelector('button');
    const style = new FormData(summaryForm).get('style');
    submit.disabled = true;
    output.innerHTML = loading('Preparing summary…');
    try {
      const result = await request(url(`agent/summarize-patient/${encodeURIComponent(patient.patient_id)}`, {
        ...params, style_override: style || null, force_refresh: refresh,
      }), { method: 'POST', signal: controller.signal });
      if (controller.signal.aborted) return;
      const markdown = escapeHtml(result.summary_markdown).split('**').map((text, index) =>
        index % 2 === 1 ? `<strong>${text}</strong>` : text).join('');
      output.innerHTML = `<div class="summary-text">${markdown}</div>`;
    } catch (error) {
      if (!controller.signal.aborted) output.innerHTML = `<p class="status-message error" role="alert">${escapeHtml(error.message)}</p>`;
    } finally {
      submit.disabled = false;
    }
  }

  summaryForm.addEventListener('submit', (event) => {
    event.preventDefault();
    load(true);
  });
  await load();
}

function lastAttemptText(patient) {
  const attempt = patient.latest_attempt;
  if (!attempt) return '';
  const timestamp = new Intl.DateTimeFormat('en-US', {
    month:'short', day:'numeric', hour:'numeric', minute:'2-digit', timeZone:'UTC',
  }).format(new Date(attempt.attempted_at));
  const outcome = attempt.outcome === 'VOICEMAIL' ? 'Left voicemail' : 'No answer';
  return `${outcome} · ${timestamp} UTC · ${physicianLabel({assigned_clinician_id:attempt.clinician_id})}`;
}

function openHandoff() {
  const groups = [
    ['Pending outreach', state.rows.filter(isPending)],
    ['Completed flagged outreach', state.rows.filter(p => isFlagged(p) && p.call_status === 'COMPLETED')],
    ['Data gaps', state.rows.filter(hasDataGap)],
  ];
  const reason = p => p.tier === 'MISSING_SYNC' ? 'No wearable summary for this date.' : p.headline_summary;
  const followUp = p => isPending(p) && p.latest_attempt
    ? `${lastAttemptText(p)}. Next step: ${p.latest_attempt.next_step}` : '';
  const text = [state.config.clinic_name, formatDate(state.date), ...groups.flatMap(([label, rows]) =>
    [label, ...(rows.length ? rows.map(p => `${p.full_name} (${p.patient_id}) · ${physicianLabel(p)} · ${tiers[p.tier]?.[0] ?? p.tier} · ${reason(p)}${followUp(p) ? `\n  ${followUp(p)}` : ''}`) : ['None'])])].join('\n');
  openDialog(formatDate(state.date), 'Shift handoff', `
    <p class="handoff-clinic">${escapeHtml(state.config.clinic_name)}</p>
    ${groups.map(([label, rows]) => `<section class="handoff-group"><h3>${label}<span>${rows.length}</span></h3>
      ${rows.length ? rows.map(p => `<button type="button" class="handoff-row" data-handoff-id="${escapeHtml(p.patient_id)}">
        <span><strong>${escapeHtml(p.full_name)}</strong><small>${escapeHtml(reason(p))}</small><small>ID ${escapeHtml(p.patient_id)} · Owner ${escapeHtml(physicianLabel(p))}</small>
        ${followUp(p) ? `<small class="handoff-next">${escapeHtml(followUp(p))}</small>` : ''}</span>${icon('chevron-right')}</button>`).join('') : '<p>None for this date.</p>'}</section>`).join('')}
    <div class="dialog-actions"><button class="button" type="button" id="print-handoff">Print handoff</button><button class="button action" type="button" id="copy-handoff">${icon('copy')}Copy handoff</button></div>
    <div id="handoff-copy-result" role="status"></div>`);
  for (const button of dialogBody.querySelectorAll('[data-handoff-id]')) {
    button.addEventListener('click', () => {
      dialog.close();
      state.filter = 'all';
      state.name = '';
      state.mine = false;
      state.selected = button.dataset.handoffId;
      state.trend = 'auto';
      render();
      $('#inspector').scrollIntoView({block:'nearest'});
      $('#inspector [data-action="log-call"]').focus({preventScroll:true});
    });
  }
  $('#print-handoff').addEventListener('click', () => window.print());
  $('#copy-handoff').addEventListener('click', async () => {
    const output = $('#handoff-copy-result');
    try {
      await navigator.clipboard.writeText(text);
      output.textContent = 'Handoff copied.';
    } catch {
      output.innerHTML = '<label class="field">Select and copy this handoff<textarea rows="6" readonly></textarea></label>';
      const field = output.querySelector('textarea');
      field.value = text;
      field.select();
    }
  });
}

function openCallLog(patient) {
  const date = state.date;
  const phone = /^\+[1-9]\d{6,14}$/.test(patient.phone_e164) ? patient.phone_e164 : null;
  openDialog('Outreach', `Log a call`, `
    <form id="call-form" class="dialog-form">
      <div><strong>${escapeHtml(patient.full_name)}</strong><p class="status-message">ID ${escapeHtml(patient.patient_id)}</p><p class="status-message">Report date ${formatDate(date)}${phone ?
        ` · <a class="phone-link" href="tel:${phone}">${phone}</a>` : ''}</p></div>
      <label class="field">Call outcome<select required name="outcome">
        <option value="">Choose an outcome</option><option value="REACHED">Reached patient</option>
        <option value="NO_ANSWER">No answer</option><option value="VOICEMAIL">Left voicemail</option></select></label>
      <fieldset class="outcome-fields" data-connected hidden disabled>
        <p class="status-message">A completed conversation closes the report day's outreach task and adds the time entered to the call date.</p>
        <div class="duration-fields">
          <label class="field">Minutes<input type="number" name="minutes" min="0" placeholder="0"></label>
          <label class="field">Seconds<input type="number" name="seconds" min="0" max="59" placeholder="0"></label>
        </div>
        <label class="field">Clinical notes<textarea name="notes" rows="3" maxlength="1000" placeholder="Optional"></textarea></label>
      </fieldset>
      <fieldset class="outcome-fields" data-attempt hidden disabled>
        <p class="status-message">This attempt adds zero interactive minutes. Any open outreach task stays pending.</p>
        <label class="field">Next step for the care team<textarea name="next_step" rows="2" maxlength="500" required></textarea></label>
      </fieldset>
      <p class="status-message" data-form-status role="status"></p>
      <div class="dialog-actions"><button class="button" type="button" data-action="close-dialog">Cancel</button>
      <button class="button action" type="submit">${icon('check')}Save call</button></div>
    </form>`);
  const form = $('#call-form');
  const attemptId = crypto.randomUUID();
  const select = form.elements.outcome;
  const submit = form.querySelector('[type="submit"]');
  select.addEventListener('change', () => {
    const connected = select.value === 'REACHED';
    const attempt = Boolean(select.value) && !connected;
    for (const [selector, visible] of [['[data-connected]', connected], ['[data-attempt]', attempt]]) {
      const group = form.querySelector(selector);
      group.hidden = group.disabled = !visible;
    }
    submit.textContent = attempt ? 'Save attempt' : 'Save call';
    form.querySelector('[data-form-status]').textContent = '';
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const outcome = data.get('outcome');
    if (outcome !== 'REACHED') {
      const nextStep = data.get('next_step').trim();
      if (!nextStep) {
        form.querySelector('[data-form-status]').textContent = 'Enter a follow-up instruction.';
        form.elements.next_step.focus();
        return;
      }
      submitDialog(form, 'Saving attempt…', async () => {
        await request(url('outreach/attempts'), {method:'POST', body:{
          attempt_id:attemptId, clinic_id:state.config.clinic_id, patient_id:patient.patient_id,
          clinician_id:state.config.clinician_id, summary_date:date, outcome, next_step:nextStep,
        }});
        if (dialog.contains(form)) dialog.close();
        toast('Outreach attempt saved.');
        await loadDashboard({silent:true});
      });
      return;
    }
    const duration = Number(data.get('minutes')) * 60 + Number(data.get('seconds'));
    if (duration < 1) {
      const status = form.querySelector('[data-form-status]');
      status.textContent = 'Enter a duration of at least one second.';
      status.classList.add('error');
      return;
    }
    submitDialog(form, 'Saving call…', async () => {
      await request(url('calls/log'), {
        method: 'POST',
        body: {
          patient_id: patient.patient_id, clinician_id: state.config.clinician_id, summary_date: date,
          duration_seconds: duration, clinical_notes: data.get('notes').trim() || null,
        },
      });
      if (dialog.contains(form)) dialog.close();
      toast('Call saved.');
      await loadDashboard({ silent: true });
    });
  });
}

function preferencesUrl() {
  return url(`doctor/preferences/${encodeURIComponent(state.config.clinician_id)}`, { clinic_id: state.config.clinic_id });
}

function checkboxes(selected, legend) {
  const columns = Object.entries(state.config.export_columns);
  return `<fieldset class="column-fieldset"><legend>${legend}</legend><div class="checkbox-grid">${columns.map(([key, label]) =>
    `<label><input type="checkbox" name="columns" value="${key}" ${!selected || selected.includes(key) ? 'checked' : ''}>${escapeHtml(label)}</label>`).join('')}</div></fieldset>`;
}

async function openPreferences() {
  const controller = openDialog('Workspace settings', 'Preferences', loading('Loading preferences…'));
  try {
    const pref = await request(preferencesUrl(), { signal: controller.signal });
    if (controller.signal.aborted) return;
    dialogBody.innerHTML = `<form id="preferences-form" class="dialog-form">
      <label class="field">Preferred summary format<select name="style">
        <option value="soap" ${pref.preferred_summary_style === 'soap' ? 'selected' : ''}>SOAP</option>
        <option value="bullets" ${pref.preferred_summary_style === 'bullets' ? 'selected' : ''}>Brief bullets</option>
      </select></label>
      ${checkboxes(pref.export_columns, 'Default export columns')}
      <p class="status-message" data-form-status role="status"></p>
      <div class="dialog-actions"><button class="button" type="button" data-action="close-dialog">Cancel</button>
      <button class="button action" type="submit">Save preferences</button></div>
      </form>`;
    $('#preferences-form').addEventListener('submit', (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      submitDialog(form, 'Saving preferences…', async () => {
        const columns = data.getAll('columns');
        if (!columns.length) throw new Error('Select at least one export column.');
        await request(preferencesUrl(), {
          method: 'PUT',
          body: { clinic_id: state.config.clinic_id, preferred_summary_style: data.get('style'), export_columns: columns },
        });
        if (dialog.contains(form)) dialog.close();
        toast('Preferences saved.');
      });
    });
  } catch (error) {
    if (!controller.signal.aborted) dialogError(error);
  }
}

async function openExport() {
  const rows = displayRows();
  if (!rows.length) {
    toast('There are no patients to export in this view.');
    return;
  }
  const filters = state.view === 'cohort' ? state.cohort.applied : {};
  const body = { ...cohortBody(filters), patient_ids: rows.map((patient) => patient.patient_id) };
  const controller = openDialog('Cohort export', 'Download patient data', loading('Loading export options…'));
  try {
    const pref = await request(preferencesUrl(), { signal: controller.signal });
    if (controller.signal.aborted) return;
    dialogBody.innerHTML = `<form id="export-form" class="dialog-form">
      <p class="status-message">${rows.length} ${rows.length === 1 ? 'patient' : 'patients'} shown for ${formatDate(body.target_date)}.</p>
      <label class="field">File format<select name="format"><option value="csv">CSV</option><option value="xlsx">Excel (.xlsx)</option></select></label>
      ${checkboxes(pref.export_columns, 'Columns to include')}
      <p class="status-message" data-form-status role="status"></p>
      <div class="dialog-actions"><button class="button" type="button" data-action="close-dialog">Cancel</button>
      <button class="button action" type="submit">${icon('download')}Download</button></div></form>`;
    $('#export-form').addEventListener('submit', (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      submitDialog(form, 'Preparing download…', async () => {
        const columns = data.getAll('columns');
        if (!columns.length) throw new Error('Select at least one export column.');
        const format = data.get('format');
        const response = await request(url('doctor/cohort-search', { export_format: format }), {
          method: 'POST', body: { ...body, custom_columns: columns }, file: true, signal: controller.signal,
        });
        const download = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.download = `herald_health_${body.target_date}.${format}`;
        link.href = download;
        link.click();
        setTimeout(() => URL.revokeObjectURL(download), 1000);
        if (dialog.contains(form)) dialog.close();
        toast('Export downloaded.');
      });
    });
  } catch (error) {
    if (!controller.signal.aborted) dialogError(error);
  }
}

async function submitDialog(form, message, save) {
  const submit = form.querySelector('[type="submit"]');
  if (submit.disabled) return;
  const status = form.querySelector('[data-form-status]');
  submit.disabled = true;
  status.textContent = message;
  status.classList.remove('error');
  try {
    await save();
  } catch (error) {
    if (error.name !== 'AbortError') {
      status.textContent = error.message;
      status.classList.add('error');
    }
  } finally {
    submit.disabled = false;
  }
}

dialog.addEventListener('close', () => {
  if (!dialog.open) dialogRequest?.abort();
});
dialog.addEventListener('click', (event) => {
  if (event.target === dialog) {
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
  }
});

document.addEventListener('click', (event) => {
  const activity = event.target.closest('[data-activity]');
  if (activity) {
    state.activity = activity.dataset.activity;
    const panel = activity.closest('.coverage');
    panel.outerHTML = activityPanel(state.digest.weekly_activity, state.rows.length, state.activity, formatDate);
    document.querySelector(`[data-activity="${state.activity}"]`).focus({preventScroll:true});
    return;
  }
  const review = event.target.closest('[data-review]');
  if (review) {
    state.name = '';
    state.filter = 'outreach';
    state.trend = 'auto';
    state.selected = review.dataset.review;
    render();
    const brief = $('#inspector');
    brief.scrollIntoView({block:'start'});
    brief.querySelector('[data-action="log-call"]').focus({preventScroll:true});
    return;
  }
  const suggestion = event.target.closest('[data-agent-question]');
  if (suggestion) {
    $('#agent-question').value = suggestion.dataset.agentQuestion;
    $('#agent-question').focus();
    return;
  }
  const trend = event.target.closest('[data-trend]');
  if (trend) {
    state.trend = trend.dataset.trend;
    const patient = displayRows().find(entry => entry.patient_id === state.selected);
    if (patient) {
      renderInspector(patient);
      document.querySelector(`[data-trend="${state.trend}"]`).focus({preventScroll:true});
    }
    return;
  }
  const filter = event.target.closest('[data-filter]');
  if (filter) {
    state.filter = filter.dataset.filter;
    if ($('.tier-select')) $('.tier-select').value = Object.hasOwn(tiers, state.filter) ? state.filter : 'all';
    for (const button of document.querySelectorAll('[data-filter]')) {
      button.setAttribute('aria-pressed', String(button.dataset.filter === state.filter));
    }
    updateTables();
    return;
  }
  const button = event.target.closest('[data-action]');
  const row = event.target.closest('tr[data-patient]');
  if (row) {
    selectPatient(row.dataset.patient, event.detail === 0);
    return;
  }
  if (!button) return;
  const action = button.dataset.action;
  if (action === 'close-dialog') {
    dialog.close();
    return;
  }
  if (action === 'refresh') {
    if (state.config) loadDashboard();
    else start();
    return;
  }
  if (!state.config) return;
  if (action === 'handoff' && state.digest) openHandoff();
  if (action === 'back-queue') {
    if ($('.patient-index')) $('.patient-index').open = true;
    $('.selected .patient-link')?.focus();
  }
  if (action === 'mobile-menu') {
    const links = Array.from(document.querySelectorAll('.workspace-nav [data-view]'), link =>
      `<a href="${link.hash}" ${state.view === link.dataset.view ? 'aria-current="page"' : ''}>${link.innerHTML}</a>`).join('');
    openDialog(state.config.clinic_name, 'Workspace menu', `<nav class="menu-links" aria-label="Choose a view">${links}</nav>`);
    dialogBody.querySelectorAll('a').forEach(link => link.addEventListener('click', () => dialog.close()));
  }
  if (action === 'preferences') openPreferences();
  if (action === 'export' && state.digest) openExport();
  if (action === 'reset-cohort') {
    state.cohort = { query: '', filters: {}, rows: [], applied: {}, ready: false };
    state.name = '';
    render();
    loadCohort();
  }
  const patient = displayRows().find((entry) => entry.patient_id === state.selected);
  if (!patient) return;
  if (action === 'ledger') openLedger(patient);
  if (action === 'monitoring-plan') showMonitoringPlan(patient, state, { openDialog, dialogBody, request, escapeHtml });
  if (action === 'spot-measurements') showSpotMeasurements(patient, state.date, { openDialog, dialogBody, request, escapeHtml });
  if (action === 'summary') openSummary(patient);
  if (action === 'log-call') openCallLog(patient);
});

view.addEventListener('change', (event) => {
  if (event.target.id === 'my-roster') {
    state.mine = event.target.checked;
    $('.queue-tools').outerHTML = queueTabs();
    $('#my-roster').focus({preventScroll:true});
    updateTables();
    return;
  }
  if (!event.target.matches('.tier-select')) return;
  state.filter = event.target.value;
  for (const tab of view.querySelectorAll('[data-filter]')) {
    tab.setAttribute('aria-pressed', String(tab.dataset.filter === state.filter));
  }
  updateTables();
});

view.addEventListener('input', (event) => {
  if (event.target.closest('#capacity-form')) {
    updateScenario();
    return;
  }
  if (event.target.id !== 'patient-search') return;
  state.name = event.target.value;
  updateTables();
});

view.addEventListener('submit', (event) => {
  if (event.target.id === 'capacity-form') {
    event.preventDefault();
    return;
  }
  if (event.target.id === 'agent-form') {
    event.preventDefault();
    askClinicalAgent(event.target);
    return;
  }
  if (event.target.id !== 'cohort-form') return;
  event.preventDefault();
  const fields = new FormData(event.target);
  const filters = {};
  if (fields.get('tier')) filters.tiers = [fields.get('tier')];
  if (fields.get('provider')) filters.providers = [fields.get('provider')];
  if (fields.get('min-score') !== '') filters.min_priority_score = Number(fields.get('min-score'));
  if (fields.get('symptom').trim()) filters.must_have_symptom = fields.get('symptom').trim();
  state.cohort.query = fields.get('query').trim();
  state.cohort.filters = filters;
  loadCohort();
});

$('#report-date').addEventListener('change', (event) => {
  if (!state.config) return;
  if (!event.target.value) {
    event.target.value = state.date;
    return;
  }
  state.date = event.target.value;
  state.filter = 'all';
  loadDashboard();
});
matchMedia('(max-width:740px)').addEventListener('change', event => {
  if ($('.patient-index')) $('.patient-index').open = !event.matches;
});
window.addEventListener('hashchange', setViewFromHash);
setViewFromHash();
start();
