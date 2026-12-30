(function () {
    if (document.documentElement.dataset.interactiveEffects === "ready") return;
    document.documentElement.dataset.interactiveEffects = "ready";

    document.addEventListener("DOMContentLoaded", function () {
        const reducedMotion = window.matchMedia(
            "(prefers-reduced-motion: reduce)"
        ).matches;
        const root = document.documentElement;
        const surfaces = Array.from(document.querySelectorAll(
            ".dashboard-card, .dashboard-panel, .stat-card, .profile-card, " +
            ".section-card, .summary-card, .role-card, .trust-item, " +
            ".dairy-info-card, .welcome-banner, .hero, .login-card, " +
            ".login-form-panel, .card"
        )).filter(function (surface) {
            return !surface.closest("form") &&
                !surface.matches(".card-icon");
        });
        const magneticTargets = Array.from(document.querySelectorAll(
            "button, a[href], input[type='submit']"
        )).filter(function (target) {
            return !target.closest(".sidebar");
        });

        surfaces.forEach(function (surface) {
            surface.classList.add("interactive-surface");
        });
        magneticTargets.forEach(function (target) {
            target.classList.add("magnetic-target");
        });

        let canvas;
        let context;
        let particles = [];
        let animationFrame = 0;
        let activeSurface = null;
        let activeMagneticTarget = null;
        let previousPoint = null;
        let dragging = false;
        let resizeRatio = 1;

        if (!reducedMotion) {
            canvas = document.createElement("canvas");
            canvas.className = "interaction-particles";
            canvas.setAttribute("aria-hidden", "true");
            context = canvas.getContext("2d", { alpha: true });

            if (context) {
                document.body.appendChild(canvas);
                resizeCanvas();
                window.addEventListener("resize", resizeCanvas);
            }
        }

        function resizeCanvas() {
            if (!canvas || !context) return;
            resizeRatio = Math.min(window.devicePixelRatio || 1, 2);
            canvas.width = Math.round(window.innerWidth * resizeRatio);
            canvas.height = Math.round(window.innerHeight * resizeRatio);
            context.setTransform(resizeRatio, 0, 0, resizeRatio, 0, 0);
        }

        function resetSurface(surface) {
            if (!surface) return;
            surface.classList.remove("is-tilting");
            surface.style.removeProperty("--tilt-x");
            surface.style.removeProperty("--tilt-y");
        }

        function resetMagneticTarget(target) {
            if (!target) return;
            target.classList.remove("is-magnetic");
            target.style.removeProperty("--magnetic-x");
            target.style.removeProperty("--magnetic-y");
        }

        function addParticles(x, y, movementX, movementY) {
            if (!context || particles.length > 90) return;
            const baseAngle = Math.atan2(-movementY, -movementX);
            const colors = ["#55DDF2", "#B875F5", "#F28BE8", "#A9B7FF"];

            for (let index = 0; index < 3; index += 1) {
                const angle = baseAngle + (Math.random() - 0.5) * 1.5;
                const speed = 0.7 + Math.random() * 2.2;
                particles.push({
                    x: x,
                    y: y,
                    vx: Math.cos(angle) * speed,
                    vy: Math.sin(angle) * speed,
                    life: 22 + Math.random() * 16,
                    maxLife: 38,
                    radius: 1 + Math.random() * 2.1,
                    color: colors[Math.floor(Math.random() * colors.length)]
                });
            }

            if (!animationFrame) animationFrame = window.requestAnimationFrame(drawParticles);
        }

        function drawParticles() {
            animationFrame = 0;
            if (!context || !canvas) return;

            context.clearRect(0, 0, canvas.width / resizeRatio, canvas.height / resizeRatio);
            particles = particles.filter(function (particle) {
                particle.x += particle.vx;
                particle.y += particle.vy;
                particle.vx *= 0.97;
                particle.vy *= 0.97;
                particle.life -= 1;

                if (particle.life <= 0) return false;
                context.globalAlpha = particle.life / particle.maxLife;
                context.fillStyle = particle.color;
                context.shadowBlur = 12;
                context.shadowColor = particle.color;
                context.beginPath();
                context.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
                context.fill();
                return true;
            });

            context.globalAlpha = 1;
            context.shadowBlur = 0;
            if (particles.length) animationFrame = window.requestAnimationFrame(drawParticles);
        }

        function updateSurface(target, x, y) {
            if (reducedMotion || !target) {
                resetSurface(activeSurface);
                activeSurface = null;
                return;
            }

            if (activeSurface !== target) {
                resetSurface(activeSurface);
                activeSurface = target;
            }

            const bounds = target.getBoundingClientRect();
            const relativeX = (x - bounds.left) / Math.max(bounds.width, 1);
            const relativeY = (y - bounds.top) / Math.max(bounds.height, 1);
            const tiltX = (0.5 - relativeY) * 4;
            const tiltY = (relativeX - 0.5) * 4;
            target.style.setProperty("--tilt-x", tiltX.toFixed(2) + "deg");
            target.style.setProperty("--tilt-y", tiltY.toFixed(2) + "deg");
            target.classList.add("is-tilting");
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

        window.addEventListener("pointerdown", function () {
            dragging = true;
        });

        window.addEventListener("pointerup", function () {
            dragging = false;
        });

        window.addEventListener("pointercancel", function () {
            dragging = false;
        });

        window.addEventListener("pointermove", function (event) {
            let movementX = event.movementX || 0;
            let movementY = event.movementY || 0;

            if (previousPoint) {
                movementX = event.clientX - previousPoint.x;
                movementY = event.clientY - previousPoint.y;
            }

            previousPoint = {
                x: event.clientX,
                y: event.clientY
            };

            root.style.setProperty("--cursor-x", event.clientX + "px");
            root.style.setProperty("--cursor-y", event.clientY + "px");

            const surface = event.target.closest(".interactive-surface");
            const magneticTarget = event.target.closest(".magnetic-target");
            updateSurface(surface, event.clientX, event.clientY);
            updateMagneticTarget(magneticTarget, event.clientX, event.clientY);

            if (
                !reducedMotion &&
                (dragging || event.target.closest(".login-wrapper"))
            ) {
                addParticles(event.clientX, event.clientY, movementX, movementY);
            }

        });

        window.addEventListener("blur", function () {
            dragging = false;
            resetSurface(activeSurface);
            resetMagneticTarget(activeMagneticTarget);
            activeSurface = null;
            activeMagneticTarget = null;
        });
    });
})();
