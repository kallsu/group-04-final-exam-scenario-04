/* COLLECTION MANAGEMENT
   Scenario 04 - Waste Management */

const tableBody = document.getElementById(
    "collections-table-body"
);

const searchInput = document.getElementById(
    "collection-search"
);

const refreshButton = document.getElementById(
    "refresh-collections"
);

const errorMessage = document.getElementById(
    "collections-error"
);


/* INITIALIZE SUMMARY */

function initializeSummary() {

    document.getElementById("total-collections").textContent = "--";

    document.getElementById("completed-collections").textContent = "--";

    document.getElementById("pending-collections").textContent = "--";

}


/* INITIALIZE LATEST RESULT */

function initializeLatestResult() {

    document.getElementById("latest-collection-id").textContent = "--";

    document.getElementById("latest-bin-id").textContent = "--";

    document.getElementById("latest-collection-time").textContent = "--";

    document.getElementById("latest-fill-level").textContent = "--";

    document.getElementById("latest-alert-status").textContent = "--";

    document.getElementById("latest-result").textContent = "--";

}


/* EMPTY TABLE */

function showWaitingMessage() {

    tableBody.innerHTML = `
        <tr>
            <td colspan="7">
                Waiting for collection records from backend.
            </td>
        </tr>
    `;

}


/* SEARCH COLLECTIONS */

searchInput.addEventListener("input", function () {

    const searchValue = searchInput.value.trim().toUpperCase();

    console.log("Searching collection:", searchValue);

    // Actual filtering will be added after backend integration.

});


/*  REFRESH COLLECTIONS */

refreshButton.addEventListener("click", function () {

    errorMessage.textContent =
        "Collection API is not connected yet. Waiting for backend integration.";

    showWaitingMessage();

    initializeSummary();

    initializeLatestResult();

});


/* INITIALIZE PAGE */

initializeSummary();

initializeLatestResult();

showWaitingMessage();