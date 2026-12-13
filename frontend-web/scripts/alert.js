/** Alerts: open alerts of every bin, with search, type filter and a detail panel. */
import {api, badge, escapeHtml, setText, showLoadResult, ALERT_LABELS, ALERT_SEVERITY} from './s04-api.js';

// The page's filter values mapped to the API's alert types.
const FILTER_TYPES = {full: 'full', hot: 'hot', overweight: 'heavy', lid: 'lid_open'};
let alerts = [];
let selected = null;
const key = alert => `${alert.bin_id}-${alert.alert_type}`;

const reading = alert => `${alert.value ?? ''} ${alert.unit === 'enum' ? '' : alert.unit ?? ''}`.trim();

function render() {
  const search = document.getElementById('alert-search').value.trim().toLowerCase();
  const filter = document.getElementById('alert-filter').value;
  setText('total-alerts', alerts.length);
  setText('critical-alerts', alerts.filter(a => ALERT_SEVERITY[a.alert_type] === 'Critical').length);
  setText('warning-alerts', alerts.filter(a => ALERT_SEVERITY[a.alert_type] === 'Warning').length);
  // The API lists open alerts only; resolved alerts are cleared by a collection.
  setText('resolved-alerts', 'n/a');

  const shown = alerts.filter(a => a.bin_id.toLowerCase().includes(search)
    && (filter === 'all' || a.alert_type === FILTER_TYPES[filter]));
  document.getElementById('alerts-table-body').innerHTML = shown.length ? shown.map(a => `
    <tr data-index="${alerts.indexOf(a)}" style="cursor:pointer" title="Show details">
      <td>${escapeHtml(key(a))}</td>
      <td>${escapeHtml(a.bin_id)}</td>
      <td>${escapeHtml(ALERT_LABELS[a.alert_type] ?? a.alert_type)}</td>
      <td>${escapeHtml(reading(a))}</td>
      <td>${badge(ALERT_SEVERITY[a.alert_type] ?? 'Warning')}</td>
      <td>${badge('Open')}</td>
      <td>${escapeHtml(a.source_event_id ?? '--')}</td>
    </tr>`).join('') : '<tr><td colspan="7">No open alerts.</td></tr>';
  // Keep the chosen alert while it is still listed; otherwise show the first match.
  showDetails(shown.find(a => key(a) === selected) ?? shown[0] ?? null);
}

function showDetails(alert) {
  selected = alert ? key(alert) : null;
  setText('alert-bin-id', alert ? alert.bin_id : '--');
  setText('alert-type', alert ? ALERT_LABELS[alert.alert_type] ?? alert.alert_type : '--');
  setText('alert-reading', alert ? reading(alert) : '--');
  setText('alert-event-id', alert?.source_event_id ?? '--');
}

async function load() {
  try {
    alerts = (await api('/s04/alerts')).items;
    showLoadResult(null);
    render();
  } catch (error) {
    showLoadResult(error);
  }
}

document.getElementById('alerts-table-body').addEventListener('click', event => {
  const row = event.target.closest('tr[data-index]');
  if (row) showDetails(alerts[Number(row.dataset.index)]);
});
document.getElementById('alert-search').addEventListener('input', render);
document.getElementById('alert-filter').addEventListener('change', render);
document.getElementById('refresh-alerts').addEventListener('click', load);
load();
setInterval(load, 5000);