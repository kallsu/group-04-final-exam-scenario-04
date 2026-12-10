/* DEVICE CONTROL
   Scenario 04 - Waste Management
*/

const binSelector = document.getElementById("selected-bin");

const refreshButton = document.getElementById("refresh-controls");

const feedbackBin = document.getElementById("feedback-bin");
const lastCommand = document.getElementById("last-command");

const commandResult = document.getElementById("command-result");
const reportedState = document.getElementById("reported-state");

const controlError = document.getElementById("control-error");


/* DEVICE STATE ELEMENTS */

const stateElements = {
    compactor: document.getElementById("compactor-state"),
    alarm: document.getElementById("alarm-state"),
    lock: document.getElementById("lock-state"),
    lid: document.getElementById("lid-state")
};


/* UPDATE SELECTED BIN */

binSelector.addEventListener("change", function () {

    feedbackBin.textContent = binSelector.value;

    lastCommand.textContent = "None";

    commandResult.textContent = "No command has been sent.";

    reportedState.textContent =
        "Waiting for device report.";

    controlError.textContent = "";

    Object.values(stateElements).forEach(element => {
        element.textContent = "Unknown";
    });

});


/* DEVICE COMMAND BUTTONS */

document.querySelectorAll("[data-device]").forEach(button => {

    button.addEventListener("click", function () {

        const device = button.dataset.device;
        const command = button.dataset.command;

        const binID = binSelector.value;

        const deviceName = {
            compactor: "Compactor",
            alarm: "Warning Alarm",
            lock: "Bin Lock",
            lid: "Lid Motor"
        };

        const commandName = `${deviceName[device]}: ${command.toUpperCase()}`;

        feedbackBin.textContent = binID;

        lastCommand.textContent = commandName;

        commandResult.textContent =
            "Command not sent. Waiting for backend integration.";

        reportedState.textContent =
            "No device report received.";

        controlError.textContent =
            "Waste Management command API is not connected yet.";

        console.log({
            bin_id: binID,
            device: device,
            command: command
        });

    });

});


/* REFRESH DEVICE STATUS */

refreshButton.addEventListener("click", function () {

    controlError.textContent = "";

    commandResult.textContent =
        "Cannot refresh device status until the backend API is connected.";

    reportedState.textContent =
        "Waiting for device report.";

});


/* INITIALIZE PAGE */

feedbackBin.textContent = binSelector.value;

Object.values(stateElements).forEach(element => {

    element.textContent = "Unknown";

});