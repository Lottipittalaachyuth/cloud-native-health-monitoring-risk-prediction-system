const element = (id) => document.getElementById(id);
const services = element('services');
const history = element('history');
const notice = element('notice');
let key = '';
let offset = 0;
let version = 0;
let selected;
let historyVersion = 0;

function node(tag, text, cssClass) {
  const result = document.createElement(tag);
  result.textContent = text;
  if (cssClass) result.className = cssClass;
  return result;
}

async function get(path) {
  const response = await fetch(path, { headers: { Authorization: `Bearer ${key}` }, cache: 'no-store' });
  if (response.status === 401) {
    throw new Error('Dashboard key rejected.');
  }
  if (!response.ok) throw new Error('Unable to load telemetry.');
  return response.json();
}

function card(service) {
  const article = node('article', '', 'panel');
  const top = node('div', '', 'service-head');
  top.append(node('h2', service.service), node('span', service.current_status, `badge ${service.current_status}`));
  article.append(top, node('p', `Last observation ${new Date(service.last_observed).toLocaleString()}`));
  const risk = service.risk;
  if (risk) {
    article.append(node('span', '30-minute model estimate', 'metric-label'),
      node('strong', `${(risk.estimate * 100).toFixed(1)}%`, `risk ${risk.level}`),
      node('p', `${risk.level} risk · simulation-trained baseline`, 'risk-level'));
    if (risk.drivers.length) article.append(node('p', risk.drivers.join(' · ')));
  } else {
    article.append(node('p', 'No estimate. Recent telemetry is insufficient.', 'empty'));
  }
  const button = node('button', 'View telemetry', 'secondary');
  button.addEventListener('click', () => showHistory(service.service));
  article.append(button);
  return article;
}

async function showServices() {
  const current = ++version;
  notice.textContent = 'Loading services…';
  try {
    const rows = await get(`/api/services?offset=${offset}`);
    if (current !== version) return;
    services.replaceChildren(...rows.map(card));
    notice.textContent = rows.length ? '' : 'No telemetry ingested on this page.';
    element('refresh').hidden = false;
    element('unlock').hidden = true;
    element('key').value = '';
    element('pager').hidden = offset === 0 && rows.length < 50;
    element('previous').disabled = offset === 0;
    element('next').disabled = rows.length < 50;
  } catch (failure) {
    if (current !== version) return;
    notice.textContent = failure.message;
    element('unlock').hidden = false;
  }
}

function chart(rows) {
  const points = rows.slice(-120);
  const max = Math.max(100, ...points.map((point) => point.p95_ms));
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 640 160');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `P95 latency chart, maximum displayed value ${Math.round(max)} milliseconds`);
  const line = document.createElementNS(ns, 'polyline');
  line.setAttribute('points', points.map((point, index) => {
    const x = 8 + index * 624 / Math.max(points.length - 1, 1);
    const y = 150 - point.p95_ms * 140 / max;
    return `${x},${y}`;
  }).join(' '));
  line.setAttribute('fill', 'none');
  line.setAttribute('stroke', '#68dbc5');
  line.setAttribute('stroke-width', '3');
  svg.append(line);
  if (points.length === 1) {
    const marker = document.createElementNS(ns, 'circle');
    marker.setAttribute('cx', '8');
    marker.setAttribute('cy', String(150 - points[0].p95_ms * 140 / max));
    marker.setAttribute('r', '4');
    marker.setAttribute('fill', '#68dbc5');
    svg.append(marker);
  }
  return svg;
}

async function showHistory(service) {
  const current = ++historyVersion;
  selected = service;
  history.hidden = false;
  history.replaceChildren(node('h2', `${service} telemetry`), node('p', 'Loading telemetry…'));
  try {
    const rows = await get(`/api/services/${encodeURIComponent(service)}/telemetry`);
    if (current !== historyVersion) return;
    const header = node('h2', `${service} telemetry`);
    history.replaceChildren(header, node('p', 'P95 latency over the past hour'));
    if (!rows.length) {
      history.append(node('p', 'No observations in the past hour.'));
      return;
    }
    history.append(chart(rows));
    const table = node('table', '');
    const top = table.insertRow();
    ['Observed', 'Requests', 'Errors', 'P95 latency', 'CPU'].forEach((label) => top.append(node('th', label)));
    for (const row of rows.slice(-10).reverse()) {
      const entry = table.insertRow();
      [new Date(row.observed_at).toLocaleTimeString(), row.requests, row.errors,
        `${Math.round(row.p95_ms)} ms`, `${Math.round(row.cpu_percent)}%`]
        .forEach((value) => entry.append(node('td', value)));
    }
    const scroll = node('div', '', 'table-scroll');
    scroll.append(table);
    history.append(scroll);
  } catch (failure) {
    if (current === historyVersion) history.replaceChildren(node('p', failure.message));
  }
}

element('unlock').addEventListener('submit', (event) => {
  event.preventDefault();
  key = element('key').value;
  showServices();
});
element('refresh').addEventListener('click', () => { showServices(); if (selected) showHistory(selected); });
element('previous').addEventListener('click', () => { offset -= 50; showServices(); });
element('next').addEventListener('click', () => { offset += 50; showServices(); });
