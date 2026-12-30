document.addEventListener("DOMContentLoaded", function () {
    const menuButton = document.querySelector("[data-sidebar-toggle]");

    if (!menuButton) return;

    const sidebar = document.getElementById(
        menuButton.getAttribute("aria-controls")
    );
    const backdrop = sidebar
        ? sidebar.parentElement.querySelector(".sidebar-backdrop")
        : null;

    if (!sidebar || !backdrop) return;

    const role = menuButton.getAttribute("aria-controls")
        .replace("Sidebar", "")
        .toLowerCase();

    function createPageHeader() {
        const header = document.createElement("header");
        header.className = "topbar role-page-header";

        const heading = document.createElement("div");
        heading.className = "topbar-heading role-page-heading";

        const title = document.createElement("h1");
        title.textContent = "Village Milk";

        const subtitle = document.createElement("p");
        subtitle.textContent = role.charAt(0).toUpperCase() + role.slice(1) + " Portal";

        heading.append(title, subtitle);
        header.appendChild(heading);

        const sidebarContainer = sidebar.parentElement;
        if (sidebarContainer !== document.body && sidebarContainer.parentElement) {
            sidebarContainer.parentElement.insertBefore(header, sidebarContainer);
        } else if (backdrop.parentElement === document.body) {
            document.body.insertBefore(header, backdrop.nextSibling);
        } else {
            const main = document.querySelector("main, .container");
            if (main && main.parentElement === document.body) {
                document.body.insertBefore(header, main);
            } else {
                document.body.insertBefore(header, document.body.firstChild);
            }
        }

        return header;
    }

    let header = document.querySelector(".topbar");
    if (!header) header = createPageHeader();

    header.classList.add("role-page-header");
    header.insertBefore(menuButton, header.firstChild);

    const secretaryAvatar = document.querySelector(".secretary-header-avatar");
    if (secretaryAvatar) {
        header.insertBefore(secretaryAvatar, menuButton.nextSibling);
    }

    const farmerProfileLink = document.querySelector(".farmer-profile-icon-link");
    if (farmerProfileLink) {
        header.insertBefore(farmerProfileLink, menuButton.nextSibling);
    }

    const secretaryHeaderActions = document.querySelector(".secretary-header-actions");
    if (secretaryHeaderActions && secretaryHeaderActions.parentElement !== header) {
        header.appendChild(secretaryHeaderActions);
    }

    const headingContent = Array.from(header.children).find(function (child) {
        return child !== menuButton &&
            child !== secretaryAvatar &&
            child !== farmerProfileLink;
    });
    if (headingContent) headingContent.classList.add("role-page-heading");

    document.body.classList.add(
        "role-page-layout",
        "role-page-" + role,
        "sidebar-collapsed"
    );
    Array.from(document.body.children).forEach(function (element) {
        if (
            element === sidebar ||
            element === backdrop ||
            element === menuButton ||
            element.tagName === "SCRIPT" ||
            element.tagName === "STYLE" ||
            element.classList.contains("sidebar") ||
            element.classList.contains("sidebar-backdrop") ||
            window.getComputedStyle(element).position === "fixed"
        ) {
            return;
        }

        element.classList.add("role-page-main");
    });

    const isMobile = function () {
        return window.matchMedia("(max-width: 700px)").matches;
    };

    function setOpen(open) {
        const mobile = isMobile();
        sidebar.classList.toggle("open", open);
        backdrop.classList.toggle("show", open && mobile);
        document.body.classList.toggle("sidebar-open", open && mobile);
        document.body.classList.toggle("sidebar-collapsed", !mobile && !open);
        menuButton.setAttribute("aria-expanded", String(open));
    }

    menuButton.addEventListener("click", function (event) {
        event.stopPropagation();
        setOpen(!sidebar.classList.contains("open"));
    });

    backdrop.addEventListener("click", function () {
        setOpen(false);
    });

    document.addEventListener("click", function (event) {
        if (
            isMobile() &&
            sidebar.classList.contains("open") &&
            !sidebar.contains(event.target) &&
            !menuButton.contains(event.target)
        ) {
            setOpen(false);
        }
    });

    sidebar.querySelectorAll("a").forEach(function (link) {
        link.addEventListener("click", function () {
            setOpen(false);
        });
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && isMobile() && sidebar.classList.contains("open")) {
            setOpen(false);
            menuButton.focus();
        }
    });

    window.addEventListener("resize", function () {
        setOpen(false);
    });

    setOpen(false);
});
