/* BIN MONITORING
   Scenario 04 - Waste Management
 */

const tableBody = document.getElementById("bins-table-body");

const searchInput = document.getElementById("bin-search");
const statusFilter = document.getElementById("status-filter");

const refreshButton = document.getElementById("refresh-bins");
const errorMessage = document.getElementById("bins-error");


/* DISPLAY EMPTY STATE */

function showWaitingMessage() {

    tableBody.innerHTML = `
        <tr>
            <td colspan="6">
                Waiting for waste-bin data from backend.
            </td>
        </tr>
    `;

    document.getElementById("bin-total").textContent = "--";
    document.getElementById("bin-normal").textContent = "--";
    document.getElementById("bin-warning").textContent = "--";
    document.getElementById("bin-critical").textContent = "--";

}


/* SEARCH AND FILTER */

searchInput.addEventListener("input", function () {

    const searchValue = searchInput.value.trim().toUpperCase();

    // Filtering will be enabled after real bin data is connected.
    console.log("Searching for bin:", searchValue);

});


statusFilter.addEventListener("change", function () {

    console.log("Selected status:", statusFilter.value);

    // Status filtering will be enabled after backend integration.

});


/* REFRESH */

refreshButton.addEventListener("click", function () {

    errorMessage.textContent = "";

    showWaitingMessage();

    errorMessage.textContent =
        "Waste-bin API is not connected yet. Please try again after backend integration.";

});


/* INITIALIZE PAGE */

showWaitingMessage();