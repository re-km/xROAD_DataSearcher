// 踏査記録表の入力画面（iPhone持ち出し版）とサーバー同期。
// 入力はその場でiPhone内（IndexedDB）へ自動保存し、通信できるときに /api/surveys/save へ送る。
// 依存: window.xrdsSurveyForms（様式定義）、window.xrdsOffline（端末保存）
(function () {
    const forms = window.xrdsSurveyForms;
    const SAVE_DELAY_MS = 500;
    const SYNC_DELAY_MS = 2500;
    const FETCH_TIMEOUT_MS = 12000;

    let overlay = null;
    let current = null; // { record, project, feature, index, serverChecked }
    let saveTimer = null;
    let syncTimer = null;
    let savePromise = Promise.resolve();
    let syncInFlight = false;
    let lastSyncMessage = '';
    let chooserResolve = null;

    function sameFacility(a, b) {
        return Boolean(a && b) && a.projectKey === b.projectKey && a.facilityRef === b.facilityRef;
    }
    // 端末への書き込みは必ずこの順番待ちを通す（入力保存と送信結果の書き込みが追い越し合わないように）。
    function enqueueWrite(task) {
        const run = savePromise.then(task);
        savePromise = run.catch(() => {});
        return run;
    }

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
    }
    function formatTime(value) {
        const date = new Date(value);
        if (!Number.isFinite(date.getTime())) return '';
        return date.toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit' });
    }
    function splitProjectKey(projectKey) {
        const [nendo, ...rest] = String(projectKey || '').split('::');
        return { nendo, gyomu: rest.join('::') };
    }
    function isOnline() {
        return typeof navigator === 'undefined' || navigator.onLine !== false;
    }
    function displayValue(value) {
        if (Array.isArray(value)) return value.join('、');
        if (value === true) return 'あり';
        if (value && typeof value === 'object') {
            if (Number.isFinite(value.lat) && Number.isFinite(value.lng)) return `${value.lat}, ${value.lng}`;
            return JSON.stringify(value);
        }
        return String(value ?? '');
    }
    function notifyChanged(record) {
        window.dispatchEvent(new CustomEvent('xrds-survey-changed', {
            detail: { projectKey: record.projectKey, facilityRef: record.facilityRef, status: record.status, dirty: Boolean(record.dirty) },
        }));
    }

    async function fetchWithTimeout(url, options = {}) {
        const controller = typeof AbortController === 'function' ? new AbortController() : null;
        const timer = controller ? setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS) : null;
        try {
            return await fetch(url, { ...options, signal: controller?.signal, cache: 'no-store' });
        } finally {
            if (timer) clearTimeout(timer);
        }
    }

    // ---- 端末保存 ----
    function queueSave() {
        if (saveTimer) clearTimeout(saveTimer);
        setSaveState('入力中…');
        saveTimer = setTimeout(() => { saveTimer = null; flushSave(); }, SAVE_DELAY_MS);
    }
    function flushSave() {
        if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
        if (!current) return savePromise;
        const captured = current.record;
        return enqueueWrite(async () => {
            // 送信結果（serverRevision等）が先に反映されていれば、その最新の記録を書く
            const record = sameFacility(current?.record, captured) ? current.record : captured;
            try {
                await window.xrdsOffline.saveSurvey(record);
                if (sameFacility(current?.record, record)) setSaveState(saveStateText(record));
                notifyChanged(record);
                if (record.dirty) scheduleSync();
            } catch (error) {
                setSaveState(`端末に保存できません: ${error.message}`, true);
            }
        });
    }
    function updateRecord(nextRecord, { rerender = false } = {}) {
        if (!current) return;
        current.record = nextRecord;
        queueSave();
        if (rerender) renderBody(); else refreshFieldStates();
    }

    // ---- サーバー同期 ----
    function scheduleSync() {
        if (syncTimer) clearTimeout(syncTimer);
        syncTimer = setTimeout(() => { syncTimer = null; syncAll({ quiet: true }); }, SYNC_DELAY_MS);
    }

    // 1件送る。戻り値: 'sent' | 'conflict' | 'offline' | 'error'
    async function syncRecord(record) {
        const { nendo, gyomu } = splitProjectKey(record.projectKey);
        const sentUpdatedAt = record.updatedAt;
        let response;
        try {
            response = await fetchWithTimeout('/api/surveys/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ nendo, gyomu, record, base_revision: record.serverRevision || null }),
            });
        } catch (error) {
            return { result: 'offline', message: '会社のサーバーに接続できません' };
        }
        if (response.status === 409) {
            const payload = await response.json().catch(() => ({}));
            await enqueueWrite(async () => {
                const isCurrent = sameFacility(current?.record, record);
                const base = isCurrent ? current.record : (await window.xrdsOffline.getSurvey(record.projectKey, record.facilityRef) || record);
                const conflicted = { ...base, conflict: payload.current || null };
                if (isCurrent) current.record = conflicted;
                await window.xrdsOffline.saveSurvey(conflicted);
                notifyChanged(conflicted);
                if (isCurrent) { renderBanner(); renderSyncState(); }
            });
            return { result: 'conflict', message: payload.error || '別の端末で更新されています' };
        }
        if (!response.ok) {
            const text = await response.text().catch(() => '');
            // Tailscale等の中継が返すエラーページ（会社PCのサーバー停止中など）は、つながらない扱いにして後で再送する
            if (/<html|<!doctype/i.test(text) || [404, 502, 504].includes(response.status)) {
                return { result: 'offline', message: `会社のサーバーに接続できません（HTTP ${response.status}）` };
            }
            if (response.status === 503) return { result: 'offline', message: text.slice(0, 120) || '会社の保存先フォルダに接続できません' };
            if (response.status === 401) return { result: 'error', message: '認証が必要です。画面を開き直してから、もう一度送信してください' };
            return { result: 'error', message: text.slice(0, 200) || `送信できません（${response.status}）` };
        }
        const payload = await response.json();
        const saved = payload.record || {};
        await enqueueWrite(async () => {
            const isCurrent = sameFacility(current?.record, record);
            const base = isCurrent ? current.record : (await window.xrdsOffline.getSurvey(record.projectKey, record.facilityRef) || record);
            // 送信中に入力が続いた場合は、その入力を未送信のまま残す
            const merged = {
                ...base,
                serverRevision: saved.serverRevision,
                syncedAt: new Date().toISOString(),
                dirty: base.updatedAt !== sentUpdatedAt,
                conflict: null,
            };
            if (isCurrent) current.record = merged;
            await window.xrdsOffline.saveSurvey(merged);
            notifyChanged(merged);
            if (isCurrent) { renderSyncState(); setSaveState(saveStateText(merged)); }
        });
        return { result: 'sent' };
    }

    async function syncAll({ quiet = false } = {}) {
        if (syncInFlight) return { sent: 0, pending: await pendingCount() };
        if (!window.xrdsOffline?.listSurveys) return { sent: 0, pending: 0 };
        syncInFlight = true;
        let sent = 0;
        let lastFailure = null;
        try {
            await flushSave();
            const records = (await window.xrdsOffline.listSurveys()).filter(record => record.dirty && !record.conflict);
            for (const record of records) {
                const outcome = await syncRecord(record);
                if (outcome.result === 'sent') sent++;
                else {
                    lastFailure = outcome;
                    if (outcome.result === 'offline') break;
                }
            }
        } catch (error) {
            lastFailure = { result: 'error', message: error.message };
        } finally {
            syncInFlight = false;
        }
        const pending = await pendingCount();
        if (lastFailure) {
            lastSyncMessage = lastFailure.result === 'offline'
                ? `未送信 ${pending}件（${lastFailure.message}。つながったら自動で送ります）`
                : `未送信 ${pending}件（${lastFailure.message}）`;
        } else {
            lastSyncMessage = sent ? `${sent}件を会社のサーバーへ送信しました` : (pending ? `未送信 ${pending}件` : 'すべて送信済み');
        }
        renderSyncState(Boolean(lastFailure));
        updateSyncButton(pending);
        if (!quiet && lastFailure && lastFailure.result !== 'offline') alert(lastSyncMessage);
        return { sent, pending, failure: lastFailure };
    }

    async function pendingCount() {
        if (!window.xrdsOffline?.listSurveys) return 0;
        try {
            return (await window.xrdsOffline.listSurveys()).filter(record => record.dirty || record.conflict).length;
        } catch (error) {
            return 0;
        }
    }
    function updateSyncButton(count) {
        const button = document.getElementById('survey-sync-btn');
        if (!button) return;
        button.textContent = count ? `📝踏査 未送信${count}件` : '📝踏査 送信済み';
        button.classList.toggle('has-pending', Boolean(count));
    }
    async function refreshSyncButton() {
        updateSyncButton(await pendingCount());
    }

    // 画面を開いたとき、サーバーに新しい記録があれば取り込む（この端末に未送信の入力が無い場合のみ自動）。
    async function checkServerCopy() {
        if (!current || current.serverChecked || !isOnline()) return;
        current.serverChecked = true;
        const { nendo, gyomu } = splitProjectKey(current.record.projectKey);
        let data;
        try {
            const response = await fetchWithTimeout(`/api/surveys?nendo=${encodeURIComponent(nendo)}&gyomu=${encodeURIComponent(gyomu)}`);
            if (!response.ok) return;
            data = await response.json();
        } catch (error) {
            return;
        }
        if (!current) return;
        const remote = (data.records || []).find(item => item.facilityRef === current.record.facilityRef);
        if (!remote || Number(remote.serverRevision || 0) <= Number(current.record.serverRevision || 0)) return;
        if (!current.record.dirty) {
            adoptServerRecord(remote);
            setSaveState('会社のサーバーの最新内容を読み込みました');
        } else {
            current.record = { ...current.record, conflict: remote };
            await window.xrdsOffline.saveSurvey(current.record);
            renderBanner();
        }
    }
    function adoptServerRecord(remote) {
        const record = {
            ...current.record,
            values: remote.values || {},
            status: remote.status || current.record.status,
            updatedAt: remote.updatedAt || current.record.updatedAt,
            serverRevision: remote.serverRevision,
            syncedAt: new Date().toISOString(),
            dirty: false,
            conflict: null,
        };
        current.record = record;
        enqueueWrite(() => window.xrdsOffline.saveSurvey(record).then(() => notifyChanged(record)));
        renderAll();
    }

    // ---- 画面 ----
    function ensureOverlay() {
        if (overlay) return overlay;
        overlay = document.createElement('div');
        overlay.className = 'xs-overlay';
        overlay.hidden = true;
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.innerHTML = `<header class="xs-header">
              <button type="button" class="xs-btn ghost" data-xs-action="close">‹ 戻る</button>
              <h2 id="xs-title"></h2>
              <span class="xs-savestate" id="xs-savestate"></span>
            </header>
            <div class="xs-scroll" id="xs-scroll">
              <div id="xs-banner"></div>
              <div id="xs-head"></div>
              <div id="xs-body"></div>
            </div>
            <footer class="xs-footer">
              <span class="xs-sync-state" id="xs-sync-state"></span>
              <button type="button" class="xs-btn primary" data-xs-action="sync">会社へ送信</button>
            </footer>`;
        document.body.appendChild(overlay);
        overlay.addEventListener('click', onClick);
        overlay.addEventListener('input', onInput);
        overlay.addEventListener('change', onChange);
        return overlay;
    }

    function saveStateText(record) {
        if (record.dirty) return `端末に保存 ${formatTime(record.updatedAt)}（未送信）`;
        if (record.syncedAt) return `送信済み ${formatTime(record.syncedAt)}`;
        return `端末に保存 ${formatTime(record.updatedAt)}`;
    }
    function setSaveState(message, isError = false) {
        const element = document.getElementById('xs-savestate');
        if (!element) return;
        element.textContent = message;
        element.style.color = isError ? '#fecaca' : '';
    }
    function renderSyncState(isError = false) {
        const element = document.getElementById('xs-sync-state');
        if (!element) return;
        const record = current?.record;
        let text = lastSyncMessage;
        if (record) {
            if (record.conflict) text = 'この施設は送信を止めています（上の確認をしてください）';
            else if (record.dirty) text = `この施設は未送信です。${lastSyncMessage.startsWith('未送信') ? lastSyncMessage : (isOnline() ? '' : '（オフライン）')}`;
            else if (record.syncedAt) text = `この施設は送信済み（${formatTime(record.syncedAt)}）`;
            else text = 'まだ入力がありません';
        }
        element.textContent = text;
        element.classList.toggle('error', Boolean(isError || record?.conflict));
    }

    function renderAll() {
        if (!current) return;
        const form = forms.getForm(current.record.formType);
        const name = forms.effectiveValue(current.record, 'name') || current.record.displayName;
        document.getElementById('xs-title').innerHTML = `<small>${escapeHtml(form.title)}</small><span>${escapeHtml(name)}</span>`;
        renderBanner();
        renderHead();
        renderBody();
        renderSyncState();
    }

    function renderBanner() {
        const element = document.getElementById('xs-banner');
        if (!element || !current) return;
        const conflict = current.record.conflict;
        if (!conflict) { element.innerHTML = ''; return; }
        element.innerHTML = `<div class="xs-banner warn">
            <strong>別の端末で、この施設の踏査記録が更新されています。</strong><br>
            会社のサーバー側: ${escapeHtml(conflict.status || '')} / 更新 ${escapeHtml(formatTime(conflict.updatedAt) || conflict.serverSavedAt || '')}<br>
            どちらの内容を残すか選んでください。
            <div class="xs-banner-actions">
              <button type="button" class="xs-btn small primary" data-xs-action="conflict-keep-local">このiPhoneの内容で上書き</button>
              <button type="button" class="xs-btn small" data-xs-action="conflict-use-server">サーバーの内容を使う</button>
            </div></div>`;
    }

    function renderHead() {
        const element = document.getElementById('xs-head');
        if (!element || !current) return;
        const props = current.feature?.properties || {};
        const refs = [
            ['架設・建設年度', props.syogen_kasetsu_nendo || props.syogen_kensetsu_nendo || props.syogen_kansei_nendo],
            ['路線', props.syogen_rosen_meisyou],
            ['管理者', [props.syogen_kanrisya_meisyou, props.syogen_kanrisya_jimusyo].filter(Boolean).join(' ')],
            ['所在地', [props.syogen_gyousei_kuiki_todoufuken_mei, props.syogen_gyousei_kuiki_shikuchouson_mei].filter(Boolean).join(' ')],
            ['前回点検', props.tenken_nendo ? `${props.tenken_nendo}年度 判定区分${props.tenken_kiroku_hantei_kubun || '－'}` : ''],
            ['使用機材', props.XRDS_equipment],
        ].filter(([, value]) => value !== undefined && value !== null && String(value).trim());
        const progress = forms.countFilled(current.record);
        element.innerHTML = `${refs.length ? `<dl class="xs-ref">${refs.map(([label, value]) => `<dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd>`).join('')}</dl>` : ''}
            <div class="xs-legend"><span class="xs-badge import">取込</span>xROAD等の取込値（そのままなら編集不要）<span class="xs-badge survey">変更</span>現場で変更</div>
            <div class="xs-status"><span>状態</span><div class="xs-options" role="radiogroup" aria-label="踏査の状態">${forms.STATUS_OPTIONS.map(option =>
                `<button type="button" class="xs-option" data-xs-action="status" data-value="${escapeHtml(option)}" aria-pressed="${current.record.status === option}">${escapeHtml(option)}</button>`).join('')}</div>
              <span class="xs-progress" id="xs-progress">入力 ${progress.filled}/${progress.total}</span></div>`;
    }

    function sectionOpenState() {
        const state = {};
        document.querySelectorAll('#xs-body details[data-section]').forEach(details => { state[details.dataset.section] = details.open; });
        return state;
    }

    function renderBody() {
        const body = document.getElementById('xs-body');
        if (!body || !current) return;
        const openState = sectionOpenState();
        const scroll = document.getElementById('xs-scroll');
        const scrollTop = scroll ? scroll.scrollTop : 0;
        const form = forms.getForm(current.record.formType);
        body.innerHTML = form.sections.map((section, sectionIndex) => {
            const visible = section.fields.filter(field => forms.isFieldVisible(current.record, field));
            const filled = visible.filter(field => !forms.isEmpty(forms.effectiveValue(current.record, field.key))).length;
            const open = openState[section.id] ?? sectionIndex < 2;
            return `<details class="xs-section" data-section="${escapeHtml(section.id)}" ${open ? 'open' : ''}>
                <summary>${escapeHtml(section.title)}<span class="xs-count">${filled}/${visible.length}</span></summary>
                <div class="xs-fields">${visible.map(renderField).join('')}</div></details>`;
        }).join('') + `<p class="xs-help" style="padding:0 4px;">入力内容はこのiPhoneに自動保存されます。電波がなくても入力できます。</p>`;
        if (scroll) scroll.scrollTop = scrollTop;
    }

    function fieldStateClass(source) {
        return source === 'import' ? 'is-import' : source === 'survey' ? 'is-survey' : source === 'input' ? 'is-input' : '';
    }
    function badgeHtml(source) {
        if (source === 'import') return '<span class="xs-badge import">取込</span>';
        if (source === 'survey') return '<span class="xs-badge survey">変更</span>';
        return '';
    }
    function originHtml(field, source) {
        if (source !== 'survey') return '';
        return `<div class="xs-origin">取込値: ${escapeHtml(displayValue(current.record.imported[field.key]))}
            <button type="button" class="xs-btn small" data-xs-action="reset" data-key="${escapeHtml(field.key)}">取込値に戻す</button></div>`;
    }

    function renderField(field) {
        const record = current.record;
        const value = forms.effectiveValue(record, field.key);
        const source = forms.valueSource(record, field.key);
        const unit = field.unit ? `<span class="xs-unit">(${escapeHtml(field.unit)})</span>` : '';
        const label = `<div class="xs-label">${escapeHtml(field.label)}${unit}<span class="xs-badge-slot">${badgeHtml(source)}</span></div>`;
        const help = field.help ? `<div class="xs-help">${escapeHtml(field.help)}</div>` : '';
        const group = field.group ? `<div class="xs-group-title">${escapeHtml(field.group)}</div>` : '';
        let control = '';
        const key = escapeHtml(field.key);
        switch (field.type) {
            case 'textarea':
                control = `<textarea class="xs-textarea" data-key="${key}" placeholder="${escapeHtml(field.placeholder || '')}">${escapeHtml(value ?? '')}</textarea>`;
                break;
            case 'date':
                control = `<input class="xs-input" type="date" data-key="${key}" value="${escapeHtml(value ?? '')}">`;
                break;
            case 'number':
                control = `<input class="xs-input" type="text" inputmode="${escapeHtml(field.inputmode || 'decimal')}" data-key="${key}" data-type="number" value="${escapeHtml(value ?? '')}" placeholder="${escapeHtml(field.placeholder || '')}" autocomplete="off">`;
                break;
            case 'choice':
            case 'multi': {
                const selected = field.type === 'multi' ? (Array.isArray(value) ? value : []) : [value];
                control = `<div class="xs-options" role="${field.type === 'multi' ? 'group' : 'radiogroup'}">${field.options.map(option =>
                    `<button type="button" class="xs-option" data-xs-action="${field.type}" data-key="${key}" data-value="${escapeHtml(option)}" aria-pressed="${selected.includes(option)}">${escapeHtml(option)}</button>`).join('')}</div>`;
                break;
            }
            case 'check':
                return `${group}<div class="xs-field ${fieldStateClass(source)}" data-field="${key}" data-width="${escapeHtml(field.width || '')}">
                    <button type="button" class="xs-check" data-xs-action="check" data-key="${key}" aria-pressed="${value === true}"><span class="xs-box">${value === true ? '✓' : ''}</span>${escapeHtml(field.label)}<span class="xs-badge-slot">${badgeHtml(source)}</span></button>
                    ${originHtml(field, source)}${help}</div>`;
            case 'table':
                control = renderTable(field, Array.isArray(value) ? value : []);
                break;
            case 'latlng': {
                const lat = Number.isFinite(value?.lat) ? value.lat : '';
                const lng = Number.isFinite(value?.lng) ? value.lng : '';
                control = `<div class="xs-latlng">
                    <input class="xs-input" type="text" inputmode="decimal" data-key="${key}" data-part="lat" value="${escapeHtml(lat)}" placeholder="緯度">
                    <input class="xs-input" type="text" inputmode="decimal" data-key="${key}" data-part="lng" value="${escapeHtml(lng)}" placeholder="経度">
                    <button type="button" class="xs-btn small" data-xs-action="geolocate" data-key="${key}">📍 現在地を入れる</button></div>`;
                break;
            }
            default:
                control = `<input class="xs-input" type="text" ${field.inputmode ? `inputmode="${escapeHtml(field.inputmode)}"` : ''} data-key="${key}" value="${escapeHtml(value ?? '')}" placeholder="${escapeHtml(field.placeholder || '')}" autocomplete="off">`;
        }
        return `${group}<div class="xs-field ${fieldStateClass(source)}" data-field="${key}" data-width="${escapeHtml(field.width || '')}">${label}${control}${originHtml(field, source)}${help}</div>`;
    }

    function renderTable(field, rows) {
        const key = escapeHtml(field.key);
        const datalists = field.columns.filter(column => column.datalist).map(column =>
            `<datalist id="xs-dl-${key}-${escapeHtml(column.key)}">${column.datalist.map(item => `<option value="${escapeHtml(item)}"></option>`).join('')}</datalist>`).join('');
        const rowHtml = rows.map((row, rowIndex) => `<div class="xs-table-row">
            <div class="xs-row-head"><span>${rowIndex + 1}</span><button type="button" class="xs-btn small danger" data-xs-action="table-remove" data-key="${key}" data-row="${rowIndex}">削除</button></div>
            <div class="xs-table-cells">${field.columns.map(column => `<label>${escapeHtml(column.label)}
                <input class="xs-input" type="text" ${column.inputmode ? `inputmode="${escapeHtml(column.inputmode)}"` : ''} ${column.datalist ? `list="xs-dl-${key}-${escapeHtml(column.key)}"` : ''}
                  data-key="${key}" data-row="${rowIndex}" data-col="${escapeHtml(column.key)}" value="${escapeHtml(row?.[column.key] ?? '')}" placeholder="${escapeHtml(column.placeholder || '')}" autocomplete="off"></label>`).join('')}</div></div>`).join('');
        return `${datalists}${rowHtml || '<p class="xs-help">まだありません。</p>'}
            <button type="button" class="xs-btn small" data-xs-action="table-add" data-key="${key}">＋ ${escapeHtml(field.addLabel || '行を追加')}</button>`;
    }

    // 入力中はDOMを作り直さず、バッジ・色・進み具合だけ更新する（キーボードとカーソルを保つ）。
    function refreshFieldStates() {
        if (!current) return;
        document.querySelectorAll('#xs-body .xs-field[data-field]').forEach(element => {
            const key = element.dataset.field;
            const source = forms.valueSource(current.record, key);
            element.classList.remove('is-import', 'is-survey', 'is-input');
            const stateClass = fieldStateClass(source);
            if (stateClass) element.classList.add(stateClass);
            element.querySelectorAll('.xs-badge-slot').forEach(slot => { slot.innerHTML = badgeHtml(source); });
            const origin = element.querySelector('.xs-origin');
            if (source === 'survey' && !origin) {
                const field = forms.allFields(forms.getForm(current.record.formType)).find(item => item.key === key);
                const holder = document.createElement('div');
                holder.innerHTML = originHtml(field, source);
                const help = element.querySelector('.xs-help');
                element.insertBefore(holder.firstElementChild, help);
            } else if (source !== 'survey' && origin) {
                origin.remove();
            }
        });
        const progress = forms.countFilled(current.record);
        const progressElement = document.getElementById('xs-progress');
        if (progressElement) progressElement.textContent = `入力 ${progress.filled}/${progress.total}`;
        document.querySelectorAll('[data-xs-action="status"]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.value === current.record.status)));
        renderSyncState();
    }

    function showIfDependencies() {
        const form = forms.getForm(current?.record?.formType);
        return new Set(forms.allFields(form).filter(field => field.showIf).map(field => field.showIf.key));
    }

    function parseInputValue(element) {
        const raw = element.value;
        if (element.dataset.type === 'number') {
            const normalized = raw.replace(/[０-９．]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0)).trim();
            if (normalized === '') return '';
            const number = Number(normalized);
            return Number.isFinite(number) && /^-?\d*\.?\d+$/.test(normalized) ? number : normalized;
        }
        return raw;
    }

    function onInput(event) {
        const element = event.target;
        if (!current || !element.dataset?.key) return;
        const key = element.dataset.key;
        if (element.dataset.row !== undefined) {
            const rows = (forms.effectiveValue(current.record, key) || []).map(row => ({ ...row }));
            const index = Number(element.dataset.row);
            if (!rows[index]) return;
            rows[index][element.dataset.col] = element.value;
            updateRecord(forms.setValue(current.record, key, rows));
            return;
        }
        if (element.dataset.part) {
            const previous = forms.effectiveValue(current.record, key) || {};
            const next = { lat: previous.lat, lng: previous.lng };
            const number = Number(element.value.trim());
            next[element.dataset.part] = element.value.trim() === '' || !Number.isFinite(number) ? undefined : number;
            const value = Number.isFinite(next.lat) || Number.isFinite(next.lng) ? next : '';
            updateRecord(forms.setValue(current.record, key, value));
            return;
        }
        updateRecord(forms.setValue(current.record, key, parseInputValue(element)), { rerender: false });
    }
    function onChange(event) {
        // 日付入力など change でしか確定しない入力に対応し、表示条件に関わる項目なら描き直す
        const element = event.target;
        if (!current || !element.dataset?.key) return;
        if (element.type === 'date') onInput(event);
        if (showIfDependencies().has(element.dataset.key)) renderBody();
    }

    async function onClick(event) {
        const button = event.target.closest('[data-xs-action]');
        if (!button || !current && button.dataset.xsAction !== 'close') return;
        const action = button.dataset.xsAction;
        const key = button.dataset.key;
        const record = current?.record;
        if (action === 'close') { await close(); return; }
        if (action === 'sync') { await flushSave(); await syncAll(); renderSyncState(); return; }
        if (action === 'status') {
            updateRecord({ ...record, status: button.dataset.value, updatedAt: new Date().toISOString(), dirty: true });
            return;
        }
        const rerender = key ? showIfDependencies().has(key) : false;
        if (action === 'choice') {
            const value = forms.effectiveValue(record, key) === button.dataset.value ? '' : button.dataset.value;
            updateRecord(forms.setValue(record, key, value), { rerender: true });
        } else if (action === 'multi') {
            const selected = Array.isArray(forms.effectiveValue(record, key)) ? [...forms.effectiveValue(record, key)] : [];
            const index = selected.indexOf(button.dataset.value);
            if (index >= 0) selected.splice(index, 1); else selected.push(button.dataset.value);
            updateRecord(forms.setValue(record, key, selected), { rerender: true });
        } else if (action === 'check') {
            updateRecord(forms.setValue(record, key, forms.effectiveValue(record, key) === true ? '' : true), { rerender: true });
        } else if (action === 'reset') {
            updateRecord(forms.resetToImported(record, key), { rerender: true });
        } else if (action === 'table-add') {
            const rows = [...(forms.effectiveValue(record, key) || []), {}];
            updateRecord(forms.setValue(record, key, rows), { rerender: true });
        } else if (action === 'table-remove') {
            if (!confirm('この行を削除しますか？')) return;
            const rows = [...(forms.effectiveValue(record, key) || [])];
            rows.splice(Number(button.dataset.row), 1);
            updateRecord(forms.setValue(record, key, rows), { rerender: true });
        } else if (action === 'geolocate') {
            geolocate(key, button);
        } else if (action === 'conflict-keep-local') {
            const serverRevision = record.conflict?.serverRevision ?? record.serverRevision;
            current.record = { ...record, serverRevision, conflict: null, dirty: true };
            await window.xrdsOffline.saveSurvey(current.record);
            renderBanner();
            await syncAll();
        } else if (action === 'conflict-use-server') {
            if (!confirm('このiPhoneで入力した内容は、サーバーの内容で置き換わります。よろしいですか？')) return;
            adoptServerRecord(record.conflict);
        }
        if (rerender && !['choice', 'multi', 'check'].includes(action)) renderBody();
    }

    function geolocate(key, button) {
        if (!navigator.geolocation) { alert('この端末では現在地を取得できません。'); return; }
        button.disabled = true;
        button.textContent = '取得中…';
        navigator.geolocation.getCurrentPosition(position => {
            const value = { lat: Number(position.coords.latitude.toFixed(6)), lng: Number(position.coords.longitude.toFixed(6)) };
            updateRecord(forms.setValue(current.record, key, value), { rerender: true });
        }, error => {
            button.disabled = false;
            button.textContent = '📍 現在地を入れる';
            alert(`現在地を取得できません: ${error.message}`);
        }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    }

    function chooseFormType() {
        return new Promise(resolve => {
            ensureOverlay();
            overlay.hidden = false;
            document.getElementById('xs-title').innerHTML = '<small>踏査記録表</small><span>様式を選んでください</span>';
            document.getElementById('xs-banner').innerHTML = '';
            document.getElementById('xs-head').innerHTML = '<p class="xs-help" style="font-size:13px;">この施設はxROADの施設区分が無いため、様式を選んでください。</p>';
            document.getElementById('xs-body').innerHTML = `<div class="xs-chooser">${forms.listForms().map(item =>
                `<button type="button" class="xs-btn primary" data-choose="${escapeHtml(item.type)}">${escapeHtml(item.title)}</button>`).join('')}
                <button type="button" class="xs-btn" data-choose="">やめる</button></div>`;
            const body = document.getElementById('xs-body');
            const finish = value => {
                body.removeEventListener('click', handler);
                chooserResolve = null;
                resolve(value);
            };
            const handler = event => {
                const target = event.target.closest('[data-choose]');
                if (target) finish(target.dataset.choose || null);
            };
            chooserResolve = finish;
            body.addEventListener('click', handler);
        });
    }

    // 施設の踏査表を開く。ctx: { project:{nendo,gyomu}, feature, index, displayName }
    async function open(ctx) {
        if (!forms || !window.xrdsOffline?.saveSurvey) {
            alert('この持ち出し版は踏査表に対応していません。「一覧更新」または再読み込みで最新版にしてください。');
            return;
        }
        await close({ silent: true });
        const projectKey = window.xrdsOffline.keyFor(ctx.project.nendo, ctx.project.gyomu);
        const facilityRef = window.xrdsOffline.facilityRefFor(ctx.feature);
        const props = ctx.feature?.properties || {};
        let record = await window.xrdsOffline.getSurvey(projectKey, facilityRef);
        if (record) {
            const refreshed = forms.refreshImported(record, props, { index: ctx.index });
            if (JSON.stringify(refreshed.imported) !== JSON.stringify(record.imported)) {
                record = refreshed;
                await window.xrdsOffline.saveSurvey(record);
            }
        } else {
            let formType = forms.resolveFormType(props);
            if (!formType) {
                formType = await chooseFormType();
                if (!formType) { overlay.hidden = true; return; }
            }
            record = forms.createRecord({ projectKey, facilityRef, formType, props, ctx: { index: ctx.index }, displayName: ctx.displayName });
        }
        current = { record, project: ctx.project, feature: ctx.feature, index: ctx.index, serverChecked: false };
        ensureOverlay();
        overlay.hidden = false;
        document.body.style.overflow = 'hidden';
        lastSyncMessage = '';
        renderAll();
        document.getElementById('xs-scroll').scrollTop = 0;
        setSaveState(record.dirty || record.syncedAt ? saveStateText(record) : '未入力');
        checkServerCopy();
    }

    async function close({ silent = false } = {}) {
        if (chooserResolve) chooserResolve(null);
        if (!current) { if (overlay) overlay.hidden = true; return; }
        const wasEdited = Boolean(saveTimer) || current.record.dirty;
        await flushSave();
        current = null;
        if (overlay) overlay.hidden = true;
        document.body.style.overflow = '';
        if (!silent && wasEdited && isOnline()) syncAll({ quiet: true });
    }

    // アプリを閉じる・裏に回すときは保存を確定する
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flushSave(); });
    window.addEventListener('pagehide', () => flushSave());
    window.addEventListener('online', () => { renderSyncState(); syncAll({ quiet: true }); });
    window.addEventListener('offline', () => renderSyncState());

    async function init() {
        document.getElementById('survey-sync-btn')?.addEventListener('click', async () => {
            const result = await syncAll();
            if (!result.failure) alert(lastSyncMessage);
            else if (result.failure.result === 'offline') alert(lastSyncMessage);
        });
        await refreshSyncButton();
        if (isOnline()) setTimeout(() => syncAll({ quiet: true }), 4000);
    }

    window.xrdsSurvey = { open, close, syncAll, pendingCount, refreshSyncButton };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
