const usernamePattern = /^[a-z][a-z0-9_]*$/;
const usernameWarningMessage =
    "Invalid username! Use lowercase letters, numbers, and underscores only, beginning with a lowercase letter.";

document.querySelectorAll("[data-username-validation]").forEach(function(input) {
    const warning = document.getElementById(
        input.getAttribute("aria-describedby")
    );
    const form = input.form;
    const checkAvailability = input.hasAttribute("data-username-availability");
    let availabilityTimer;
    let requestNumber = 0;

    function validateUsername() {
        const valid = !input.value || usernamePattern.test(input.value);

        warning.textContent = valid ? "" : usernameWarningMessage;
        input.setCustomValidity(valid ? "" : usernameWarningMessage);

        if (checkAvailability) {
            window.clearTimeout(availabilityTimer);
            requestNumber += 1;
            warning.classList.remove("field-available");

            if (valid && input.value) {
                warning.textContent = "Checking username availability...";
                availabilityTimer = window.setTimeout(
                    checkUsernameAvailability,
                    300
                );
            }
        }

        return valid;
    }

    async function checkUsernameAvailability() {
        window.clearTimeout(availabilityTimer);
        const checkedUsername = input.value;
        const currentRequest = ++requestNumber;

        try {
            const response = await fetch(
                `/check-username?username=${encodeURIComponent(checkedUsername)}&exclude_current_user=true`
            );
            if (!response.ok) {
                throw new Error("Username availability check failed.");
            }

            const result = await response.json();
            if (currentRequest !== requestNumber || input.value !== checkedUsername) {
                return false;
            }

            if (result.exists) {
                warning.textContent =
                    "Username already exists. Please choose another.";
                warning.classList.remove("field-available");
                input.setCustomValidity(
                    "Username already exists. Please choose another."
                );
                return false;
            }

            warning.textContent = "Username is available.";
            warning.classList.add("field-available");
            input.setCustomValidity("");
            return true;
        } catch (error) {
            if (currentRequest === requestNumber) {
                warning.textContent =
                    "Could not check username availability. Please try again.";
                warning.classList.remove("field-available");
                input.setCustomValidity(
                    "Could not check username availability. Please try again."
                );
            }
            return false;
        }
    }

    input.addEventListener("input", validateUsername);
    form.addEventListener("submit", async function(event) {
        if (!validateUsername()) {
            event.preventDefault();
            input.focus();
            return;
        }

        if (checkAvailability) {
            event.preventDefault();
            const available = await checkUsernameAvailability();
            if (available) {
                form.submit();
            } else {
                input.focus();
            }
        }
    });
});

document.querySelectorAll("[data-person-name-validation]").forEach(function(input) {
    const warning = document.getElementById(
        input.getAttribute("aria-describedby")
    );
    const personNamePattern = /^[A-Za-z ]+$/;

    function validatePersonName() {
        const valid = !input.value || (
            personNamePattern.test(input.value) && /[A-Za-z]/.test(input.value)
        );
        const message = "Operator name must contain English letters and spaces only.";

        warning.textContent = valid ? "" : message;
        input.setCustomValidity(valid ? "" : message);
        return valid;
    }

    input.addEventListener("input", validatePersonName);
    input.form.addEventListener("submit", function(event) {
        if (!validatePersonName()) {
            event.preventDefault();
            input.focus();
        }
    });
});
