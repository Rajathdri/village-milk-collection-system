(function () {
    const today = new Date();
    const formattedDate = new Intl.DateTimeFormat(undefined, {
        weekday: "long",
        year: "numeric",
        month: "long",
        day: "numeric"
    }).format(today);
    const localDate = new Date(
        today.getTime() - today.getTimezoneOffset() * 60000
    ).toISOString().slice(0, 10);

    document.querySelectorAll("[data-current-date]").forEach(function (element) {
        element.textContent = formattedDate;
        element.setAttribute("datetime", localDate);
    });

    const counters = document.querySelectorAll("[data-counter]");
    const reduceMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    ).matches;

    counters.forEach(function (counter) {
        const target = Number(counter.dataset.counter);
        const decimals = Number(counter.dataset.decimals || 0);

        if (!Number.isFinite(target)) {
            return;
        }

        const format = function (value) {
            return new Intl.NumberFormat(undefined, {
                minimumFractionDigits: decimals,
                maximumFractionDigits: decimals
            }).format(value);
        };

        if (reduceMotion) {
            counter.textContent = format(target);
            return;
        }

        const duration = 650;
        let startedAt;

        function animate(timestamp) {
            if (startedAt === undefined) {
                startedAt = timestamp;
            }

            const progress = Math.min((timestamp - startedAt) / duration, 1);
            const easedProgress = 1 - Math.pow(1 - progress, 3);
            counter.textContent = format(target * easedProgress);

            if (progress < 1) {
                window.requestAnimationFrame(animate);
            }
        }

        window.requestAnimationFrame(animate);
    });
})();
