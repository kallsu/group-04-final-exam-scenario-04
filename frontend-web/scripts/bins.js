/** Bin monitoring: every bin's latest readings, with search, filter and a detail panel. */
import {api, badge, binCondition, escapeHtml, readingText, setText, showLoadResult} from './s04-api.js';

const DETAILS = {'detail-fill': 'fill_level', 'detail-temperature': 'bin_temperature',
                 'detail-weight': 'bin_weight', 'detail-lid': 'lid_status'};
let bins = [];
let selected = null;

function render() {
  const search = document.getElementById('bin-search').value.trim().toLowerCase();
  const filter = document.getElementById('status-filter').value;
  const conditions = bins.map(binCondition);
  setText('bin-total', bins.length);
  setText('bin-normal', conditions.filter(c => c === 'Normal').length);
  setText('bin-warning', conditions.filter(c => c === 'Warning').length);
  setText('bin-critical', conditions.filter(c => c === 'Critical').length);

  const shown = bins.filter(bin => bin.bin_id.toLowerCase().includes(search)
    && (filter === 'all' || binCondition(bin).toLowerCase() === filter));
  document.getElementById('bins-table-body').innerHTML = shown.length ? shown.map(bin => `
    <tr data-bin="${escapeHtml(bin.bin_id)}" style="cursor:pointer" title="Show details">
      <td>${escapeHtml(bin.bin_id)}</td>
      <td>${escapeHtml(readingText(bin.readings.fill_level))}</td>
      <td>${escapeHtml(readingText(bin.readings.bin_temperature))}</td>
      <td>${escapeHtml(readingText(bin.readings.bin_weight))}</td>
      <td>${escapeHtml(readingText(bin.readings.lid_status))}</td>
      <td>${badge(binCondition(bin))}</td>
    </tr>`).join('') : '<tr><td colspan="6">No bins match.</td></tr>';
  // Keep the chosen bin while it is still listed; otherwise show the first match.
  showDetails(shown.find(bin => bin.bin_id === selected) ?? shown[0] ?? null);
}

function showDetails(bin) {
  selected = bin?.bin_id ?? null;
  setText('detail-bin-id', bin ? bin.bin_id : '--');
  // Each value keeps its own source event ID.
  for (const [id, field] of Object.entries(DETAILS)) {
    const reading = bin?.readings[field];
    setText(id, bin ? readingText(reading) : '--');
    setText(`${id}-event`, reading ? `Event ID: ${reading.event_id}` : '--');
  }
}

async function load() {
  try {
    bins = (await api('/s04/bins')).items;
    showLoadResult(null);
    render();
  } catch (error) {
    showLoadResult(error);
  }
}

document.getElementById('bins-table-body').addEventListener('click', event => {
  const row = event.target.closest('tr[data-bin]');
  if (row) showDetails(bins.find(bin => bin.bin_id === row.dataset.bin));
});
document.getElementById('bin-search').addEventListener('input', render);
document.getElementById('status-filter').addEventListener('change', render);
document.getElementById('refresh-bins').addEventListener('click', load);
load();
setInterval(load, 5000);