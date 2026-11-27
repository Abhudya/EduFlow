// ==========================================
// EduFlow - Global JavaScript
// ==========================================


// ==========================================
// PASSWORD VISIBILITY
// ==========================================

function togglePassword() {

    const password = document.getElementById("password");
    const icon = document.getElementById("eyeIcon");

    if (!password || !icon) {
        return;
    }

    if (password.type === "password") {

        password.type = "text";

        icon.classList.remove("fa-eye");
        icon.classList.add("fa-eye-slash");

    } else {

        password.type = "password";

        icon.classList.remove("fa-eye-slash");
        icon.classList.add("fa-eye");

    }
}


// ==========================================
// SIDEBAR
// ==========================================

function toggleSidebar() {

    const sidebar = document.getElementById("sidebar");

    if (sidebar) {
        sidebar.classList.toggle("open");
    }
}


// ==========================================
// LOGOUT
// ==========================================

function logout(targetUrl) {

    const el = document.querySelector("[data-logout-url]");
    const url = targetUrl || (el && el.getAttribute("data-logout-url")) || "/logout";
    window.location.href = url;

}