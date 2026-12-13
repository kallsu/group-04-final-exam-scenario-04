/* WASTE MANAGEMENT DASHBOARD
   Frontend preview data only
*/

// Temporary sample data for interface preview.
// This will later be replaced with backend API responses.

const bins = [
    {
        id: "BIN-01",
        location: "Building A",
        fill: 90,
        temperature: 65,
        weight: 110,
        status: "Critical",
        eventId: "s04-trace-01"
    },
    {
        id: "BIN-02",
        location: "Building B",
        fill: 30,
        temperature: 28,
        weight: 80,
        status: "Normal",
        eventId: "s04-trace-02"
    },
    {
        id: "BIN-03",
        location: "Building C",
        fill: 55,
        temperature: 32,
        weight: 75,
        status: "Normal",
        eventId: "s04-trace-03"
    }
];

const alerts = [
    {
        binId: "BIN-01",
        type: "High Temperature",
        reading: "65 °C",
        severity: "Critical"
    },
    {
        binId: "BIN-01",
        type: "High Weight",
        reading: "110 kg",
        severity: "Critical"
    },
    {
        binId: "BIN-01",
        type: "Bin Nearly Full",
        reading: "90%",
        severity: "Warning"
    }
];

const collections = [
    {
        id: "COL-001",
        binId: "BIN-02",
        date: "Previous collection",
        status: "Completed"
    }
];


/* DASHBOARD SUMMARY */

function renderSummary() {

    const total = bins.length;

    const normal = bins.filter(
        bin => bin.status === "Normal"
    ).length;

    const attention = bins.filter(
        bin => bin.status !== "Normal"
    ).length;

    document.getElementById("total-bins").textContent = total;

    document.getElementById("normal-bins").textContent = normal;

    document.getElementById("attention-bins").textContent = attention;

    document.getElementById("active-alerts").textContent = alerts.length;
}


/* BIN MONITORING */

function getFillClass(fill) {

    if (fill >= 85) return "danger";

    if (fill >= 70) return "warning";

    return "";
}


function renderBins() {

    const container = document.getElementById("dashboard-bins");

    container.innerHTML = "";

    bins.forEach(bin => {

        const card = document.createElement("article");

        card.className = "bin-card";

        const fillClass = getFillClass(bin.fill);

        card.innerHTML = `
            <div class="bin-card-header">

                <div>
                    <h3>${bin.id}</h3>
                    <p>${bin.location}</p>
                </div>

                <span class="status-badge ${bin.status.toLowerCase()}">
                    ${bin.status}
                </span>

            </div>

            <div class="fill-section">

                <div class="fill-header">
                    <span>Fill Level</span>
                    <strong>${bin.fill}%</strong>
                </div>

                <div class="fill-bar">
                    <div
                        class="fill-bar-inner ${fillClass}"
                        style="width: ${bin.fill}%">
                    </div>
                </div>

            </div>

            <div class="bin-metrics">

                <div class="metric-box">
                    <p>Temperature</p>
                    <strong>${bin.temperature} °C</strong>
                </div>

                <div class="metric-box">
                    <p>Weight</p>
                    <strong>${bin.weight} kg</strong>
                </div>

            </div>

            <p class="bin-event">
                Event ID: ${bin.eventId}
            </p>

            <a href="/bins.html">View details</a>
        `;

        container.appendChild(card);
    });
}


/* ALERT TABLE */

function renderAlerts() {

    const tbody = document.getElementById("dashboard-alerts");

    tbody.innerHTML = "";

    alerts.forEach(alert => {

        const row = document.createElement("tr");

        row.innerHTML = `
            <td>${alert.binId}</td>
            <td>${alert.type}</td>
            <td>${alert.reading}</td>
            <td>${alert.severity}</td>
        `;

        tbody.appendChild(row);
    });
}


/* COLLECTION TABLE */

function renderCollections() {

    const tbody = document.getElementById("dashboard-collections");

    tbody.innerHTML = "";

    collections.forEach(collection => {

        const row = document.createElement("tr");

        row.innerHTML = `
            <td>${collection.id}</td>
            <td>${collection.binId}</td>
            <td>${collection.date}</td>
            <td>${collection.status}</td>
        `;

        tbody.appendChild(row);
    });
}


/* INITIALIZE DASHBOARD */

function initializeDashboard() {

    renderSummary();

    renderBins();

    renderAlerts();

    renderCollections();
}


document.addEventListener("DOMContentLoaded", () => {

    initializeDashboard();

    document
        .getElementById("refresh-dashboard")
        .addEventListener("click", initializeDashboard);

});