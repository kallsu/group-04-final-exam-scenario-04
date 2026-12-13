/** Dashboard overview (US-01): bins, alerts, collections and the newest event from the API. */
import {api, badge, binCondition, escapeHtml, localTime, newestReading, readingText, setText, showLoadResult,
        ALERT_LABELS, ALERT_SEVERITY, SENSORS, SENSOR_LABELS} from './s04-api.js';

/** One reading with its own source event ID, so a value is never shown beside another event's ID. */
const readingLine = (bin, field) => {
  const reading = bin.readings[field];
  return `<p>${SENSOR_LABELS[field]}: <strong>${escapeHtml(readingText(reading))}</strong>
    ${reading ? `<span class="event-id">${escapeHtml(reading.event_id)}</span>` : ''}</p>`;
};

async function load() {
  try {
    const [{items: bins}, {items: alerts}, {items: collections}] = await Promise.all([
      api('/s04/bins'), api('/s04/alerts'), api('/s04/collections?limit=5')]);
    showLoadResult(null);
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
        ${SENSORS.map(field => readingLine(bin, field)).join('')}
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
    const reading = newest?.reading;
    setText('latest-bin', newest ? newest.bin.bin_id : '--');
    setText('latest-event', reading ? reading.event_id : '--');
    setText('latest-sensor', reading ? SENSOR_LABELS[reading.sensor_field] : '--');
    setText('latest-value', reading ? readingText(reading) : '--');
    setText('latest-status', reading ? reading.status : '--');
    setText('latest-time', reading ? localTime(reading.observed_at) : '--');
  } catch (error) {
    // Readable error; the last values stay but are marked as old (AC-16).
    showLoadResult(error);
    setText('system-status', 'Backend unavailable');
    document.getElementById('connection-dot')?.classList.add('s04-offline');
    document.getElementById('connection-dot')?.classList.remove('s04-online');
  }
}

document.getElementById('refresh-dashboard')?.addEventListener('click', load);
load();
setInterval(load, 5000);