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

    let role = menuButton.getAttribute("aria-controls")
        .replace("Sidebar", "")
        .toLowerCase();
    if (role === "secretary") role = "administrator";

    function createPageHeader() {
        const header = document.createElement("header");
        header.className = "topbar role-page-header";

        const heading = document.createElement("div");
        heading.className = "topbar-heading role-page-heading";

        const title = document.createElement("h1");
        title.textContent =
            document.title.split("|")[0].trim() || "Village Milk";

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

    const existingRoleAvatar = header.querySelector(
        ".secretary-header-avatar, .farmer-profile-icon-link, " +
        ".operator-profile-avatar, .role-header-avatar"
    );
    const administratorAvatar = header.querySelector(
        ".secretary-header-avatar"
    );
    if (
        role === "administrator" &&
        administratorAvatar &&
        administratorAvatar.textContent.trim() !== "A"
    ) {
        administratorAvatar.textContent = "A";
    }
    if (
        !existingRoleAvatar &&
        role !== "secretary" &&
        role !== "administrator"
    ) {
        const roleAvatar = document.createElement("span");
        roleAvatar.className = "role-header-avatar";
        roleAvatar.setAttribute("aria-hidden", "true");
        if (role === "operator") {
            roleAvatar.innerHTML =
                '<svg viewBox="0 0 24 24" aria-hidden="true">' +
                '<circle cx="12" cy="8" r="4"></circle>' +
                '<path d="M4 21a8 8 0 0 1 16 0"></path>' +
                '</svg>';
        } else {
            roleAvatar.textContent = role === "administrator" ? "A" : "F";
        }
        header.insertBefore(roleAvatar, menuButton.nextSibling);
    }

    if (role === "operator") {
        const existingOperatorAvatar = header.querySelector(
            ".role-header-avatar"
        );
        if (existingOperatorAvatar) {
            const profileLink = document.createElement("a");
            profileLink.className = "role-header-profile-link";
            profileLink.href = "/operator-profile";
            profileLink.setAttribute("aria-label", "Open operator profile");
            profileLink.appendChild(existingOperatorAvatar);
            const profileText = document.createElement("span");
            profileText.className = "role-header-profile-text";
            profileText.textContent = "Operator Profile";
            profileLink.appendChild(profileText);
            header.insertBefore(profileLink, menuButton.nextSibling);
        }
    }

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
            child !== farmerProfileLink &&
            !child.classList.contains("role-header-avatar") &&
            !child.classList.contains("role-header-profile-link");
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
