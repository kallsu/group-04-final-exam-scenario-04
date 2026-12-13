/** Collections (US-04, AC-10): history from the API and a form to record a collection. */
import {api, escapeHtml, localTime, setText, showError} from './s04-api.js';

let collections = [];

// The page has no form, so add one above the history table.
const form = document.createElement('section');
form.className = 'content-card';
form.innerHTML = `
  <h2>Record a Collection</h2>
  <form id="collection-form">
    <label for="collection-bin">Bin ID</label>
    <select id="collection-bin" required></select>
    <label for="collection-id">Collection ID</label>
    <input id="collection-id" required pattern="COL-[0-9]{2,}" placeholder="COL-01" title="COL- followed by at least two digits">
    <label for="collection-role">Act as</label>
    <select id="collection-role">
      <option value="operator">Operator</option>
      <option value="viewer">Viewer (not allowed)</option>
    </select>
    <button type="submit">Record Collection</button>
  </form>
  <p id="collection-message" role="status" aria-live="polite"></p>`;
document.getElementById('collections-table-body').closest('section').before(form);

function render() {
  const search = document.getElementById('collection-search').value.trim().toLowerCase();
  setText('total-collections', collections.length);
  setText('completed-collections', collections.length);
  setText('pending-collections', 0);
  const shown = collections.filter(c => c.collection_id.toLowerCase().includes(search) || c.bin_id.toLowerCase().includes(search));
  document.getElementById('collections-table-body').innerHTML = shown.length ? shown.map(c => `
    <tr>
      <td>${escapeHtml(c.collection_id)}</td>
      <td>${escapeHtml(c.bin_id)}</td>
      <td>${escapeHtml(localTime(c.collected_at))}</td>
      <td>${escapeHtml(c.fill_before_pct == null ? '--' : `${c.fill_before_pct} %`)}</td>
      <td>${escapeHtml(`${c.fill_after_pct} %`)}</td>
      <td>Alerts cleared</td>
      <td>Completed</td>
    </tr>`).join('') : '<tr><td colspan="7">No collections recorded yet.</td></tr>';
}

function showLatest(c, alertsCleared) {
  setText('latest-collection-id', c ? c.collection_id : '--');
  setText('latest-bin-id', c ? c.bin_id : '--');
  setText('latest-collection-time', c ? localTime(c.collected_at) : '--');
  setText('latest-fill-level', c ? `${c.fill_after_pct} %` : '--');
  setText('latest-alert-status', !c ? '--' : alertsCleared === undefined ? 'Alerts cleared'
    : alertsCleared.length ? `Cleared: ${alertsCleared.join(', ')}` : 'No open alerts');
  setText('latest-result', c ? 'Completed' : '--');
}

async function load() {
  try {
    const [{items}, {items: bins}] = await Promise.all([api('/s04/collections?limit=100'), api('/s04/bins')]);
    collections = items;
    const select = document.getElementById('collection-bin');
    const current = select.value;
    select.innerHTML = bins.map(bin => `<option value="${escapeHtml(bin.bin_id)}">${escapeHtml(bin.bin_id)}</option>`).join('');
    if (current) select.value = current;
    showError('collections-error', null);
    render();
    if (document.getElementById('latest-collection-id').textContent === '--') showLatest(collections[0] ?? null);
  } catch (error) {
    showError('collections-error', error);
  }
}

document.getElementById('collection-form').addEventListener('submit', async event => {
  event.preventDefault();
  const binId = document.getElementById('collection-bin').value;
  const collectionId = document.getElementById('collection-id').value.trim();
  const role = document.getElementById('collection-role').value;
  try {
    const recorded = await api(`/s04/bins/${encodeURIComponent(binId)}/collections`,
                               {method: 'POST', body: {collection_id: collectionId}, role});
    setText('collection-message', `Recorded ${recorded.collection_id} for ${recorded.bin_id}.`);
    showLatest(recorded, recorded.alerts_cleared);
    await load();
  } catch (error) {
    setText('collection-message', `Not recorded: ${error.message}`);
  }
});
document.getElementById('collection-search').addEventListener('input', render);
document.getElementById('refresh-collections').addEventListener('click', load);
load();
setInterval(load, 10000);