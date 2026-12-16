/* Lacre — toggle de tema (oscuro default / claro), como el prototipo */
(function () {
    var KEY = "lacre-theme";

    function apply(theme) {
        if (theme === "light") {
            document.documentElement.setAttribute("data-theme", "light");
        } else {
            document.documentElement.removeAttribute("data-theme");
        }
    }

    apply(localStorage.getItem(KEY));

    window.toggleLacreTheme = function () {
        var next =
            document.documentElement.getAttribute("data-theme") === "light"
                ? "dark"
                : "light";
        apply(next);
        try {
            localStorage.setItem(KEY, next);
        } catch (e) {
            /* modo privado: no persistir */
        }
    };
})();