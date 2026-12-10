// SCENARIO 04 - WASTE MANAGEMENT DASHBOARD

// Dashboard elements
const refreshButton = document.getElementById("refresh-dashboard");
const systemStatus = document.getElementById("system-status");
const dashboardError = document.getElementById("dashboard-error");

// Display the initial dashboard status
function initializeDashboard() {
    if (systemStatus) {
        systemStatus.textContent = "Waiting for Waste Management API";
    }

    if (dashboardError) {
        dashboardError.textContent =
            "Waste Management data is not connected yet. Please check the backend API.";
    }
}

// Refresh dashboard
function refreshDashboard() {
    if (refreshButton) {
        refreshButton.disabled = true;
        refreshButton.textContent = "Refreshing...";
    }

    if (systemStatus) {
        systemStatus.textContent = "Checking connection...";
    }

    if (dashboardError) {
        dashboardError.textContent =
            "Waiting for the Waste Management API integration.";
    }

    setTimeout(() => {
        if (systemStatus) {
            systemStatus.textContent = "Backend integration pending";
        }

        if (dashboardError) {
            dashboardError.textContent =
                "No live bin data available. Dashboard readings will appear after API integration.";
        }

        if (refreshButton) {
            refreshButton.disabled = false;
            refreshButton.textContent = "Refresh Dashboard";
        }
    }, 500);
}

// Button event
if (refreshButton) {
    refreshButton.addEventListener("click", refreshDashboard);
}

// Start dashboard
initializeDashboard();