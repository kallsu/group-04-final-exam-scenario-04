/* ALERT MANAGEMENT
   Scenario 04 - Waste Management
*/

const tableBody = document.getElementById("alerts-table-body");

const searchInput = document.getElementById("alert-search");
const alertFilter = document.getElementById("alert-filter");

const refreshButton = document.getElementById("refresh-alerts");
const errorMessage = document.getElementById("alerts-error");


/* INITIALIZE ALERT SUMMARY */

function initializeAlerts() {

    document.getElementById("total-alerts").textContent = "--";

    document.getElementById("critical-alerts").textContent = "--";

    document.getElementById("warning-alerts").textContent = "--";

    document.getElementById("resolved-alerts").textContent = "--";

}


/* EMPTY ALERT TABLE */

function showEmptyAlerts() {

    tableBody.innerHTML = `
        <tr>
            <td colspan="7">
                No alert data available.
                Waiting for backend connection.
            </td>
        </tr>
    `;

}


/* SEARCH ALERTS */

searchInput.addEventListener("input", function () {

    const binID = searchInput.value.trim().toUpperCase();

    console.log("Searching alerts for:", binID);

    // Actual filtering will be connected to backend alert data.

});


/* FILTER ALERT TYPES */

alertFilter.addEventListener("change", function () {

    console.log("Selected alert type:", alertFilter.value);

    // Actual filtering will be implemented after API integration.

});


/* REFRESH ALERTS */

refreshButton.addEventListener("click", function () {

    errorMessage.textContent = "";

    showEmptyAlerts();

    errorMessage.textContent =
        "Alert API is not connected yet. Please try again after backend integration.";

});


/* PAGE INITIALIZATION */

initializeAlerts();

showEmptyAlerts();