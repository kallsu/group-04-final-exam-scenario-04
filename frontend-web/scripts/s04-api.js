/** Shared helpers for the S04 waste-bin pages: API calls, formatting and status rules. */
import {escapeHtml, localTime} from './common.js';

// Public demo credential from backend-api/README.md; the server decides the role.
export const ROLE_TOKENS = {operator: 's04-demo-operator', viewer: 's04-demo-viewer'};
export const SENSORS = ['fill_level', 'bin_temperature', 'bin_weight', 'lid_status'];

/** Call the backend through the nginx /api proxy; throw the API's own error message. */
export async function api(path, {method = 'GET', body, role} = {}) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (role) headers.Authorization = `Bearer ${ROLE_TOKENS[role]}`;
  let response;
  try {
    response = await fetch(`/api/v1${path}`, {method, headers, body: body === undefined ? undefined : JSON.stringify(body),
                                              signal: AbortSignal.timeout(8000)});
  } catch {
    throw Object.assign(new Error('The backend cannot be reached.'), {status: 0});
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = response.status === 503
      ? 'Telemetry data is temporarily unavailable. Please try again shortly.'
      : data?.error?.message || `Request failed (${response.status}).`;
    throw Object.assign(new Error(message), {status: response.status, code: data?.error?.code});
  }
  return data;
}

/** "90 %", "65 deg C", "open"; "No reading" when the sensor has not reported. */
export function readingText(reading) {
  if (!reading) return 'No reading';
  if (reading.sensor_field === 'lid_status') return String(reading.value);
  return `${reading.value} ${reading.unit ?? ''}`.trim();
}

export const ALERT_LABELS = {full: 'Full bin', hot: 'High temperature', heavy: 'Overweight', lid_open: 'Lid left open'};
// Fire risk and overload are critical; a full bin or open lid needs attention.
export const ALERT_SEVERITY = {hot: 'Critical', heavy: 'Critical', full: 'Warning', lid_open: 'Warning'};

/** Condition of one bin from its open alerts: Critical, Warning or Normal. */
export function binCondition(bin) {
  const severities = (bin.alerts ?? []).map(alert => ALERT_SEVERITY[alert.alert_type]);
  if (severities.includes('Critical')) return 'Critical';
  if (severities.includes('Warning')) return 'Warning';
  return 'Normal';
}

export function badge(text) {
  return `<span class="s04-badge s04-${escapeHtml(String(text).toLowerCase())}">${escapeHtml(text)}</span>`;
}

/** The newest reading of all sensors in all bins, or null. */
export function newestReading(bins) {
  let newest = null;
  for (const bin of bins) for (const field of SENSORS) {
    const reading = bin.readings?.[field];
    if (reading && (!newest || reading.observed_at > newest.reading.observed_at)) newest = {bin, reading};
  }
  return newest;
}

export function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value;
}

/** "Fill level" and the other sensor names shown on the pages. */
export const SENSOR_LABELS = {fill_level: 'Fill level', bin_temperature: 'Temperature', bin_weight: 'Weight', lid_status: 'Lid'};

let lastLoaded = null;

/** Show a load error at the top of the page. Older values stay, dimmed and marked with their time (AC-16). */
export function showLoadResult(error) {
  if (!error) lastLoaded = new Date();
  const age = lastLoaded ? ` Values below are from ${lastLoaded.toLocaleTimeString()}.` : '';
  const message = error ? error.message + age : '';
  const element = document.getElementById('page-error');
  // Unchanged text is not set again, so screen readers do not repeat it on every refresh.
  if (element && element.textContent !== message) element.textContent = message;
  document.body.classList.toggle('s04-stale', Boolean(error));
}

export {escapeHtml, localTime};