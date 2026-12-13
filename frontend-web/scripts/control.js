/** Device control (US-02, US-05): send a command, then show the device-reported result separately. */
import {api, escapeHtml, setText, showLoadResult} from './s04-api.js';

// The page's buttons mapped to the four S04 commands; others have no S04 command.
const COMMANDS = {
  'compactor:on': 'compact',
  'alarm:on': 'activate alarm',
  'lock:lock': 'lock deposits',
  'lid:close': 'close lid',
};
const STATE_IDS = {compactor: 'compactor-state', warning_alarm: 'alarm-state', bin_lock: 'lock-state', lid_motor: 'lid-state'};
let polling = null;

// "Act as" selector: the backend decides the role from the credential (viewer gets 403).
const roleBox = document.createElement('div');
roleBox.innerHTML = `
  <label for="control-role">Act as</label>
  <select id="control-role">
    <option value="operator">Operator</option>
    <option value="viewer">Viewer (not allowed)</option>
  </select>`;
document.getElementById('selected-bin').after(roleBox);

for (const button of document.querySelectorAll('button[data-device]')) {
  if (!COMMANDS[`${button.dataset.device}:${button.dataset.command}`]) {
    button.disabled = true;
    button.title = 'Not one of the four S04 commands (compact, activate alarm, lock deposits, close lid).';
  }
}

const binId = () => document.getElementById('selected-bin').value;

async function loadStates() {
  try {
    const {items: bins} = await api('/s04/bins');
    const select = document.getElementById('selected-bin');
    const current = select.value;
    // Only real bins from the API (there is no BIN-03).
    select.innerHTML = bins.map(bin => `<option value="${escapeHtml(bin.bin_id)}">${escapeHtml(bin.bin_id)}</option>`).join('');
    if (bins.some(bin => bin.bin_id === current)) select.value = current;
    const bin = bins.find(b => b.bin_id === binId());
    for (const [actuator, id] of Object.entries(STATE_IDS)) setText(id, bin?.actuators[actuator]?.reported_state ?? 'Unknown');
    setText('feedback-bin', binId());
    showLoadResult(null);
  } catch (error) {
    // Refresh errors go to the top of the page, so the last command's result is not overwritten.
    showLoadResult(error);
  }
}

async function send(button) {
  const command = COMMANDS[`${button.dataset.device}:${button.dataset.command}`];
  const bin = binId();
  clearInterval(polling);
  setText('last-command', `${command} → ${bin}`);
  setText('reported-state', 'Waiting for device report.');
  setText('control-error', '');
  try {
    const accepted = await api(`/s04/bins/${encodeURIComponent(bin)}/commands`,
                               {method: 'POST', body: {command}, role: document.getElementById('control-role').value});
    // Acceptance is not execution: the device reports separately (US-05).
    setText('command-result', `Accepted by the backend (command ${accepted.command_id}). State: pending.`);
    const started = Date.now();
    polling = setInterval(async () => {
      try {
        const status = await api(`/s04/bins/${encodeURIComponent(bin)}/commands/${encodeURIComponent(accepted.command_id)}`);
        setText('command-result', `Command ${status.command_id}: ${status.state}.`);
        if (status.state !== 'pending' || Date.now() - started > 15000) {
          clearInterval(polling);
          setText('reported-state', status.reported_state
            ? `Device reported "${status.reported_state}" at ${new Date(status.reported_at).toLocaleTimeString()}.`
            : status.state === 'timed_out' ? 'No device report within 10 seconds (timed out).' : 'No device report.');
          loadStates();
        }
      } catch (error) {
        clearInterval(polling);
        setText('control-error', error.message);
      }
    }, 1000);
  } catch (error) {
    // 401/403 (role), 409 (safety rule or stale reading) and 503 come back with readable messages.
    setText('command-result', 'Command not accepted.');
    setText('control-error', error.message);
  }
}

for (const button of document.querySelectorAll('button[data-device]')) button.addEventListener('click', () => send(button));
document.getElementById('selected-bin').addEventListener('change', loadStates);
document.getElementById('refresh-controls').addEventListener('click', loadStates);
loadStates();
setInterval(loadStates, 5000);