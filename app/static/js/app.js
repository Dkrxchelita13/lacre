"use strict";

(() => {
    const $ = (id) => document.getElementById(id);

    // Tema oscuro/claro (boton de base.html) — sin handlers inline (CSP)
    document.addEventListener("click", (event) => {
        const el = event.target instanceof Element
            ? event.target.closest("[data-theme-toggle]")
            : null;
        if (el && typeof window.toggleLacreTheme === "function") {
            window.toggleLacreTheme();
        }
    });

    const page = document.body.dataset.page;
    const simulator = document.body.dataset.simulator === "true";
    const dealId = document.body.dataset.dealId || "";

    const API = /^[a-f0-9]{32}$/.test(dealId)
        ? `/api/deals/${dealId}`
        : "";

    const STATUS = {
        CREATED: "SELLADO",
        PENDING_PAYMENT: "ESPERANDO CODI",
        PAID: "SELLO ROTO / PAGADO",
        DELIVERED: "ENTREGADO",
        EXPIRED: "EXPIRADO"
    };

    const ERROR_MESSAGES = {
        400: "La solicitud contiene datos inválidos.",
        401: "La sesión no es válida. Autentícate nuevamente.",
        403: "Esta operación no está autorizada.",
        404: "La entrega o el recurso ya no está disponible.",
        409: "El estado actual no permite esta operación.",
        413: "El archivo supera el tamaño permitido.",
        422: "Revisa los datos ingresados.",
        423: "La verificación se encuentra bloqueada.",
        429: "Demasiadas solicitudes. Espera unos segundos.",
        500: "Ocurrió un error interno en Lacre.",
        502: "El proveedor de pagos no está disponible."
    };

    const currencyFormatter = new Intl.NumberFormat("es-MX", {
        style: "currency",
        currency: "MXN",
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });

    const qrCache = new WeakMap();

    let toastTimer = null;
    let state = null;
    let authenticated =
        document.body.dataset.sellerAuthenticated === "true";

    let eventSource = null;
    let pollTimer = null;
    let countdownTimer = null;
    let refreshPromise = null;
    let refreshAgain = false;
    let lifecycle = 0;

    let dynamicToken = null;
    let qrDeadline = 0;
    let previewVersion = "";
    let previewController = null;
    let previewObjectUrl = null;

    let forensicsActive = false;
    let forensicsPromise = null;
    let forensicsAgain = false;

    class ApiError extends Error {
        constructor(status, message) {
            super(message);
            this.name = "ApiError";
            this.status = status;
        }
    }

    function text(id, value) {
        const node = $(id);

        if (node) {
            node.textContent = value == null ? "" : String(value);
        }
    }

    function show(id, visible = true) {
        const node = $(id);

        if (node) {
            node.hidden = !visible;
        }
    }

    function bind(id, event, handler) {
        const node = $(id);

        if (node) {
            node.addEventListener(event, handler);
        }
    }

    function alertBox(id, message, kind = "error") {
        const node = $(id);

        if (!node) {
            return;
        }

        node.className = `alert alert-${kind}`;
        node.textContent = message || "";
        node.hidden = !message;
    }

    function toast(message) {
        text("toast", message);
        show("toast");

        clearTimeout(toastTimer);

        toastTimer = setTimeout(() => {
            show("toast", false);
        }, 3000);
    }

    function errorMessage(error) {
        if (error instanceof ApiError) {
            return error.message;
        }

        return error?.message ||
            "No fue posible completar la operación.";
    }

    function formatDate(value) {
        if (!value) {
            return "—";
        }

        const date = new Date(value);

        if (Number.isNaN(date.getTime())) {
            return "—";
        }

        return date.toLocaleString("es-MX", {
            dateStyle: "medium",
            timeStyle: "medium"
        });
    }

    function mxnToCents(value) {
        const normalized = String(value).trim();

        if (!/^\d{1,8}(?:\.\d{1,2})?$/.test(normalized)) {
            throw new Error(
                "Ingresa un importe válido, por ejemplo 0.01 o 150.00."
            );
        }

        const [whole, fraction = ""] = normalized.split(".");

        const cents =
            BigInt(whole) * 100n +
            BigInt(fraction.padEnd(2, "0"));

        if (cents < 1n || cents > 2147483647n) {
            throw new Error("El importe está fuera del rango permitido.");
        }

        return cents.toString();
    }

    async function api(path, options = {}) {
        const method = (options.method || "GET").toUpperCase();

        const headers = new Headers({
            "Accept": "application/json"
        });

        const request = {
            method,
            headers,
            credentials: "same-origin",
            cache: "no-store",
            redirect: "error"
        };

        if (method === "POST") {
            headers.set("X-Lacre-CSRF", "1");
        }

        if (options.form instanceof FormData) {
            request.body = options.form;
        }

        if (options.json !== undefined) {
            headers.set("Content-Type", "application/json");
            request.body = JSON.stringify(options.json);
        }

        let response;

        try {
            response = await fetch(path, request);
        } catch {
            throw new ApiError(
                0,
                "No hay conexión con Lacre. Intenta nuevamente."
            );
        }

        const contentType =
            response.headers.get("content-type") || "";

        let payload = null;

        if (contentType.includes("application/json")) {
            try {
                payload = await response.json();
            } catch {
                if (response.ok) {
                    throw new ApiError(
                        response.status,
                        "Lacre devolvió una respuesta JSON inválida."
                    );
                }
            }
        }

        if (!response.ok) {
            let message =
                ERROR_MESSAGES[response.status] ||
                `Error HTTP ${response.status}.`;

            if (
                response.status < 500 &&
                typeof payload?.detail === "string"
            ) {
                message = payload.detail.slice(0, 500);
            }

            throw new ApiError(response.status, message);
        }

        return payload;
    }

    async function busy(button, action) {
        if (!button || button.disabled) {
            return;
        }

        const originalText = button.textContent;

        button.disabled = true;
        button.textContent = "Procesando...";
        button.setAttribute("aria-busy", "true");

        try {
            return await action();
        } finally {
            button.disabled = false;
            button.textContent = originalText;
            button.removeAttribute("aria-busy");
        }
    }

    async function copy(value) {
        if (!value) {
            return;
        }

        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(String(value));
            } else {
                const field = document.createElement("textarea");

                field.value = String(value);
                field.setAttribute("readonly", "");

                document.body.appendChild(field);
                field.select();

                try {
                    if (!document.execCommand("copy")) {
                        throw new Error("Copia no disponible.");
                    }
                } finally {
                    field.remove();
                }
            }

            toast("Copiado al portapapeles.");
        } catch {
            toast("No se pudo copiar. Selecciona el texto manualmente.");
        }
    }

    function renderQR(id, value, size = 216) {
        const node = $(id);

        if (!node) {
            return false;
        }

        if (!value) {
            node.replaceChildren();
            qrCache.delete(node);
            return false;
        }

        if (qrCache.get(node) === value) {
            return true;
        }

        node.replaceChildren();
        qrCache.delete(node);

        if (typeof window.QRCode !== "function") {
            node.textContent = "Generador QR local no disponible.";
            return false;
        }

        try {
            new window.QRCode(node, {
                text: String(value),
                width: size,
                height: size,
                colorDark: "#202322",
                colorLight: "#FFFFFF",
                correctLevel: window.QRCode.CorrectLevel.M
            });

            qrCache.set(node, value);
            return true;

        } catch {
            node.replaceChildren();
            node.textContent = "No se pudo representar este código QR.";
            return false;
        }
    }

    function safeExternalURL(value) {
        if (!value || typeof value !== "string") {
            return null;
        }

        try {
            const url = new URL(value);

            if (
                url.protocol !== "https:" ||
                url.username ||
                url.password
            ) {
                return null;
            }

            return url.href;

        } catch {
            return null;
        }
    }

    function setLink(id, href) {
        const node = $(id);

        if (!node) {
            return;
        }

        if (href) {
            node.href = href;
        } else {
            node.removeAttribute("href");
        }
    }

    function setBadge(id, status) {
        const node = $(id);

        if (!node) {
            return;
        }

        const known = Object.hasOwn(STATUS, status);

        node.className = known
            ? `badge badge-${status.toLowerCase()}`
            : "badge badge-neutral";

        node.textContent = known
            ? STATUS[status]
            : "ESTADO DESCONOCIDO";
    }

    function renderCommon(data) {
        text("deal-title", data.title);
        text("deal-description", data.description || "");

        text(
            "deal-amount",
            currencyFormatter.format(data.amount_mxn)
        );

        text(
            "deal-mode",
            data.mode === "DIGITAL_FILE"
                ? "Archivo digital"
                : "Entrega física / servicio"
        );

        text(
            "deal-expiration",
            `Vigencia: ${formatDate(data.expires_at)}`
        );

        setBadge("deal-status", data.status);
    }

    // =====================================================
    // Creación de tratos
    // =====================================================

    function selectedMode() {
        return document.querySelector(
            'input[name="mode"]:checked'
        )?.value;
    }

    function syncCreateMode() {
        const digital = selectedMode() === "DIGITAL_FILE";

        show("digital-fields", digital);
        show("physical-fields", !digital);

        $("file").required = digital;
        $("file").disabled = !digital;

        $("handoff-note").required = !digital;
        $("handoff-note").disabled = digital;
    }

    async function generateDemoFile() {
        const canvas = document.createElement("canvas");

        canvas.width = 1200;
        canvas.height = 850;

        const ctx = canvas.getContext("2d");

        if (!ctx) {
            throw new Error("Canvas no está disponible.");
        }

        ctx.fillStyle = "#F8F7F4";
        ctx.fillRect(0, 0, 1200, 850);

        ctx.fillStyle = "#9B1C26";
        ctx.fillRect(0, 0, 1200, 180);

        ctx.fillStyle = "#FFFFFF";
        ctx.font = "bold 66px Georgia";
        ctx.fillText("Lacre", 70, 112);

        ctx.fillStyle = "#202322";
        ctx.font = "bold 46px sans-serif";
        ctx.fillText("Entrega de demostración", 70, 290);

        ctx.font = "26px sans-serif";
        ctx.fillText("Documento original protegido", 70, 360);
        ctx.fillText("Prueba de entrega condicional", 70, 405);

        ctx.fillStyle = "#0F766E";
        ctx.font = "bold 82px sans-serif";
        ctx.fillText("$0.01 MXN", 70, 540);

        ctx.fillStyle = "#686E73";
        ctx.font = "23px monospace";
        ctx.fillText("AES-256-GCM / SHA-256", 70, 710);
        ctx.fillText("LACRE DEMO", 70, 755);

        const blob = await new Promise((resolve) => {
            canvas.toBlob(resolve, "image/png");
        });

        if (!blob) {
            throw new Error("No se pudo generar el archivo demo.");
        }

        return new File(
            [blob],
            "lacre-demo-original.png",
            { type: "image/png" }
        );
    }

    function initIndex() {
        let demoFile = null;

        const form = $("create-form");

        document.querySelectorAll('input[name="mode"]')
            .forEach((input) => {
                input.addEventListener("change", syncCreateMode);
            });

        syncCreateMode();

        bind("file", "change", () => {
            demoFile = null;
            show("demo-file-notice", false);
            $("file").required =
                selectedMode() === "DIGITAL_FILE";
        });

        bind("load-demo", "click", async (event) => {
            try {
                await busy(event.currentTarget, async () => {
                    $("title").value = "Entrega blindada · Demo Lacre";

                    $("description").value =
                        "Demostración de pago verificado y entrega segura.";

                    $("amount-mxn").value = "0.01";
                    $("ttl-hours").value = "24";

                    if (selectedMode() === "DIGITAL_FILE") {
                        demoFile = await generateDemoFile();

                        try {
                            const transfer = new DataTransfer();

                            transfer.items.add(demoFile);
                            $("file").files = transfer.files;
                        } catch {
                            $("file").required = false;
                        }

                        show("demo-file-notice");

                    } else {
                        $("handoff-note").value =
                            "Entrega de demostración autorizada. " +
                            "Presenta tu pase dinámico al vendedor.";
                    }

                    alertBox("create-error", "");
                    toast("Demo de $0.01 MXN preparada.");
                });

            } catch (error) {
                alertBox("create-error", errorMessage(error));
            }
        });

        form.addEventListener("submit", async (event) => {
            event.preventDefault();

            const button = form.querySelector(
                'button[type="submit"]'
            );

            alertBox("create-error", "");

            try {
                await busy(button, async () => {
                    const data = new FormData(form);

                    data.set(
                        "amount_cents",
                        mxnToCents($("amount-mxn").value)
                    );

                    data.set("title", $("title").value.trim());

                    if (!$("title").value.trim()) {
                        throw new Error("El título es obligatorio.");
                    }

                    if (selectedMode() === "DIGITAL_FILE") {
                        const file = $("file").files[0] || demoFile;

                        if (!file || file.size === 0) {
                            throw new Error(
                                "Selecciona un archivo válido."
                            );
                        }

                        data.set("file", file, file.name);
                        data.delete("handoff_note");

                    } else {
                        data.delete("file");

                        if (!$("handoff-note").value.trim()) {
                            throw new Error(
                                "Ingresa las instrucciones privadas."
                            );
                        }
                    }

                    const result = await api("/api/deals", {
                        method: "POST",
                        form: data
                    });

                    if (
                        !result ||
                        !/^[a-f0-9]{32}$/.test(result.deal_id) ||
                        typeof result.seller_secret !== "string"
                    ) {
                        throw new Error(
                            "La respuesta de creación es incompleta."
                        );
                    }

                    const buyerPath = `/d/${result.deal_id}`;
                    const sellerPath = `/v/${result.deal_id}`;

                    const buyerURL = new URL(
                        buyerPath,
                        window.location.origin
                    ).href;

                    $("buyer-link").value = buyerURL;

                    text("seller-secret", result.seller_secret);

                    setLink("open-buyer", buyerPath);
                    setLink("open-seller", sellerPath);

                    show("create-card", false);
                    show("create-success");

                    renderQR("buyer-link-qr", buyerURL);

                    form.reset();
                    demoFile = null;

                    $("create-success").scrollIntoView({
                        behavior: "smooth",
                        block: "start"
                    });
                });

            } catch (error) {
                alertBox("create-error", errorMessage(error));
            }
        });

        bind("copy-buyer-link", "click", () => {
            copy($("buyer-link").value);
        });

        bind("copy-seller-secret", "click", () => {
            copy($("seller-secret").textContent);
        });

        window.addEventListener("pagehide", () => {
            text("seller-secret", "");
        });
    }

    // =====================================================
    // SSE y sincronización
    // =====================================================

    function connectionStatus(message, live = false) {
        const node = $("connection-status");

        if (node) {
            node.textContent = message;

            node.className = live
                ? "connection connection-live"
                : "connection";
        }
    }

    function refreshState() {
        if (!API || (page === "seller" && !authenticated)) {
            return Promise.resolve();
        }

        if (refreshPromise) {
            refreshAgain = true;
            return refreshPromise;
        }

        const generation = lifecycle;

        refreshPromise = (async () => {
            try {
                const endpoint = page === "seller"
                    ? `${API}/seller`
                    : API;

                const data = await api(endpoint);

                if (generation !== lifecycle) {
                    return;
                }

                if (!data || data.id !== dealId) {
                    throw new Error(
                        "La respuesta no corresponde a esta entrega."
                    );
                }

                const previousStatus = state?.status;

                state = data;

                renderCommon(data);

                if (page === "buyer") {
                    renderBuyer(data);
                } else {
                    renderSeller(data);
                }

                if (
                    previousStatus &&
                    previousStatus !== data.status
                ) {
                    toast(
                        `Estado actualizado: ${STATUS[data.status] || data.status}`
                    );
                }

                alertBox("page-error", "");

            } catch (error) {
                if (generation !== lifecycle) {
                    return;
                }

                if (
                    page === "seller" &&
                    error instanceof ApiError &&
                    error.status === 401
                ) {
                    showSellerAuth();
                    return;
                }

                if (page === "buyer") {
                    clearDynamicPass();

                    show("paid-panel", false);
                    show("pending-panel", false);

                    state = null;
                }

                alertBox("page-error", errorMessage(error));

            } finally {
                refreshPromise = null;

                if (refreshAgain) {
                    refreshAgain = false;
                    void refreshState();
                }
            }
        })();

        return refreshPromise;
    }

    function startRealtime() {
        stopRealtime();

        connectionStatus("Conectando...");

        if ("EventSource" in window) {
            eventSource = new EventSource(`${API}/events`);

            eventSource.addEventListener("open", () => {
                connectionStatus("En vivo · SSE", true);
                void refreshState();
            });

            const onUpdate = async () => {
                await refreshState();

                if (page === "seller" && forensicsActive) {
                    void loadForensics();
                }
            };

            eventSource.addEventListener("deal_updated", onUpdate);
            eventSource.addEventListener("resync", onUpdate);

            eventSource.addEventListener("error", () => {
                connectionStatus("Sincronización cada 4 s");
            });
        }

        pollTimer = setInterval(async () => {
            if (document.hidden) {
                return;
            }

            await refreshState();

            if (page === "seller" && forensicsActive) {
                void loadForensics();
            }

        }, 4000);

        void refreshState();
    }

    function stopRealtime() {
        if (eventSource) {
            eventSource.close();
            eventSource = null;
        }

        clearInterval(pollTimer);
        pollTimer = null;
    }

    // =====================================================
    // Vista previa
    // =====================================================

    function clearPreview() {
        if (previewController) {
            previewController.abort();
            previewController = null;
        }

        if (previewObjectUrl) {
            URL.revokeObjectURL(previewObjectUrl);
            previewObjectUrl = null;
        }

        $("preview-image")?.removeAttribute("src");
        $("preview-pdf")?.removeAttribute("src");

        show("preview-image", false);
        show("preview-pdf", false);
        show("preview-section", false);

        setLink("preview-open", null);

        previewVersion = "";
    }

    async function renderPreview(data) {
        const allowed =
            data.mode === "DIGITAL_FILE" &&
            Boolean(data.preview_url) &&
            data.status !== "EXPIRED";

        if (!allowed) {
            clearPreview();
            return;
        }

        const version =
            `${data.id}:${data.original_file_sha256 || ""}`;

        if (previewVersion === version) {
            return;
        }

        clearPreview();

        previewVersion = version;

        const controller = new AbortController();
        previewController = controller;

        const path = `${API}/preview`;

        try {
            const response = await fetch(path, {
                credentials: "same-origin",
                cache: "no-store",
                redirect: "error",
                signal: controller.signal
            });

            if (!response.ok) {
                throw new Error("Vista previa no disponible.");
            }

            const mime = (
                response.headers.get("content-type") || ""
            ).split(";")[0].trim().toLowerCase();

            if (
                controller.signal.aborted ||
                previewVersion !== version
            ) {
                return;
            }

            if (mime === "application/pdf") {
                if (response.body) {
                    void response.body.cancel().catch(() => {});
                }

                $("preview-pdf").src = path;

                show("preview-pdf");

            } else if (
                mime === "image/png" ||
                mime === "image/jpeg"
            ) {
                const blob = await response.blob();

                if (
                    controller.signal.aborted ||
                    previewVersion !== version
                ) {
                    return;
                }

                previewObjectUrl = URL.createObjectURL(blob);

                $("preview-image").src = previewObjectUrl;

                show("preview-image");

            } else {
                if (response.body) {
                    void response.body.cancel().catch(() => {});
                }

                throw new Error(
                    "El formato de vista previa no está autorizado."
                );
            }

            setLink("preview-open", path);
            show("preview-section");

        } catch (error) {
            if (
                error.name === "AbortError" ||
                controller.signal.aborted
            ) {
                return;
            }

            previewVersion = "";
            show("preview-section", false);
        }
    }

    // =====================================================
    // Comprador
    // =====================================================

    function clearDynamicPass() {
        dynamicToken = null;
        qrDeadline = 0;

        renderQR("dynamic-qr", null);

        text("qr-countdown", "0 s");

        if ($("qr-progress")) {
            $("qr-progress").value = 0;
        }

        show("dynamic-pass", false);
    }

    function updateCountdown() {
        if (!dynamicToken || state?.status !== "PAID") {
            return;
        }

        const seconds = Math.max(
            0,
            Math.ceil((qrDeadline - performance.now()) / 1000)
        );

        text("qr-countdown", `${seconds} s`);

        $("qr-progress").value = Math.min(30, seconds);

        if (seconds === 0) {
            clearDynamicPass();
            void refreshState();
        }
    }

    function renderDynamicPass(data) {
        const token = data.dynamic_qr_token;

        const remaining = Number(data.dynamic_qr_expires_in);

        if (
            typeof token !== "string" ||
            !token ||
            !Number.isFinite(remaining) ||
            remaining <= 0
        ) {
            clearDynamicPass();
            return;
        }

        const nextDeadline =
            performance.now() +
            Math.min(remaining, 30) * 1000;

        if (token !== dynamicToken) {
            dynamicToken = token;
            qrDeadline = nextDeadline;

            renderQR("dynamic-qr", token);

        } else {
            qrDeadline = Math.min(qrDeadline, nextDeadline);
        }

        show("dynamic-pass");

        updateCountdown();
    }

    function renderBuyer(data) {
        const digital = data.mode === "DIGITAL_FILE";

        const pending =
            data.status === "CREATED" ||
            data.status === "PENDING_PAYMENT";

        const paid = data.status === "PAID";

        const delivered = data.status === "DELIVERED";
        const expired = data.status === "EXPIRED";

        show("buyer-content");

        show("pending-panel", pending);
        show("paid-panel", paid);
        show("terminal-panel", delivered || expired);

        show("physical-info", !digital && pending);

        show(
            "hash-section",
            digital && Boolean(data.original_file_sha256)
        );

        text("original-hash", data.original_file_sha256);

        void renderPreview(data);

        $("payment-card").classList.toggle(
            "card-paid",
            paid || delivered
        );

        $("payment-card").classList.toggle(
            "card-sealed",
            !paid && !delivered
        );

        $("seal-emblem").classList.toggle(
            "seal-emblem-open",
            paid || delivered
        );

        const headings = {
            CREATED: "Entrega sellada",
            PENDING_PAYMENT: "Esperando confirmación",
            PAID: "Sello roto",
            DELIVERED: "Entrega completada",
            EXPIRED: "Entrega expirada"
        };

        text(
            "payment-heading",
            headings[data.status] || "Consultando estado"
        );

        if (pending) {
            const hasQR = Boolean(data.pey_qr_payload);

            show("payment-qr-panel", hasQR);
            show("create-charge", !hasQR);

            if (hasQR) {
                renderQR("payment-qr", data.pey_qr_payload);
            }

            const paymentURL = safeExternalURL(
                data.pey_payment_url
            );

            setLink("payment-link", paymentURL);
            show("payment-link", Boolean(paymentURL));

            if (simulator && $("simulate-payment")) {
                show(
                    "simulate-payment",
                    data.status === "PENDING_PAYMENT" && hasQR
                );

                text(
                    "simulate-payment",
                    `Simular pago confirmado (${currencyFormatter.format(data.amount_mxn)})`
                );
            }

        } else {
            renderQR("payment-qr", null);
            setLink("payment-link", null);
        }

        show("digital-delivery", paid && digital);
        show("physical-delivery", paid && !digital);

        if (paid && digital) {
            const remaining = Math.max(
                0,
                data.max_downloads - data.download_count
            );

            text(
                "download-counter",
                `${remaining} descargas restantes · ` +
                `${data.download_count} / ${data.max_downloads} utilizadas`
            );

            $("download-progress").max = data.max_downloads;
            $("download-progress").value = data.download_count;

            $("download-original").disabled =
                remaining === 0 || !data.download_token;
        }

        if (paid && !digital) {
            show(
                "handoff-note-panel",
                Boolean(data.handoff_note)
            );

            text("handoff-note", data.handoff_note);

            // Solo mostrar un PIN si el servidor lo proporciona.
            // No derivarlo del QR ni intentar reconstruirlo.
            const pin =
                typeof data.delivery_pin === "string" &&
                /^[0-9]{6}$/.test(data.delivery_pin)
                    ? data.delivery_pin
                    : null;

            show("delivery-pin-panel", Boolean(pin));
            text("delivery-pin", pin);

            renderDynamicPass(data);

        } else {
            text("handoff-note", "");
            text("delivery-pin", "");

            clearDynamicPass();
        }

        if (delivered) {
            alertBox(
                "terminal-panel",
                "La entrega ha sido completada.",
                "success"
            );

        } else if (expired) {
            alertBox(
                "terminal-panel",
                "La vigencia del trato ha terminado. Contacta al vendedor.",
                "warning"
            );
        }
    }

    async function buyerAction(button, endpoint) {
        alertBox("payment-error", "");

        try {
            await busy(button, async () => {
                await api(endpoint, { method: "POST" });
            });

        } catch (error) {
            alertBox("payment-error", errorMessage(error));

        } finally {
            await refreshState();
        }
    }

    function filenameFromDisposition(value) {
        const extended = value.match(
            /filename\*=UTF-8''([^;]+)/i
        );

        const regular = value.match(
            /filename="([^"]+)"|filename=([^;]+)/i
        );

        let filename = "lacre-original";

        if (extended) {
            try {
                filename = decodeURIComponent(extended[1]);
            } catch {
                filename = "lacre-original";
            }

        } else if (regular) {
            filename = regular[1] || regular[2];
        }

        return filename
            .replace(/[\\/:*?"<>|\x00-\x1F\x7F]/g, "_")
            .slice(0, 255) || "lacre-original";
    }

    async function downloadOriginal(button) {
        alertBox("payment-error", "");

        try {
            await busy(button, async () => {
                if (
                    state?.status !== "PAID" ||
                    !state.download_token
                ) {
                    throw new Error(
                        "La descarga todavía no está autorizada."
                    );
                }

                const query = new URLSearchParams({
                    token: state.download_token
                });

                const response = await fetch(
                    `${API}/download?${query}`,
                    {
                        credentials: "same-origin",
                        cache: "no-store",
                        redirect: "error"
                    }
                );

                if (!response.ok) {
                    let message =
                        ERROR_MESSAGES[response.status] ||
                        "No se pudo descargar el archivo.";

                    try {
                        const payload = await response.json();

                        if (
                            response.status < 500 &&
                            typeof payload.detail === "string"
                        ) {
                            message = payload.detail;
                        }
                    } catch {
                        // Se conserva el mensaje HTTP genérico.
                    }

                    throw new ApiError(response.status, message);
                }

                const blob = await response.blob();

                const filename = filenameFromDisposition(
                    response.headers.get("content-disposition") || ""
                );

                const url = URL.createObjectURL(blob);

                const anchor = document.createElement("a");

                anchor.href = url;
                anchor.download = filename;

                document.body.appendChild(anchor);
                anchor.click();
                anchor.remove();

                setTimeout(() => {
                    URL.revokeObjectURL(url);
                }, 30000);

                toast("Archivo original descargado.");
            });

        } catch (error) {
            alertBox("payment-error", errorMessage(error));

        } finally {
            await refreshState();
        }
    }

    function initBuyer() {
        bind("create-charge", "click", (event) => {
            void buyerAction(
                event.currentTarget,
                `${API}/charge`
            );
        });

        if (simulator) {
            bind("simulate-payment", "click", (event) => {
                void buyerAction(
                    event.currentTarget,
                    `${API}/simulate-paid`
                );
            });
        }

        bind("download-original", "click", (event) => {
            void downloadOriginal(event.currentTarget);
        });

        bind("copy-original-hash", "click", () => {
            copy(state?.original_file_sha256);
        });

        bind("copy-dynamic-token", "click", () => {
            if (
                dynamicToken &&
                performance.now() < qrDeadline &&
                state?.status === "PAID"
            ) {
                copy(dynamicToken);
            } else {
                toast("El pase está rotando. Intenta nuevamente.");
            }
        });

        countdownTimer = setInterval(updateCountdown, 250);

        startRealtime();
    }

    // =====================================================
    // Vendedor
    // =====================================================

    function showSellerAuth() {
        authenticated = false;
        lifecycle += 1;
        state = null;

        forensicsActive = false;

        stopRealtime();

        show("seller-dashboard", false);
        show("seller-auth-panel");
        show("forensics-result", false);

        $("forensic-timeline")?.replaceChildren();

        text("chain-message", "");
        text("handoff-message", "");

        $("seller-auth-secret").value = "";
        $("verify-pin").value = "";
        $("verify-qr").value = "";

        $("seller-auth-secret").focus();
    }

    function showSellerDashboard() {
        authenticated = true;
        lifecycle += 1;

        show("seller-auth-panel", false);
        show("seller-dashboard");

        $("seller-auth-secret").value = "";

        startRealtime();
    }

    function renderSeller(data) {
        const physical = data.mode === "PHYSICAL_HANDOFF";

        text(
            "pin-attempts",
            physical ? `${data.pin_attempts} / 5` : "No aplica"
        );

        text(
            "purge-status",
            physical
                ? "No aplica"
                : data.files_purged
                    ? "Purgados"
                    : "Protegidos"
        );

        text(
            "seller-download-count",
            physical
                ? "No aplica"
                : `${data.download_count} / ${data.max_downloads}`
        );

        text(
            "pin-lock-status",
            physical
                ? data.pin_locked
                    ? "Bloqueada"
                    : "Disponible"
                : "No aplica"
        );

        show(
            "handoff-verification",
            physical && data.status === "PAID"
        );

        show("handoff-lock", Boolean(data.pin_locked));

        show("handoff-controls", !data.pin_locked);

        show("seller-delivered", data.status === "DELIVERED");

        if (data.status === "DELIVERED") {
            $("verify-pin").value = "";
            $("verify-qr").value = "";
        }
    }

    function selectHandoffMethod(method) {
        const pin = method === "pin";

        $("tab-pin").setAttribute(
            "aria-selected",
            String(pin)
        );

        $("tab-qr").setAttribute(
            "aria-selected",
            String(!pin)
        );

        show("pin-method", pin);
        show("qr-method", !pin);

        $("verify-pin").disabled = !pin;
        $("verify-pin").required = pin;

        $("verify-qr").disabled = pin;
        $("verify-qr").required = !pin;

        if (pin) {
            $("verify-qr").value = "";
        } else {
            $("verify-pin").value = "";
        }
    }

    function initSeller() {
        const buyerPath = `/d/${dealId}`;

        $("seller-buyer-link").value = new URL(
            buyerPath,
            window.location.origin
        ).href;

        setLink("seller-open-buyer", buyerPath);

        setLink(
            "forensic-certificate",
            `${API}/forensics/certificate`
        );

        bind("seller-copy-link", "click", () => {
            copy($("seller-buyer-link").value);
        });

        bind("seller-auth-form", "submit", async (event) => {
            event.preventDefault();

            const button = event.currentTarget.querySelector(
                'button[type="submit"]'
            );

            alertBox("auth-error", "");

            try {
                await busy(button, async () => {
                    await api(`${API}/seller-auth`, {
                        method: "POST",
                        json: {
                            seller_secret:
                                $("seller-auth-secret").value
                        }
                    });

                    showSellerDashboard();
                    toast("Sesión de vendedor autorizada.");
                });

            } catch (error) {
                alertBox("auth-error", errorMessage(error));

            } finally {
                $("seller-auth-secret").value = "";
            }
        });

        bind("seller-logout", "click", async (event) => {
            try {
                await busy(event.currentTarget, async () => {
                    await api(`${API}/logout`, {
                        method: "POST"
                    });

                    showSellerAuth();

                    toast("Sesión cerrada.");
                });

            } catch (error) {
                alertBox("page-error", errorMessage(error));
            }
        });

        bind("tab-pin", "click", () => {
            selectHandoffMethod("pin");
        });

        bind("tab-qr", "click", () => {
            selectHandoffMethod("qr");
        });

        selectHandoffMethod("pin");

        bind("verify-handoff-form", "submit", async (event) => {
            event.preventDefault();

            const button = event.currentTarget.querySelector(
                'button[type="submit"]'
            );

            alertBox("handoff-message", "");

            try {
                await busy(button, async () => {
                    if (
                        state?.status !== "PAID" ||
                        state?.pin_locked
                    ) {
                        throw new Error(
                            "La entrega no permite verificaciones."
                        );
                    }

                    const usePin =
                        $("tab-pin").getAttribute("aria-selected")
                        === "true";

                    let payload;

                    if (usePin) {
                        const pin = $("verify-pin").value.trim();

                        if (!/^[0-9]{6}$/.test(pin)) {
                            throw new Error(
                                "Ingresa exactamente seis dígitos."
                            );
                        }

                        payload = { pin };

                    } else {
                        const qrToken =
                            $("verify-qr").value.trim();

                        if (!qrToken) {
                            throw new Error(
                                "Ingresa el token dinámico vigente."
                            );
                        }

                        payload = { qr_token: qrToken };
                    }

                    const result = await api(
                        `${API}/verify-handoff`,
                        {
                            method: "POST",
                            json: payload
                        }
                    );

                    const verified =
                        result?.verified === true &&
                        result?.status === "DELIVERED";

                    alertBox(
                        "handoff-message",
                        result?.message ||
                            (
                                verified
                                    ? "Entrega confirmada."
                                    : "Pase no válido."
                            ),
                        verified ? "success" : "error"
                    );
                });

            } catch (error) {
                alertBox(
                    "handoff-message",
                    errorMessage(error)
                );

                if (error instanceof ApiError) {
                    if (error.status === 423) {
                        show("handoff-lock");
                        show("handoff-controls", false);
                    }

                    if (error.status === 401) {
                        showSellerAuth();
                    }
                }

            } finally {
                $("verify-pin").value = "";
                $("verify-qr").value = "";

                await refreshState();

                if (forensicsActive) {
                    void loadForensics();
                }
            }
        });

        bind("verify-chain", "click", async (event) => {
            await busy(event.currentTarget, async () => {
                forensicsActive = true;
                await loadForensics();
            });
        });

        if (authenticated) {
            showSellerDashboard();
        } else {
            showSellerAuth();
        }
    }

    // =====================================================
    // Auditoría forense
    // =====================================================

    function appendTimelineEvent(container, event) {
        const item = document.createElement("li");
        item.className = "timeline-item";

        const heading = document.createElement("h3");

        heading.textContent =
            `${String(event.seq).padStart(2, "0")} · ` +
            String(event.event_type || "EVENTO")
                .replaceAll("_", " ");

        const meta = document.createElement("div");
        meta.className = "timeline-meta";

        meta.textContent =
            `${event.actor_role || "—"} · ` +
            formatDate(event.created_at_utc);

        const summary = document.createElement("p");
        summary.className = "small breakable";
        summary.textContent = event.summary || "";

        const hashRow = document.createElement("div");
        hashRow.className = "timeline-hash";

        const hash = String(event.event_hash || "");

        const hashText = document.createElement("span");

        hashText.textContent = hash.length >= 24
            ? `SHA-256 ${hash.slice(0, 16)}…${hash.slice(-8)}`
            : hash;

        hashText.title = hash;

        const copyButton = document.createElement("button");

        copyButton.type = "button";
        copyButton.className =
            "button button-secondary button-small";

        copyButton.textContent = "Copiar hash";

        copyButton.addEventListener("click", () => {
            copy(hash);
        });

        hashRow.append(hashText, copyButton);

        item.append(heading, meta, summary, hashRow);

        container.appendChild(item);
    }

    function renderForensics(report) {
        const valid = report.chain_valid === true;

        const badge = $("chain-badge");

        badge.className = valid
            ? "badge badge-valid"
            : "badge badge-invalid";

        badge.textContent = valid
            ? "CADENA ÍNTEGRA"
            : "INTEGRIDAD COMPROMETIDA";

        alertBox(
            "chain-message",
            valid
                ? "La secuencia y los hashes registrados superaron la verificación."
                : `Ruptura detectada en secuencia ${report.broken_at_seq ?? "desconocida"}.`,
            valid ? "success" : "error"
        );

        text("event-count", report.total_events);
        text("report-issuer", report.issuer);

        text(
            "verified-at",
            `Verificado: ${formatDate(report.verified_at_utc)}`
        );

        const timeline = $("forensic-timeline");

        const fragment = document.createDocumentFragment();

        for (const event of report.events) {
            appendTimelineEvent(fragment, event);
        }

        timeline.replaceChildren(fragment);

        show("forensics-result");
    }

    function loadForensics() {
        if (!authenticated) {
            return Promise.resolve();
        }

        if (forensicsPromise) {
            forensicsAgain = true;
            return forensicsPromise;
        }

        const generation = lifecycle;

        forensicsPromise = (async () => {
            try {
                const report = await api(`${API}/forensics`);

                if (generation !== lifecycle) {
                    return;
                }

                if (
                    !report ||
                    report.deal_id !== dealId ||
                    !Array.isArray(report.events) ||
                    typeof report.chain_valid !== "boolean"
                ) {
                    throw new Error(
                        "El reporte forense recibido no es válido."
                    );
                }

                renderForensics(report);

                alertBox("forensics-error", "");

            } catch (error) {
                if (generation !== lifecycle) {
                    return;
                }

                show("forensics-result", false);

                alertBox(
                    "forensics-error",
                    errorMessage(error)
                );

                if (
                    error instanceof ApiError &&
                    error.status === 401
                ) {
                    showSellerAuth();
                }

            } finally {
                forensicsPromise = null;

                if (forensicsAgain) {
                    forensicsAgain = false;

                    if (authenticated && forensicsActive) {
                        void loadForensics();
                    }
                }
            }
        })();

        return forensicsPromise;
    }

    // =====================================================
    // Inicialización y ciclo de vida
    // =====================================================

    function cleanup() {
        lifecycle += 1;

        stopRealtime();

        clearInterval(countdownTimer);
        countdownTimer = null;

        if (page === "buyer") {
            clearDynamicPass();
            clearPreview();
            state = null;
        }
    }

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && API) {
            void refreshState();

            if (page === "seller" && forensicsActive) {
                void loadForensics();
            }
        }
    });

    window.addEventListener("pagehide", cleanup);

    window.addEventListener("pageshow", (event) => {
        if (event.persisted) {
            window.location.reload();
        }
    });

    if (page === "index") {
        initIndex();

    } else if (!API) {
        alertBox(
            "page-error",
            "El identificador de la entrega no es válido."
        );

    } else if (page === "buyer") {
        initBuyer();

    } else if (page === "seller") {
        initSeller();
    }

})();