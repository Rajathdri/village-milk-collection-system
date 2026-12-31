(function () {
    if (document.documentElement.dataset.interactiveEffects === "ready") return;
    document.documentElement.dataset.interactiveEffects = "ready";

    document.addEventListener("DOMContentLoaded", function () {
        const reducedMotion = window.matchMedia(
            "(prefers-reduced-motion: reduce)"
        ).matches;
        const magneticTargets = Array.from(document.querySelectorAll(
            "button, a[href], input[type='submit']"
        )).filter(function (target) {
            return !target.closest(".sidebar");
        });

        magneticTargets.forEach(function (target) {
            target.classList.add("magnetic-target");
        });

        let activeMagneticTarget = null;

        function resetMagneticTarget(target) {
            if (!target) return;
            target.classList.remove("is-magnetic");
            target.style.removeProperty("--magnetic-x");
            target.style.removeProperty("--magnetic-y");
        }

        function updateMagneticTarget(target, x, y) {
            if (reducedMotion || !target) {
                resetMagneticTarget(activeMagneticTarget);
                activeMagneticTarget = null;
                return;
            }

            if (activeMagneticTarget !== target) {
                resetMagneticTarget(activeMagneticTarget);
                activeMagneticTarget = target;
            }

            const bounds = target.getBoundingClientRect();
            const deltaX = x - (bounds.left + bounds.width / 2);
            const deltaY = y - (bounds.top + bounds.height / 2);
            const distance = Math.hypot(deltaX, deltaY);
            const radius = Math.max(bounds.width, bounds.height) * 0.8 + 34;

            if (distance > radius) {
                resetMagneticTarget(target);
                activeMagneticTarget = null;
                return;
            }

            const strength = (1 - distance / radius) * 0.12;
            target.style.setProperty("--magnetic-x", (deltaX * strength).toFixed(1) + "px");
            target.style.setProperty("--magnetic-y", (deltaY * strength).toFixed(1) + "px");
            target.classList.add("is-magnetic");
        }

        window.addEventListener("pointermove", function (event) {
            const magneticTarget = event.target.closest(".magnetic-target");
            updateMagneticTarget(magneticTarget, event.clientX, event.clientY);
        });

        window.addEventListener("blur", function () {
            resetMagneticTarget(activeMagneticTarget);
            activeMagneticTarget = null;
        });
    });
})();
