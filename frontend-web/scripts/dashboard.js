/** Dashboard overview (US-01): bins, alerts, collections and the newest event from the API. */
import {api, badge, binCondition, escapeHtml, localTime, newestReading, readingText, setText, showError,
        ALERT_LABELS, ALERT_SEVERITY} from './s04-api.js';

async function load() {
  try {
    const [{items: bins}, {items: alerts}, {items: collections}] = await Promise.all([
      api('/s04/bins'), api('/s04/alerts'), api('/s04/collections?limit=5')]);
    showError('dashboard-error', null);
    setText('system-status', `Connected · updated ${new Date().toLocaleTimeString()}`);
    document.getElementById('connection-dot')?.classList.add('s04-online');
    document.getElementById('connection-dot')?.classList.remove('s04-offline');

    const conditions = bins.map(binCondition);
    setText('total-bins', bins.length);
    setText('normal-bins', conditions.filter(c => c === 'Normal').length);
    setText('attention-bins', conditions.filter(c => c !== 'Normal').length);
    setText('active-alerts', alerts.length);

    // Bins needing attention first, then the rest.
    const order = {Critical: 0, Warning: 1, Normal: 2};
    const sorted = [...bins].sort((a, b) => order[binCondition(a)] - order[binCondition(b)]);
    document.getElementById('dashboard-bins').innerHTML = sorted.length ? sorted.map(bin => `
      <article class="card">
        <p class="card-label">${escapeHtml(bin.bin_id)} ${badge(binCondition(bin))}</p>
        <p>Fill: <strong>${escapeHtml(readingText(bin.readings.fill_level))}</strong></p>
        <p>Temperature: <strong>${escapeHtml(readingText(bin.readings.bin_temperature))}</strong></p>
        <p>Weight: <strong>${escapeHtml(readingText(bin.readings.bin_weight))}</strong></p>
        <p>Lid: <strong>${escapeHtml(readingText(bin.readings.lid_status))}</strong></p>
        <p class="muted-text">Open alerts: ${bin.alerts.length}</p>
      </article>`).join('') : '<article class="card"><p>No bins found.</p></article>';

    document.getElementById('dashboard-alerts').innerHTML = alerts.length ? alerts.map(alert => `
      <tr>
        <td>${escapeHtml(alert.bin_id)}</td>
        <td>${escapeHtml(ALERT_LABELS[alert.alert_type] ?? alert.alert_type)}</td>
        <td>${escapeHtml(`${alert.value ?? ''} ${alert.unit === 'enum' ? '' : alert.unit ?? ''}`.trim())}</td>
        <td>${badge(ALERT_SEVERITY[alert.alert_type] ?? 'Warning')}</td>
      </tr>`).join('') : '<tr><td colspan="4">No open alerts.</td></tr>';

    document.getElementById('dashboard-collections').innerHTML = collections.length ? collections.map(c => `
      <tr>
        <td>${escapeHtml(c.collection_id)}</td>
        <td>${escapeHtml(c.bin_id)}</td>
        <td>${escapeHtml(localTime(c.collected_at))}</td>
        <td>${badge('Completed')}</td>
      </tr>`).join('') : '<tr><td colspan="4">No collections recorded yet.</td></tr>';

    // The newest processed reading, with its source event ID (AC-01).
    const newest = newestReading(bins);
    const bin = newest?.bin;
    setText('latest-bin', bin ? bin.bin_id : '--');
    setText('latest-event', newest ? `${newest.reading.event_id} (${newest.reading.status})` : '--');
    setText('latest-fill', bin ? readingText(bin.readings.fill_level) : '--');
    setText('latest-temperature', bin ? readingText(bin.readings.bin_temperature) : '--');
    setText('latest-weight', bin ? readingText(bin.readings.bin_weight) : '--');
    setText('latest-lid', bin ? readingText(bin.readings.lid_status) : '--');
  } catch (error) {
    // Readable error instead of stale or fake data (AC-16).
    showError('dashboard-error', error);
    setText('system-status', 'Backend unavailable');
    document.getElementById('connection-dot')?.classList.add('s04-offline');
    document.getElementById('connection-dot')?.classList.remove('s04-online');
  }
}

document.getElementById('refresh-dashboard')?.addEventListener('click', load);
load();
setInterval(load, 5000);