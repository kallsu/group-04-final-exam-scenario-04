# Waste Management dashboard

Plain HTML, CSS and JavaScript served by Nginx. Nginx forwards `/api/` to the backend, so the pages and the API share one address. Start the stack from the repository root with the steps in the [main README](../README.md#run-the-bins-on-the-local-broker), then open <http://127.0.0.1:18080/>.

## Pages

| Page | Script | What it shows |
| --- | --- | --- |
| `index.html` | `dashboard.js` | Both bins with the bins needing attention first, open alerts, recent collections and the newest reading |
| `bins.html` | `bins.js` | All bins with search and a condition filter. Select a row for its details |
| `alert.html` | `alert.js` | Open alerts with search and a type filter. Select a row for its details |
| `control.html` | `control.js` | The four S04 commands, the command result and the state the device reported |
| `collection.html` | `collection.js` | A form to record a collection, and the collection history |
| `traces.html` | `traces.js` | Each ingestion stage of an event, with filters |

`s04-api.js` holds the shared API calls, labels and status rules. `common.js` escapes API text before it is added to a page, and `http.js` is used by the traces page.

## How the pages behave

- The dashboard, bins, alerts and control pages reload their data every 5 seconds, and collections every 10 seconds. The traces page reloads when you press **Refresh** or change a filter.
- Each reading on the dashboard and in the bin details is shown with its own source event ID.
- If a load fails, a message appears near the top of the page. The last values stay, dimmed and marked with their time, until the next successful load. The traces page shows its own message.
- A command first shows as pending. It becomes observed, refused or timed out only after the device reports or 10 seconds pass.
- A hot or overweight bin is Critical. A full bin or a lid left open is Warning.
- Buttons for actions that S04 does not define, such as Unlock Bin, are disabled.
- The layout fits a 390 px wide phone screen. Wide tables scroll inside their own box.

## Roles

**Act as** on the control and collection pages sends one of two public teaching credentials, operator or viewer. The backend decides what each role may do, and a viewer is refused. This is not real authentication.

## Lesson 11 scripts

`registration.js`, `actuators.js`, `personal-access.js` and `telemetry.js` come from the Lesson 11 starter. No page loads them now. The first three are kept because the project tests use them. The Lesson 11 devices can still be registered and controlled through the [API](../backend-api/README.md).
