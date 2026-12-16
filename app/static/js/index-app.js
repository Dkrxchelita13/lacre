    // Configuracion inyectada por el servidor (meta tag, compatible con CSP)
    window.LACRE = {
      simulator:
        document.querySelector('meta[name="lacre-simulator"]')?.content === 'true'
    };

    let currentMode = 'digital';
    let currentFile = null;
    let currentFileHash = '';
    let lastCert = null;
    let audioCtx = null;
    let validityTotalHours = 24; // Vigencia por defecto: 24 horas (máx 168h = 7 días, límite del backend)

    // =========================================================================
    // CRONÓMETRO RECTANGULAR DESLIZABLE (TIPO REGLA DE TIEMPO)
    // =========================================================================
    const TICK_STEP_PX = 16;
    const MAX_TIMER_HOURS = 168; // 7 días (ttl_hours del backend: 1–168)

    function buildKitchenTimerScale() {
      const ruler = document.getElementById('kitchen-timer-ruler');
      if (!ruler) return;
      let html = '';
      for (let h = 1; h <= MAX_TIMER_HOURS; h++) {
        const isDay = h % 24 === 0;
        const isMajor = h === 1 || h % 6 === 0;
        const label = isDay ? `${h / 24}d` : (isMajor ? `${h}h` : '');
        html += `
          <div style="width:${TICK_STEP_PX}px" class="shrink-0 h-full flex flex-col items-center justify-between py-1">
            <span class="block w-[1.5px] ${isDay ? 'h-3.5 bg-crimson' : isMajor ? 'h-2.5 bg-ink' : 'h-1.5 bg-muted/60'}"></span>
            <span class="font-mono text-[9px] leading-none ${isDay ? 'font-bold text-crimson' : isMajor ? 'font-semibold text-ink' : 'text-transparent'} select-none">${label || '.'}</span>
            <span class="block w-[1.5px] ${isDay ? 'h-3.5 bg-crimson' : isMajor ? 'h-2.5 bg-ink' : 'h-1.5 bg-muted/60'}"></span>
          </div>
        `;
      }
      ruler.innerHTML = html;
      syncTimerUI(false);
    }

    function formatValidityLabel(hours) {
      if (hours % 24 === 0 && hours >= 24) {
        const d = hours / 24;
        return `${d} ${d === 1 ? 'día' : 'días'} (${hours} h)`;
      }
      return `${hours} ${hours === 1 ? 'hora' : 'horas'}`;
    }

    function syncTimerUI(playTick = false) {
      validityTotalHours = Math.max(1, Math.min(MAX_TIMER_HOURS, Math.round(validityTotalHours)));
      const track = document.getElementById('kitchen-timer-track');
      const ruler = document.getElementById('kitchen-timer-ruler');
      const valInput = document.getElementById('timer-value-input');
      const unitSelect = document.getElementById('timer-unit-select');
      const preview = document.getElementById('timer-expiry-preview');

      if (track && ruler) {
        const centerOffset = track.clientWidth / 2;
        const tickCenter = (validityTotalHours - 1) * TICK_STEP_PX + (TICK_STEP_PX / 2);
        ruler.style.transform = `translate3d(${centerOffset - tickCenter}px, 0, 0)`;
      }

      if (valInput && unitSelect && document.activeElement !== valInput) {
        if (unitSelect.value === 'days') {
          valInput.value = Math.max(1, Math.round(validityTotalHours / 24));
        } else {
          valInput.value = validityTotalHours;
        }
      }

      if (preview) {
        preview.textContent = `Vigencia: ${formatValidityLabel(validityTotalHours)}`;
      }

      if (playTick) {
        playMechanicalClick(760);
      }
    }

    function setTimerHours(hours) {
      const unitSelect = document.getElementById('timer-unit-select');
      if (unitSelect) {
        unitSelect.value = hours >= 72 && hours % 24 === 0 ? 'days' : 'hours';
      }
      validityTotalHours = hours;
      syncTimerUI(true);
    }

    function onTimerInputChange() {
      const valInput = document.getElementById('timer-value-input');
      const unitSelect = document.getElementById('timer-unit-select');
      const raw = parseInt(valInput.value, 10);
      if (isNaN(raw) || raw < 1) return;
      validityTotalHours = unitSelect.value === 'days' ? raw * 24 : raw;
      validityTotalHours = Math.min(MAX_TIMER_HOURS, validityTotalHours);
      syncTimerUI(false);
    }

    function onTimerUnitChange() {
      const valInput = document.getElementById('timer-value-input');
      const unitSelect = document.getElementById('timer-unit-select');
      const raw = parseInt(valInput.value, 10) || 1;
      if (unitSelect.value === 'days') {
        valInput.max = 7;
        valInput.value = Math.max(1, Math.min(7, Math.round(validityTotalHours / 24) || 1));
        validityTotalHours = parseInt(valInput.value, 10) * 24;
      } else {
        valInput.max = 168;
        valInput.value = validityTotalHours;
      }
      syncTimerUI(true);
    }

    (function initTimerDrag() {
      const track = document.getElementById('kitchen-timer-track');
      if (!track) return;
      let isDragging = false;
      let startX = 0;
      let startHours = 24;
      let lastTickHour = 24;

      function onStart(clientX) {
        isDragging = true;
        startX = clientX;
        startHours = validityTotalHours;
        lastTickHour = validityTotalHours;
      }

      function onMove(clientX) {
        if (!isDragging) return;
        const deltaX = startX - clientX;
        const deltaHours = Math.round(deltaX / TICK_STEP_PX);
        const nextHours = Math.max(1, Math.min(MAX_TIMER_HOURS, startHours + deltaHours));
        if (nextHours !== lastTickHour) {
          validityTotalHours = nextHours;
          lastTickHour = nextHours;
          syncTimerUI(true);
        }
      }

      function onEnd() {
        isDragging = false;
      }

      track.addEventListener('mousedown', e => {
        onStart(e.clientX);
      });
      window.addEventListener('mousemove', e => onMove(e.clientX));
      window.addEventListener('mouseup', onEnd);

      track.addEventListener('touchstart', e => {
        if (e.touches.length) onStart(e.touches[0].clientX);
      }, { passive: true });
      window.addEventListener('touchmove', e => {
        if (isDragging && e.touches.length) onMove(e.touches[0].clientX);
      }, { passive: true });
      window.addEventListener('touchend', onEnd);

      track.addEventListener('wheel', e => {
        e.preventDefault();
        const step = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        const dir = step > 0 ? 1 : -1;
        validityTotalHours = Math.max(1, Math.min(MAX_TIMER_HOURS, validityTotalHours + dir));
        syncTimerUI(true);
      }, { passive: false });
    })();

    buildKitchenTimerScale();
    window.addEventListener('resize', () => syncTimerUI(false));
    buildKitchenTimerScale();

    // Micro-clic mecánico sutil con Web Audio API
    function playMechanicalClick(pitch = 520) {
      try {
        if (!audioCtx) {
          const AudioContextClass = window.AudioContext || window.webkitAudioContext;
          if (!AudioContextClass) return;
          audioCtx = new AudioContextClass();
        }
        if (audioCtx.state === 'suspended') {
          audioCtx.resume();
        }
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(pitch, audioCtx.currentTime);
        osc.frequency.exponentialRampToValueAtTime(110, audioCtx.currentTime + 0.028);

        gain.gain.setValueAtTime(0.06, audioCtx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.028);

        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start();
        osc.stop(audioCtx.currentTime + 0.03);
      } catch (err) {}
    }

    // Switch mecánico con LERP + Squash & Stretch con rebote elástico
    function createLerpSwitch(housingId, thumbId, getActiveBtnFn) {
      const state = {
        x: 0,
        w: 0,
        targetX: 0,
        targetW: 0,
        bouncePhase: 0,
        bounceAmp: 0,
        wasMoving: false,
        initialized: false
      };

      function measure(snap = false) {
        const housing = document.getElementById(housingId);
        const btn = getActiveBtnFn();
        if (!housing || !btn || btn.offsetWidth === 0) return;

        state.targetX = btn.offsetLeft - 3;
        state.targetW = btn.offsetWidth;

        if (!state.initialized || snap) {
          state.x = state.targetX;
          state.w = state.targetW;
          state.bounceAmp = 0;
          state.wasMoving = false;
          state.initialized = true;
        } else if (Math.abs(state.targetX - state.x) > 1) {
          state.wasMoving = true;
          state.bounceAmp = 0;
        }
      }

      function tick() {
        const thumb = document.getElementById(thumbId);
        if (thumb && state.initialized) {
          const factor = 0.22;
          const prevX = state.x;
          state.x += (state.targetX - state.x) * factor;
          state.w += (state.targetW - state.w) * factor;

          const dist = Math.abs(state.targetX - state.x);
          const velocity = Math.abs(state.x - prevX);

          if (state.wasMoving && dist < 1.2) {
            state.wasMoving = false;
            state.bouncePhase = 0;
            state.bounceAmp = 0.06;
          }

          if (dist < 0.04) state.x = state.targetX;
          if (Math.abs(state.targetW - state.w) < 0.04) state.w = state.targetW;

          const velFactor = Math.min(velocity * 0.011, 0.13);
          let scaleX = 1 + velFactor;
          let scaleY = 1 - velFactor * 0.45;

          if (state.bounceAmp > 0.001) {
            state.bouncePhase += 0.48;
            state.bounceAmp *= 0.84;
            const wave = Math.cos(state.bouncePhase) * state.bounceAmp;
            scaleX -= wave * 0.5;
            scaleY += wave * 1.05;
          }

          thumb.style.width = `${state.w.toFixed(2)}px`;
          thumb.style.transform = `translate3d(${state.x.toFixed(2)}px, 0, 0) scale(${scaleX.toFixed(4)}, ${scaleY.toFixed(4)})`;
        }
        requestAnimationFrame(tick);
      }

      requestAnimationFrame(tick);
      return { measure };
    }

    const modeSwitch = createLerpSwitch(
      'mode-housing',
      'mode-thumb',
      () => document.getElementById(currentMode === 'digital' ? 'mode-tab-digital' : 'mode-tab-fisica')
    );

    requestAnimationFrame(() => modeSwitch.measure(true));
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => modeSwitch.measure(true));
    }
    window.addEventListener('load', () => modeSwitch.measure(true));
    window.addEventListener('resize', () => modeSwitch.measure(true));

    function showToast(msg) {
      const box = document.getElementById('toast-box');
      document.getElementById('toast-msg').textContent = msg;
      box.classList.remove('hidden');
      box.classList.add('flex');
      clearTimeout(window._t);
      window._t = setTimeout(() => {
        box.classList.add('hidden');
        box.classList.remove('flex');
      }, 2800);
    }

    function adjustAmount(inputId, delta) {
      const input = document.getElementById(inputId);
      if (!input) return;
      const raw = parseFloat(input.value);
      const current = isNaN(raw) ? 0.01 : raw;
      let next;
      if (delta > 0 && Math.abs(current - 0.01) < 0.001) {
        next = 1.00;
      } else {
        next = Math.max(0.01, Math.round((current + delta) * 100) / 100);
      }
      input.value = next.toFixed(2);
      playMechanicalClick(delta > 0 ? 640 : 440);
    }

    function selectMode(mode) {
      const changed = currentMode !== mode;
      currentMode = mode;
      const tabDig = document.getElementById('mode-tab-digital');
      const tabFis = document.getElementById('mode-tab-fisica');
      const panDig = document.getElementById('panel-archivo-digital');
      const panFis = document.getElementById('panel-entrega-fisica');
      const noteDig = document.getElementById('digital-helper-note');

      if (mode === 'digital') {
        tabDig.className = 'mech-switch-btn text-[11px] sm:text-xs px-3 sm:px-4 py-1.5 font-semibold text-onaccent';
        tabFis.className = 'mech-switch-btn text-[11px] sm:text-xs px-3 sm:px-4 py-1.5 font-medium text-ink hover:text-crimson';
        panDig.classList.remove('hidden');
        noteDig.classList.remove('hidden');
        panFis.classList.add('hidden');
      } else {
        tabFis.className = 'mech-switch-btn text-[11px] sm:text-xs px-3 sm:px-4 py-1.5 font-semibold text-onaccent';
        tabDig.className = 'mech-switch-btn text-[11px] sm:text-xs px-3 sm:px-4 py-1.5 font-medium text-ink hover:text-crimson';
        panFis.classList.remove('hidden');
        panDig.classList.add('hidden');
        noteDig.classList.add('hidden');
      }

      modeSwitch.measure(false);
      if (changed) playMechanicalClick(620);
    }

    async function computeBufferSHA256(buf) {
      const hashBuf = await crypto.subtle.digest('SHA-256', buf);
      return Array.from(new Uint8Array(hashBuf))
        .map(b => b.toString(16).padStart(2, '0'))
        .join('');
    }

    async function computeTextSHA256(str) {
      return computeBufferSHA256(new TextEncoder().encode(str));
    }

    function formatBytes(bytes) {
      if (!bytes) return '0 B';
      const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
      const i = Math.floor(Math.log(bytes) / Math.log(1024));
      return `${(bytes / Math.pow(1024, i)).toFixed(2)} ${sizes[i]}`;
    }

    async function handleFileSelect(e) {
      const file = e.target.files[0];
      if (!file) return;
      const allowed = ['image/png', 'image/jpeg', 'application/pdf'];
      if (!allowed.includes(file.type)) {
        showToast('Formato no válido. Usa PNG, JPG o PDF.');
        return;
      }

      currentFile = file;
      const ext = file.name.split('.').pop().toUpperCase();
      document.getElementById('file-ext-tag').textContent = ext;
      document.getElementById('file-name-label').textContent = file.name;
      document.getElementById('file-size-label').textContent = formatBytes(file.size);
      document.getElementById('file-hash-label').textContent = 'Calculando...';

      document.getElementById('dropzone-empty').classList.add('hidden');
      document.getElementById('dropzone-filled').classList.remove('hidden');

      const buf = await file.arrayBuffer();
      currentFileHash = await computeBufferSHA256(buf);
      document.getElementById('file-hash-label').textContent = currentFileHash;
    }

    async function loadDemoFile() {
      // Genera un PNG REAL vía canvas: el backend valida los bytes mágicos
      // del archivo, un objeto simulado no serviría para el multipart.
      const canvas = document.createElement('canvas');
      canvas.width = 800;
      canvas.height = 1000;
      const ctx = canvas.getContext('2d');

      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = '#9E1B1E';
      ctx.fillRect(0, 0, canvas.width, 12);
      ctx.fillStyle = '#1c1c1c';
      ctx.font = 'bold 34px monospace';
      ctx.fillText('LACRE · ARCHIVO DE PRUEBA', 60, 110);
      ctx.font = '20px monospace';
      const lines = [
        'Convenio confidencial 2026',
        '',
        `Generado: ${new Date().toISOString()}`,
        `Semilla: LACRE-DEMO-${Date.now()}`,
        '',
        'Este archivo existe solo para probar el',
        'flujo de sellado digital de Lacre.',
        '',
        'Si puedes leer esto, el archivo es valido.'
      ];
      lines.forEach((line, i) => ctx.fillText(line, 60, 180 + i * 34));

      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      const file = new File([blob], 'convenio_confidencial_2026.png', { type: 'image/png' });
      await handleFileSelect({ target: { files: [file] } });
      showToast('Archivo de prueba cargado');
    }

    function clearSelectedFile(e) {
      e.stopPropagation();
      currentFile = null;
      currentFileHash = '';
      document.getElementById('digital-file-input').value = '';
      document.getElementById('dropzone-filled').classList.add('hidden');
      document.getElementById('dropzone-empty').classList.remove('hidden');
    }

    // Drag & drop
    const dz = document.getElementById('digital-dropzone');
    dz.addEventListener('dragover', e => {
      e.preventDefault();
      dz.classList.add('border-crimson');
    });
    dz.addEventListener('dragleave', () => dz.classList.remove('border-crimson'));
    dz.addEventListener('drop', e => {
      e.preventDefault();
      dz.classList.remove('border-crimson');
      if (e.dataTransfer.files.length) {
        handleFileSelect({ target: { files: e.dataTransfer.files } });
      }
    });

    function appendPhysicalSubpanel() {
      const container = document.getElementById('phys-extra-inputs');
      const fs = document.createElement('fieldset');
      fs.className = 'tui-subpanel';
      fs.innerHTML = `
        <legend>Input 2</legend>
        <div class="flex items-center gap-2">
          <input
            type="text"
            placeholder="Dato adicional de entrega o receptor"
            class="flex-1 font-mono text-xs text-ink bg-transparent focus:outline-none placeholder:text-muted/60"
          />
          <button
            type="button"
            data-action="remove-extra"
            class="font-mono text-xs text-muted hover:text-crimson px-1.5 cursor-pointer"
            title="Eliminar"
          >
            ×
          </button>
        </div>
      `;
      container.appendChild(fs);
      fs.querySelector('input').focus();
    }

    // =========================================================================
    // API REAL: helpers
    // =========================================================================
    async function api(path, options = {}) {
      const method = (options.method || 'GET').toUpperCase();
      const headers = new Headers({ 'Accept': 'application/json' });
      const request = {
        method,
        headers,
        credentials: 'same-origin',
        cache: 'no-store'
      };

      if (method === 'POST') headers.set('X-Lacre-CSRF', '1');
      if (options.form) request.body = options.form;

      const response = await fetch(path, request);
      const contentType = response.headers.get('content-type') || '';
      const data = contentType.includes('application/json') ? await response.json() : null;

      if (!response.ok) {
        const detail = data && data.detail;
        const message =
          (typeof detail === 'string' && detail) ||
          (detail && detail.message) ||
          `La solicitud fallo (${response.status}).`;
        throw new Error(message);
      }
      return data;
    }

    // '25' | '25.5' | '25.50' -> 2500 | 2550 | 2550 centavos; 0 si es invalido
    function mxnToCents(value) {
      const match = String(value || '').trim().match(/^(\d+)(?:[.,](\d{1,2}))?$/);
      if (!match) return 0;
      const cents = BigInt(match[1]) * 100n + BigInt(((match[2] || '') + '0').slice(0, 2));
      if (cents < 1n || cents > 2147483647n) return 0;
      return Number(cents);
    }

    async function stampSeal() {
      const btn = document.getElementById('stamp-btn');
      if (btn.disabled) return;

      let form = null;
      let amountCents = 0;
      let dealTitle = '';
      let extras = [];

      if (currentMode === 'digital') {
        const title = document.getElementById('digital-title-input').value.trim();
        const desc = document.getElementById('digital-desc-input').value.trim();

        if (!title) {
          showToast('Ponle un titulo al trato.');
          document.getElementById('digital-title-input').focus();
          return;
        }
        if (!currentFile) {
          showToast('Sube un archivo (PNG, JPG o PDF) primero.');
          return;
        }
        amountCents = mxnToCents(document.getElementById('digital-amount-input').value);
        if (!amountCents) {
          showToast('Define un monto valido en MXN (min $0.01).');
          document.getElementById('digital-amount-input').focus();
          return;
        }

        dealTitle = title;
        form = new FormData();
        form.append('title', title);
        form.append('mode', 'DIGITAL_FILE');
        form.append('amount_cents', String(amountCents));
        if (desc) form.append('description', desc);
        form.append('ttl_hours', String(validityTotalHours));
        form.append('file', currentFile, currentFile.name);

        if (desc) extras.push(`Descripción: ${desc}`);
      } else {
        const item = document.getElementById('phys-input-1').value.trim();
        const addr = document.getElementById('phys-input-2a').value.trim();
        const dest = document.getElementById('phys-input-2b').value.trim();

        if (!item || !addr) {
          showToast('Completa Input (el articulo) e Input 2 (la direccion).');
          return;
        }
        amountCents = mxnToCents(document.getElementById('phys-amount-input').value);
        if (!amountCents) {
          showToast('Define un monto valido en MXN (min $0.01).');
          document.getElementById('phys-amount-input').focus();
          return;
        }

        extras = Array.from(document.querySelectorAll('#phys-extra-inputs input'))
          .map(i => i.value.trim())
          .filter(Boolean);

        // El backend exige handoff_note en entregas fisicas (<= 4000 chars)
        const noteParts = [`Articulo: ${item}`, `Direccion o punto de encuentro: ${addr}`];
        if (dest) noteParts.push(`Receptor: ${dest}`);
        extras.forEach(x => noteParts.push(x));
        const handoffNote = noteParts.join('\n').slice(0, 4000);

        dealTitle = item.slice(0, 120);
        form = new FormData();
        form.append('title', dealTitle);
        form.append('mode', 'PHYSICAL_HANDOFF');
        form.append('amount_cents', String(amountCents));
        form.append('ttl_hours', String(validityTotalHours));
        form.append('handoff_note', handoffNote);
      }

      btn.disabled = true;
      btn.textContent = 'Sellando...';

      try {
        const created = await api('/api/deals', { method: 'POST', form });

        // Genera el cobro: payload QR CoDi + enlace de pago
        let charge = null;
        try {
          charge = await api(`/api/deals/${created.deal_id}/charge`, { method: 'POST' });
        } catch {
          // Sin cobro generable mostraremos el certificado sin seccion de pago
        }

        const isDigital = currentMode === 'digital';
        const fileName = isDigital && currentFile ? currentFile.name : '';
        const now = new Date().toLocaleString('es-MX', {
          day: '2-digit',
          month: 'short',
          year: 'numeric',
          hour: '2-digit',
          minute: '2-digit'
        }) + ' CST';

        // Hash visible: el del archivo real (digital) o una huella del trato
        let hash = currentFileHash;
        if (!isDigital) {
          hash = await computeTextSHA256(`${dealTitle}|${created.deal_id}|${now}`);
        }

        lastCert = {
          dealId: created.deal_id,
          mode: isDigital ? 'Archivo digital' : 'Entrega Física',
          detail: isDigital && fileName ? `${dealTitle} (${fileName})` : dealTitle,
          amount: (amountCents / 100).toFixed(2),
          validity: formatValidityLabel(validityTotalHours),
          hash,
          date: now,
          extras,
          secret: created.seller_secret,
          buyerUrl: created.buyer_url,
          sellerUrl: created.seller_url,
          chargeQrPayload: charge ? (charge.qr_payload || '') : '',
          chargePaymentUrl: charge ? (charge.payment_url || '') : '',
          chargeSimulated: charge ? Boolean(charge.simulated) : false
        };

        openCertModal(lastCert);
        playMechanicalClick(640);
        showToast('Trato sellado. Guarda el secreto de vendedor.');
      } catch (err) {
        showToast(err.message || 'No fue posible sellar el trato.');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Sellar documento / custodia →';
      }
    }

    function openCertModal(rec) {
      document.getElementById('cert-date-txt').textContent = rec.date;
      document.getElementById('cert-mode-txt').textContent = rec.mode;
      document.getElementById('cert-detail-txt').textContent = rec.detail;
      document.getElementById('cert-amount-txt').textContent = `$${rec.amount} MXN`;
      document.getElementById('cert-validity-txt').textContent = rec.validity || '24 horas';
      document.getElementById('cert-hash-txt').textContent = rec.hash;
      document.getElementById('cert-secret-txt').textContent = rec.secret || '—';

      // QR real: apunta al enlace del comprador (la entrada de la custodia)
      renderQR(document.getElementById('cert-qr-container'), rec.buyerUrl || rec.hash, 176);

      renderPayment(rec);

      const box = document.getElementById('cert-extras-box');
      const ul = document.getElementById('cert-extras-ul');
      if (rec.extras && rec.extras.length) {
        ul.replaceChildren();
        rec.extras.forEach(x => {
          const li = document.createElement('li');
          li.textContent = x;
          ul.appendChild(li);
        });
        box.classList.remove('hidden');
      } else {
        box.classList.add('hidden');
      }

      const m = document.getElementById('modal-cert');
      const card = document.getElementById('modal-cert-card');
      m.classList.remove('hidden');
      m.classList.add('flex');
      card.classList.remove('animate-modal-squash');
      void card.offsetWidth;
      card.classList.add('animate-modal-squash');
    }

    // Seccion de pago: QR CoDi, enlace y (solo en desarrollo) simulador
    function renderPayment(rec) {
      const badge = document.getElementById('pay-status-badge');
      const qr = document.getElementById('pay-qr-container');
      const help = document.getElementById('pay-help-txt');
      const link = document.getElementById('pay-link');
      const simBtn = document.getElementById('pay-sim-btn');

      qr.replaceChildren();
      link.classList.add('hidden');
      link.href = '#';
      simBtn.classList.add('hidden');
      simBtn.disabled = false;
      badge.textContent = '—';
      badge.className = 'font-mono text-[10px] sm:text-[11px] font-semibold px-2 py-0.5 rounded-[4px] border border-borderline text-muted';

      if (!rec.chargeQrPayload) {
        badge.textContent = 'Cobro no disponible';
        help.textContent = 'No fue posible generar el cobro en este momento. Reintenta desde el panel del vendedor.';
        return;
      }

      badge.textContent = 'Pago pendiente';
      help.textContent = 'Escanea este QR con la app de tu banco (CoDi) o abre el enlace de pago. El sello se activa al confirmarse el pago.';
      renderQR(qr, rec.chargeQrPayload, 128);

      if (rec.chargePaymentUrl) {
        link.href = rec.chargePaymentUrl;
        link.classList.remove('hidden');
      }
      if (window.LACRE && window.LACRE.simulator && rec.chargeSimulated) {
        simBtn.classList.remove('hidden');
      }
    }

    async function simulatePayment() {
      if (!lastCert || !lastCert.dealId) return;
      const btn = document.getElementById('pay-sim-btn');
      btn.disabled = true;
      try {
        await api(`/api/deals/${lastCert.dealId}/simulate-paid`, { method: 'POST' });

        const badge = document.getElementById('pay-status-badge');
        badge.textContent = 'Pagado ✓';
        badge.className = 'font-mono text-[10px] sm:text-[11px] font-semibold px-2 py-0.5 rounded-[4px] border border-crimson bg-crimson-tint text-crimson';
        document.getElementById('pay-help-txt').textContent =
          'Pago confirmado (simulador local). El sello esta activo: comparte el enlace del comprador.';
        btn.classList.add('hidden');

        playMechanicalClick(600);
        showToast('Pago simulado confirmado');
      } catch (err) {
        btn.disabled = false;
        showToast(err.message || 'No fue posible simular el pago.');
      }
    }

    // Copia el texto de un elemento al portapapeles
    async function copyText(id) {
      const el = document.getElementById(id);
      if (!el) return;
      const text = (el.textContent || '').trim();
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      }
      playMechanicalClick(600);
      showToast('Copiado al portapapeles');
    }

    function copySecret() {
      copyText('cert-secret-txt');
    }

    // Resuelve un token CSS (--c-*) a un color rgb() usable en canvas/SVG
    function cssVar(name) {
      const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return `rgb(${v.split(/\s+/).join(',')})`;
    }

    // Tema claro/oscuro: d.color.* (default) <-> l.color.* del design system
    function applyTheme(theme) {
      if (theme === 'light') {
        document.documentElement.setAttribute('data-theme', 'light');
      } else {
        document.documentElement.removeAttribute('data-theme');
      }
      const moon = document.getElementById('icon-moon');
      const sun = document.getElementById('icon-sun');
      if (moon && sun) {
        moon.classList.toggle('hidden', theme !== 'light');
        sun.classList.toggle('hidden', theme === 'light');
      }
      try { localStorage.setItem('lacre-theme', theme); } catch (e) {}
    }

    function toggleTheme() {
      const current = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
      applyTheme(current === 'light' ? 'dark' : 'light');
      // Los QR reales usan tinta oscura sobre blanco fijo: no requieren
      // re-renderizado al cambiar de tema.
    }

    // Aplica el tema guardado (el script va al final del body: el DOM ya existe)
    (function () {
      let saved = 'dark';
      try { saved = localStorage.getItem('lacre-theme') || 'dark'; } catch (e) {}
      applyTheme(saved === 'light' ? 'light' : 'dark');
    })();

    // QR real con la libreria local (qrcode.min.js); siempre sobre fondo
    // blanco con tinta oscura para que sea escaneable en cualquier tema
    function renderQR(container, text, size = 176) {
      if (!container) return;
      container.replaceChildren();
      if (!text || typeof window.QRCode !== 'function') {
        container.textContent = 'Generador QR no disponible.';
        return;
      }
      try {
        new window.QRCode(container, {
          text: String(text),
          width: size,
          height: size,
          colorDark: '#202322',
          colorLight: '#FFFFFF',
          correctLevel: window.QRCode.CorrectLevel.M
        });
      } catch {
        container.textContent = 'No fue posible generar el QR.';
      }
    }

    function getSharePayload() {
      if (!lastCert || !lastCert.buyerUrl) return { url: 'https://lacre.mx', text: '' };
      const text = `Sello Lacre (${lastCert.mode}) · Monto: $${lastCert.amount} MXN · Entrega y verificacion: ${lastCert.buyerUrl}`;
      return { url: lastCert.buyerUrl, text };
    }

    function shareQR(platform) {
      if (!lastCert) return;
      const { url, text } = getSharePayload();
      playMechanicalClick(680);

      let shareUrl = '';
      if (platform === 'whatsapp') {
        shareUrl = `https://api.whatsapp.com/send?text=${encodeURIComponent(text)}`;
      } else if (platform === 'facebook') {
        shareUrl = `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}&quote=${encodeURIComponent(text)}`;
      } else if (platform === 'x') {
        shareUrl = `https://twitter.com/intent/tweet?text=${encodeURIComponent(text)}`;
      }

      window.open(shareUrl, '_blank', 'noopener,noreferrer');
      showToast(`Abriendo ${platform === 'x' ? 'X' : platform.charAt(0).toUpperCase() + platform.slice(1)}...`);
    }

    function closeCertModal() {
      const m = document.getElementById('modal-cert');
      m.classList.add('hidden');
      m.classList.remove('flex');
    }

    function copyCertificate() {
      if (!lastCert) return;
      const { text } = getSharePayload();
      const ta = document.createElement('textarea');
      ta.value = `${text} | SHA-256: ${lastCert.hash}`;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      playMechanicalClick(600);
      showToast('Enlace y datos copiados al portapapeles');
    }

    function saveQRImage() {
      if (!lastCert) return;
      const qrCanvas = document.querySelector('#cert-qr-container canvas');
      if (!qrCanvas) return;

      const canvas = document.createElement('canvas');
      canvas.width = 600;
      canvas.height = 680;
      const ctx = canvas.getContext('2d');

      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = cssVar('--c-ink');
      ctx.lineWidth = 4;
      ctx.strokeRect(16, 16, canvas.width - 32, canvas.height - 32);
      ctx.drawImage(qrCanvas, 80, 56, 440, 440);

      ctx.textAlign = 'center';
      ctx.fillStyle = '#202322';
      ctx.font = 'bold 26px monospace';
      ctx.fillText(`LACRE · $${lastCert.amount} MXN`, canvas.width / 2, 548);

      ctx.fillStyle = '#5c5c5c';
      ctx.font = '18px monospace';
      ctx.fillText(`${lastCert.mode} · ${lastCert.date}`, canvas.width / 2, 586);

      ctx.fillStyle = '#9E1B1E';
      ctx.font = '14px monospace';
      ctx.fillText(`SHA-256: ${lastCert.hash.slice(0, 28)}...`, canvas.width / 2, 622);

      const a = document.createElement('a');
      a.href = canvas.toDataURL('image/png');
      a.download = `LACRE-${lastCert.dealId || 'sello'}.png`;
      a.click();
      playMechanicalClick(650);
      showToast('Imagen QR guardada');
    }

    function openAboutModal() {
      const m = document.getElementById('modal-about');
      const card = document.getElementById('modal-about-card');
      m.classList.remove('hidden');
      m.classList.add('flex');
      card.classList.remove('animate-modal-squash');
      void card.offsetWidth;
      card.classList.add('animate-modal-squash');
    }

    function closeAboutModal() {
      const m = document.getElementById('modal-about');
      m.classList.add('hidden');
      m.classList.remove('flex');
    }
  
    // =========================================================================
    // Cableado de eventos: sin handlers inline (CSP script-src 'self')
    // =========================================================================
    const fileInputEl = document.getElementById('digital-file-input');
    if (fileInputEl) fileInputEl.addEventListener('change', handleFileSelect);

    const timerValEl = document.getElementById('timer-value-input');
    if (timerValEl) timerValEl.addEventListener('input', onTimerInputChange);

    const timerUnitEl = document.getElementById('timer-unit-select');
    if (timerUnitEl) timerUnitEl.addEventListener('change', onTimerUnitChange);

    const LACRE_ACTIONS = {
      'noop': (el, e) => e.preventDefault(),
      'toggle-theme': () => toggleTheme(),
      'open-about': () => openAboutModal(),
      'close-about': () => closeAboutModal(),
      'close-cert': () => closeCertModal(),
      'select-mode': el => selectMode(el.dataset.arg),
      'pick-file': () => document.getElementById('digital-file-input').click(),
      'load-demo': () => loadDemoFile(),
      'clear-file': (el, e) => clearSelectedFile(e),
      'adjust-amount': el => adjustAmount(el.dataset.arg, Number(el.dataset.delta)),
      'append-phys': () => appendPhysicalSubpanel(),
      'set-timer': el => setTimerHours(Number(el.dataset.arg)),
      'stamp': () => stampSeal(),
      'copy-secret': () => copySecret(),
      'simulate-pay': () => simulatePayment(),
      'share': el => shareQR(el.dataset.arg),
      'copy-text': el => copyText(el.dataset.arg),
      'copy-cert': () => copyCertificate(),
      'save-qr': () => saveQRImage(),
      'remove-extra': el => {
        const fs = el.closest('fieldset');
        if (fs) fs.remove();
      }
    };

    document.addEventListener('click', e => {
      if (!(e.target instanceof Element)) return;
      const el = e.target.closest('[data-action]');
      if (!el) return;
      const handler = LACRE_ACTIONS[el.dataset.action];
      if (handler) handler(el, e);
    });
