(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        const body = document.body;
        const roleClass = Array.from(body.classList).find(function (className) {
            return (
                className.indexOf("dashboard-") === 0 &&
                className !== "dashboard-layout"
            ) || (
                className.indexOf("role-page-") === 0 &&
                className !== "role-page-layout"
            );
        });

        if (!roleClass) return;

        const role = roleClass.replace("dashboard-", "").replace("role-page-", "");
        const dashboardUrls = {
            operator: "/operator",
            secretary: "/secretary",
            farmer: "/farmer"
        };
        const dashboardUrl = dashboardUrls[role];
        if (!dashboardUrl) return;

        const isMainDashboard = body.dataset.dashboardMain === "true";
        const guard = isMainDashboard ? "dashboard" : "subpage";

        history.replaceState(
            { dashboardHistoryGuard: guard },
            "",
            window.location.href
        );
        history.pushState(
            { dashboardHistoryGuard: guard },
            "",
            window.location.href
        );

        window.addEventListener("popstate", function (event) {
            const stateGuard = event.state &&
                event.state.dashboardHistoryGuard;

            if (stateGuard === "subpage") {
                window.location.replace(dashboardUrl);
                return;
            }

            if (stateGuard === "dashboard") {
                window.location.replace("/logout");
            }
        });
    });
})();
