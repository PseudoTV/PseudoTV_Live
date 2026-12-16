    let serverData = {};
    let activeInstance = null;   // {name, host, uuid}
    let channels = [];
    let activeRules = {};
    let currentPaths = [];
    let editingIndex = -1;
    let formSnapshot = null;   // serialized form state right after a channel loads
    let genreColorMap = {};
    let localName = '';        // friendly name of the LOCAL instance (set in init); used by loadSeasons

    // authHeaders() adds the per-install UUID bearer token to every mutating
    // POST. The server (MyHandler._authorized) accepts this header OR the legacy
    // body 'uuid' field, so old payloads keep working after a server update.
    function authHeaders() {
        const h = { 'Content-Type': 'application/json' };
        const u = activeInstance ? activeInstance.uuid : '';
        if (u) h['Authorization'] = 'Bearer ' + u;
        return h;
    }

    // ---- per-instance offline handling + read-only cache --------------------
    // When a multiroom host is unreachable, tabs (channels/library/guide/info)
    // fall back to the last good snapshot we cached for that host, show an
    // "offline" banner, and dim/disable every control so nothing is edited
    // against a host that can't receive the change.
    const OFFLINE_TABS = ['channels', 'library', 'guide', 'info'];

    function cacheKey(host, type) { return 'pstv_mgr:' + host + ':' + type; }

    function cacheGet(host, type) {
        try { return JSON.parse(localStorage.getItem(cacheKey(host, type))); }
        catch (e) { return null; }
    }
    function cacheSet(host, type, data) {
        try { localStorage.setItem(cacheKey(host, type), JSON.stringify(data)); }
        catch (e) { /* storage full/blocked — cache is best-effort */ }
    }
    function cacheDel(host, type) { try { localStorage.removeItem(cacheKey(host, type)); } catch (e) {} }

    function setInstanceOffline(offline) {
        if (!activeInstance) return;
        activeInstance.online = !offline;
        OFFLINE_TABS.forEach(t => {
            const tc = document.getElementById('tab-' + t);
            if (!tc) return;
            if (offline) tc.classList.add('offline');
            else tc.classList.remove('offline');
        });
        document.querySelectorAll('.tab-content').forEach(tc => {
            if (tc.querySelector('.offline-banner') && !offline) tc.querySelector('.offline-banner').remove();
        });
        if (offline) {
            OFFLINE_TABS.forEach(t => {
                const tc = document.getElementById('tab-' + t);
                if (!tc || tc.querySelector('.offline-banner')) return;
                const b = document.createElement('div');
                b.className = 'offline-banner';
                b.innerHTML = '<b>&#9888; ' + esc((activeInstance && activeInstance.name) || 'Instance') + ' is OFFLINE</b><span>Showing last cached data — edits are disabled until the instance is reachable.</span>';
                tc.insertBefore(b, tc.firstChild);
            });
        }
    }

    // Probe a host: 2.5s timeout so an unreachable multiroom box doesn't hang
    // every tab switch. Returns true if the API answers.
    async function hostOnline(host) {
        const ctl = new AbortController();
        const timer = setTimeout(() => ctl.abort(), 2500);
        try {
            const r = await fetch(`http://${host}/api/bonjour.json`, { signal: ctl.signal });
            clearTimeout(timer);
            return r.ok;
        } catch (e) { clearTimeout(timer); return false; }
    }

    // Fetch with offline fallback: try the live host, cache successes, and on
    // failure serve the cached snapshot (if any) so tabs stay populated.
    // Returns the data, or null when the host is offline AND no cache exists —
    // callers render a "no cached data" default instead of stale data.
    async function fetchTabData(host, type, path) {
        const ctl = new AbortController();
        const timer = setTimeout(() => ctl.abort(), 3000);
        try {
            const res = await fetch(`http://${host}${path}`, { signal: ctl.signal });
            clearTimeout(timer);
            if (!res.ok) throw new Error('HTTP ' + res.status);
            const text = await res.text();
            let data = text;
            try { data = JSON.parse(text); } catch (e) { /* keep raw text (xml, etc.) */ }
            cacheSet(host, type, data);
            setInstanceOffline(false);
            return data;
        } catch (e) {
            clearTimeout(timer);
            const cached = cacheGet(host, type);
            setInstanceOffline(true);
            if (cached !== null) return cached;
            return null;   // offline + no snapshot — caller shows default/empty
        }
    }

    const ignoredKeys = ['type', 'catchup', 'catchup-source', 'url', 'id', 'holiday'];
    const boolKeys = ['radio', 'favorite', 'enable', 'changed', 'enabled'];

    const genrePalette = {
        "0x00":"#555555","0x10":"#1a5276","0x20":"#7b241c","0x30":"#1d8348","0x40":"#2874a6",
        "0x50":"#af601a","0x60":"#633974","0x70":"#a04000","0x80":"#117864","0x90":"#935116","0xa0":"#1b4f72"
    };

    function setBusy(on, text) { document.getElementById('busy').style.display = on ? 'flex' : 'none'; if (text) document.querySelector('#busy p').innerText = text; }
    function esc(s) { return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); } // ' too: rule values land in value='...' attrs

    function safeUrl(u) { return /^(https?:|mailto:)/i.test(u) ? u : '#'; }

    // Minimal dependency-free Markdown renderer (headings, lists, fenced code,
    // links/images, bold/italic, tables, blockquote, hr). Source HTML is escaped;
    // link targets restricted to http(s)/mailto.
    function renderMarkdown(md) {
        if (!md) return '';
        // Hide commented-out HTML (e.g. disabled README banner rows) like markdown.
        const lines = String(md).replace(/\r\n?/g, '\n').replace(/<!--[\s\S]*?-->/g, '').split('\n');
        function inline(raw) {
            const codes = [];
            let s = raw.replace(/`([^`]+)`/g, (m, c) => { codes.push(esc(c)); return '\u0000' + (codes.length - 1) + '\u0000'; });
            s = esc(s);
            // Restore a safe inline-HTML whitelist (<img>/<a>/<p>/<br>) so README
            // banner rows render; esc() otherwise turns the tags into text.
            const dec = (a) => a.replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/&#39;/g, "'");
            s = s.replace(/&lt;br\s*\/?&gt;/gi, '<br>');
            s = s.replace(/&amp;nbsp;/gi, '&nbsp;');
            s = s.replace(/&lt;\/(a|p)&gt;/gi, '</$1>');
            s = s.replace(/&lt;(img|a|p)([\s\S]*?)&gt;/gi, (m, tag, a) => '<' + tag + dec(a) + '>');
            s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (m, alt, u) => `<img src="${esc(safeUrl(u))}" alt="${esc(alt)}" loading="lazy" style="max-width:100%;">`);
            s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (m, t, u) => `<a href="${esc(safeUrl(u))}" target="_blank" rel="noopener">${t}</a>`);
            s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
            s = s.replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>');
            s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');
            return s.replace(/\u0000(\d+)\u0000/g, (m, d) => '<code>' + codes[+d] + '</code>');
        }
        let html = '', i = 0, list = null, inCode = false;
        const closeList = () => { if (list) { html += `</${list}>`; list = null; } };
        while (i < lines.length) {
            const line = lines[i];
            if (inCode) {
                if (/^```/.test(line)) { inCode = false; html += '</code></pre>'; }
                else html += line + '\n';
                i++; continue;
            }
            if (/^```/.test(line)) { closeList(); inCode = true; html += '<pre><code>'; i++; continue; }
            if (!line.trim()) { closeList(); i++; continue; }
            const h = line.match(/^(#{1,6})\s+(.*)$/);
            if (h) { closeList(); const n = h[1].length; html += `<h${n}>${inline(h[2])}</h${n}>`; i++; continue; }
            if (/^(\*{3,}|-{3,}|_{3,})$/.test(line.trim())) { closeList(); html += '<hr>'; i++; continue; }
            if (/^>\s?/.test(line)) {
                closeList(); const bq = [];
                while (i < lines.length && /^>\s?/.test(lines[i])) { bq.push(inline(lines[i].replace(/^>\s?/, ''))); i++; }
                html += `<blockquote>${bq.join('<br>')}</blockquote>`; continue;
            }
            if (/^\d+\.\s+/.test(line)) {
                if (list !== 'ol') { closeList(); html += '<ol>'; list = 'ol'; }
                html += `<li>${inline(line.replace(/^\d+\.\s+/, ''))}</li>`; i++; continue;
            }
            if (/^[-*+]\s+/.test(line)) {
                if (list !== 'ul') { closeList(); html += '<ul>'; list = 'ul'; }
                html += `<li>${inline(line.replace(/^[-*+]\s+/, ''))}</li>`; i++; continue;
            }
            if (/^\|.*\|$/.test(line.trim()) && /^\|[\s:|-]+\|$/.test((lines[i + 1] || '').trim())) {
                closeList();
                const head = line.trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim()));
                i += 2;
                html += '<table><thead><tr>' + head.map(c => `<th>${c}</th>`).join('') + '</tr></thead><tbody>';
                while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) {
                    const cs = lines[i].trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim()));
                    html += `<tr>${cs.map(c => `<td>${c}</td>`).join('')}</tr>`; i++;
                }
                html += '</tbody></table>'; continue;
            }
            closeList();
            const para = [];
            while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|>|[-*+]\s|\d+\.\s)/.test(lines[i]) && !/^(\*{3,}|-{3,}|_{3,})$/.test(lines[i].trim())) { para.push(lines[i]); i++; }
            html += `<p>${inline(para.join('<br>'))}</p>`;
        }
        closeList();
        if (inCode) html += '</code></pre>';
        return html;
    }

    // Route image://, resource://, special:// and Kodi-webserver proxy URLs through
    // this addon's own /image/ endpoint, which unwraps them to a real xbmcvfs path.
    // A raw <img src> to those protocols (or Kodi's webserver) fails in the browser.
    function logoURL(src) {
        if (!src) return '';
        if (src.startsWith('image://') || src.startsWith('resource://') || src.startsWith('special://')) {
            // Kodi image:// URLs carry a trailing slash — drop it before serving.
            const clean = src.replace(/\/+$/, '');
            return activeInstance ? `http://${activeInstance.host}/image/${encodeURIComponent(clean)}` : src;
        }
        // Bare local path (C:\..., /...) or other VFS protocol — serve via /image/.
        if (!/^https?:\/\//i.test(src) && !src.startsWith('data:')) {
            return activeInstance ? `http://${activeInstance.host}/image/${encodeURIComponent(src)}` : src;
        }
        // Baked Kodi-webserver proxy URL: http://kodi:kodi@host:8080/image/image%3A//smb...
        const m = src.match(/\/image\/(.+)$/);
        if (m && /image%3a/i.test(m[1])) {
            const inner = decodeURIComponent(m[1]);
            return activeInstance ? `http://${activeInstance.host}/image/${encodeURIComponent(inner)}` : src;
        }
        return src;
    }

    // Normalize a logo value into the form consumers expect when it is stored in
    // a channel/library config: an absolute http(s) URL. The channel 'logo' field
    // is emitted verbatim into M3U as tvg-logo, so raw Kodi VFS paths
    // (resource://, image://, special://) and bare local paths must become an
    // /image/ API URL before saving — never store the raw protocol string.
    function storeLogoURL(src) {
        if (!src) return '';
        src = src.trim();
        if (/^https?:\/\//i.test(src)) return src;
        return activeInstance ? `http://${activeInstance.host}/image/${encodeURIComponent(src)}` : src;
    }

    async function init() {
        setBusy(true);
        try {
            const res = await fetch('/api/servers.json');
            const json = await res.json();
            serverData = json.servers || {};
            localName = '';
            // Always include the local instance (same-origin bonjour) so the
            // server bar is never empty, even if servers.json/discovery is empty.
            try {
                const bRes = await fetch('/api/bonjour.json');
                const bonjour = await bRes.json();
                if (bonjour && bonjour.name && bonjour.host) {
                    bonjour.enabled = true;
                    localName = bonjour.name;
                    serverData[bonjour.name] = bonjour;
                }
            } catch (e) { console.warn('local instance not resolved', e); }
            const bar = document.getElementById('serverBar');
            bar.innerHTML = '';
            const enabled = Object.entries(serverData).filter(([,s]) => s.enabled);
            if (enabled.length === 0) Object.entries(serverData).forEach(([k,s]) => enabled.push([k,s]));
            // Local instance first, then the rest (sorted by name).
            enabled.sort(([a], [b]) => a === localName ? -1 : b === localName ? 1 : a.localeCompare(b));
            enabled.forEach(([name, srv]) => {
                const t = document.createElement('div');
                t.className = 'tab';
                t.textContent = name;
                t.title = srv.host;
                t.onclick = () => selectServer(name);
                bar.appendChild(t);
            });
            if (enabled.length === 0) document.getElementById('instanceStatus').innerText = 'No instances found.';
            if (enabled.length) selectServer(enabled[0][0]);
        } catch (e) { console.error('init', e); }
        finally { setBusy(false); }
    }

    // ===================== CHANNELS =====================
    function selectServer(name) {
        const srv = serverData[name];
        if (!srv) return;
        // Switching instance rebuilds the channel list, dropping any in-progress edit.
        if (activeInstance && activeInstance.name !== name && formDirty() &&
            !confirm('You have unsaved channel edits.\n\nOK discards them and switches instance.')) return;
        activeInstance = { name, host: srv.host, uuid: srv.uuid };
        // A dismissed widget used to stay dismissed for the whole page session,
        // so switching instances left Now Playing / Build Status permanently gone.
        npDismissed = false;
        bsDismissed = false;
        document.getElementById('nowPlaying').style.display = 'none';
        document.getElementById('buildStatus').style.display = 'none';
        document.querySelectorAll('#serverBar .tab').forEach(t => t.classList.toggle('active', t.textContent === name));
        // Probe reachability async; tabs dim + fall back to cached data if offline.
        hostOnline(srv.host).then(online => setInstanceOffline(!online));
        // Refresh the currently-open content tab for the newly selected server.
        const open = document.querySelector('.tab-content.active');
        if (open) {
            const t = open.id.replace('tab-', '');
            if (t === 'channels') fetchChannels();
            else if (t === 'guide') loadGuide();
            else if (t === 'info') loadInfo();
            else if (t === 'library') loadLibrary();
            else if (t === 'resume') loadResume();
            else if (t === 'seasons') loadSeasons();
        }
    }

    function loadChannels() { fetchChannels(); }

    async function fetchChannels() {
        const srv = activeInstance;
        if (!srv) return;
        document.getElementById('channelFrame').classList.add('hidden');
        document.getElementById('channelForm').classList.add('hidden');
        setBusy(true, 'LOADING CHANNELS...');
        try {
            // Check whether autotune owns the channel set — if so, lock the editor.
            // Tolerate string 'true'/'false' from older servers, not just bools.
            const autotuneVal = (await fetch(`http://${srv.host}/api/settings`)
                .then(r => r.json()).catch(() => ({}))).Enable_Autotune;
            const autotune = autotuneVal === true || autotuneVal === 'true' || autotuneVal === 1;
            const banner = document.getElementById('autotuneBanner');
            const frame = document.getElementById('channelFrame');
            if (autotune) {
                banner.classList.remove('hidden');
                frame.classList.add('dimmed');
            } else {
                banner.classList.add('hidden');
                frame.classList.remove('dimmed');
            }
            const text = await fetchTabData(srv.host, 'channels', '/api/channels');
            if (typeof text === 'string' && text.trim().startsWith('<')) {
                alert('This instance is running an older HTTP server (it returned an HTML page for /api/channels).\nRestart Kodi (or reload the PseudoTV Live service) to load the updated API, then retry.');
                return;
            }
            if (text === null) {
                // Offline + no cached snapshot — no error, just a clean empty state.
                channels = [];
                document.getElementById('instanceStatus').innerText =
                    `Instance: ${srv.name} | Host: ${srv.host} | OFFLINE — no cached channels`;
                const sel = document.getElementById('channelSelector');
                sel.innerHTML = '<option value="">-- Select Channel --</option>';
                return;
            }
            channels = Array.isArray(text) ? text : JSON.parse(text);
            document.getElementById('instanceStatus').innerText =
                `Instance: ${srv.name} | Host: ${srv.host} | Channels: ${channels.length}${autotune ? ' (autotuned)' : ''}${srv.online === false ? ' | OFFLINE (cached)' : ''}`;
            const sel = document.getElementById('channelSelector');
            sel.innerHTML = '<option value="">-- Select Channel --</option>';
            channels.forEach((ch, i) => sel.add(new Option(`Ch ${ch.number}: ${ch.name}`, i)));
            document.getElementById('channelFrame').classList.remove('hidden');
        } catch (e) {
            if (srv.online === false) {
                document.getElementById('instanceStatus').innerText =
                    `Instance: ${srv.name} | Host: ${srv.host} | OFFLINE — no cached channels`;
            } else {
                document.getElementById('instanceStatus').innerText =
                    `Instance: ${srv.name} | Failed to load channels: ${e.message}`;
            }
        }
        finally { setBusy(false); }
    }

    async function disableAutotune() {
        const srv = activeInstance;
        if (!srv) return;
        if (!confirm('Disable automatic channels and switch to your custom channel set?\nPseudoTV will restart to apply the change.')) return;
        setBusy(true, 'DISABLING AUTOTUNE...');
        try {
            const res = await fetch(`http://${srv.host}/api/settings`, {
                method: 'POST',
                headers: authHeaders(),
                body: JSON.stringify({ payload: { Enable_Autotune: false } })
            });
            const body = await res.json().catch(() => ({}));
            if (res.ok && body.status === 'ok') {
                alert('Autotune disabled. Waiting for PseudoTV to restart...');
                document.getElementById('autotuneBanner').classList.add('hidden');
                setTimeout(fetchChannels, 5000);
            } else {
                alert('Failed to disable autotune: ' + (body.error || res.status));
            }
        } catch (e) { alert('Failed to disable autotune: ' + e.message); }
        finally { setBusy(false); }
    }

    // Serialize the live form state (fields, toggles, paths, rules, logo) so we
    // can detect unsaved edits and (optionally) carry them onto another channel.
    function formState() {
        const f = {};
        document.querySelectorAll('#channelFields input, #channelFields select').forEach(el => {
            if (el.id === 'logo') return;
            f[el.id] = el.value;
        });
        document.querySelectorAll('#toggleRow .btn-toggle').forEach(b => { f['__' + b.dataset.key] = b.dataset.val; });
        f['__paths'] = JSON.stringify(currentPaths);
        f['__rules'] = JSON.stringify(collectRules());
        const logo = document.getElementById('logo');
        f['__logo'] = logo ? logo.value : '';
        return JSON.stringify(f);
    }
    function formDirty() { return editingIndex >= 0 && formSnapshot !== null && formState() !== formSnapshot; }

    function collectEdits() {
        const edits = {};
        document.querySelectorAll('#channelFields input, #channelFields select').forEach(el => {
            if (el.id === 'logo') return;
            edits[el.id] = coerce(el.value, el.id);
        });
        document.querySelectorAll('#toggleRow .btn-toggle').forEach(b => { edits[b.dataset.key] = b.dataset.val === 'true'; });
        const logo = document.getElementById('logo');
        if (logo) edits.logo = logo.value;
        edits.rules = collectRules();
        edits.path = currentPaths.slice();
        return edits;
    }

    function channelSelectionChanged() {
        const sel = document.getElementById('channelSelector');
        const newIdx = sel.value;
        const prevIdx = editingIndex;
        if (newIdx === String(prevIdx)) { if (newIdx !== '') onChannelSelect(); return; }
        if (!formDirty()) { onChannelSelect(); return; }
        const keep = confirm('Continue and save settings?\nYour unsaved changes will carry over to the selected channel (not posted to the server).\n\nCancel keeps the previous settings before your changes.');
        if (keep) {
            onChannelSelect(collectEdits());
        } else {
            sel.value = String(prevIdx);   // revert selection, reload pre-edit settings
            onChannelSelect();
        }
    }

    function onChannelSelect(overlay) {
        const idx = document.getElementById('channelSelector').value;
        const form = document.getElementById('channelForm');
        if (idx === '') { form.classList.add('hidden'); return; }
        editingIndex = parseInt(idx);
        const ch = Object.assign({}, channels[editingIndex], overlay || {});
        activeRules = ch.rules && typeof ch.rules === 'object' ? ch.rules : {};
        currentPaths = Array.isArray(ch.path) ? ch.path.slice() : (ch.path ? [ch.path] : []);
        document.getElementById('channelTitle').textContent = `Ch ${ch.number}: ${ch.name}`;
        renderLogoPreview(ch.logo);
        renderFields(ch, document.getElementById('channelFields'), '');
        renderToggles(ch);
        populateRuleSelector();
        form.classList.remove('hidden');
        formSnapshot = formState();
    }

    function renderToggles(ch) {
        const row = document.getElementById('toggleRow');
        if (!row) return;
        row.innerHTML = '';
        ['enable', 'radio', 'favorite'].forEach(k => {
            if (!(k in ch)) return;
            const val = !!ch[k];
            const b = document.createElement('button');
            b.type = 'button'; b.className = 'btn-toggle' + (val ? ' on' : ''); b.dataset.key = k; b.dataset.val = val ? 'true' : 'false';
            b.dataset.label = k.charAt(0).toUpperCase() + k.slice(1) + ': ';
            b.textContent = b.dataset.label + (val ? 'ON' : 'OFF');
            b.onclick = () => toggleField(b);
            row.appendChild(b);
        });
    }

    function renderLogoPreview(logo) {
        const img = document.getElementById('channelLogoPreview');
        const ph = document.getElementById('channelLogoPlaceholder');
        const src = logoURL(logo);
        if (src) {
            img.src = src;
            img.style.display = '';
            ph.style.display = 'none';
        } else {
            img.style.display = 'none';
            ph.style.display = '';
        }
    }

    function promptLogoURL() {
        const current = document.getElementById('logo').value;
        const url = prompt('Logo URL (image://, http://, or local path):', current);
        if (url !== null) document.getElementById('logo').value = url;
    }

    function renderFields(obj, container, prefix) {
        container.innerHTML = '';
        // The logo field is handled in the channel head (preview + buttons) — skip it.
        const hiddenFields = [...ignoredKeys, 'rules', 'logo', 'number', 'changed'];
        for (const key in obj) {
            if (hiddenFields.includes(key) || boolKeys.includes(key)) continue;
            const fieldId = prefix ? prefix + '.' + key : key;
            const val = obj[key];
            const full = key === 'path' || key === 'group';
            const wrap = document.createElement('div');
            wrap.className = 'form-field' + (full ? ' full' : '');
            if (key === 'path') {
                wrap.innerHTML = `<label>path</label><div class="field-row"><select id="${fieldId}" name="${fieldId}">${currentPaths.map(p=>`<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select><button type="button" class="btn-action" onclick="addNewPath()">+ Add</button><button type="button" class="btn-action" onclick="addManualPath()" title="Type a path the browser cannot reach (plugin://, multipath, http)">Manual</button></div>`;
            } else if (key === 'name') {
                wrap.innerHTML = `<label>name</label><input type="text" id="${fieldId}" name="${fieldId}" value="${esc(val)}">`;
            } else if (key === 'group') {
                wrap.innerHTML = `<label>group</label><input type="text" id="${fieldId}" name="${fieldId}" value="${esc(Array.isArray(val)?val.join(', '):val)}">`;
            } else if (typeof val === 'object' && val !== null && !Array.isArray(val)) {
                const sec = document.createElement('div'); sec.className = 'form-field full';
                sec.innerHTML = `<div style="border-left:2px solid var(--focus);padding-left:10px;"><label>${key}</label></div>`;
                container.appendChild(sec);
                renderFields(val, sec, fieldId);  // nested object
                // NOT return: returning dropped every remaining field, and the
                // recursive call appended an EMPTY #logo, so saveChannel silently
                // blanked the channel's logo.
                continue;
            } else {
                wrap.innerHTML = `<label>${key}</label><input type="text" id="${fieldId}" name="${fieldId}" value="${esc(val)}">`;
            }
            container.appendChild(wrap);
        }
        // A hidden logo field still holds the URL value for saveChannel().
        const logoInput = document.createElement('input');
        logoInput.type = 'hidden'; logoInput.id = 'logo'; logoInput.name = 'logo';
        logoInput.value = obj.logo || ''; //raw: esc() is for HTML text/attrs - assigning it to .value HTML-escaped the URL, so any logo with '&' was persisted as '&amp;'
        container.appendChild(logoInput);
    }

    // Path browser — mirrors Manager.getPaths' browseSources flow via /api/browse.
    let pbCurrent = '', pbParent = undefined;

    function addNewPath() { showPathBrowser(); }

    async function showPathBrowser() {
        pbCurrent = ''; pbParent = undefined;
        await pbLoad('');
        document.getElementById('pathBrowser').classList.remove('hidden');
    }

    async function pbLoad(path) {
        pbCurrent = path || '';
        const pbl = document.getElementById('pbList');
        pbl.innerHTML = '<div class="empty-note">Loading...</div>';
        const ctl = new AbortController();
        const timer = setTimeout(() => ctl.abort(), 15000);
        try {
            const r = await fetch(`http://${activeInstance.host}/api/browse?path=${encodeURIComponent(path || '')}`, { signal: ctl.signal });
            const d = await r.json();
            pbParent = d.parent;
            document.getElementById('pbPath').textContent = d.path || 'Sources';
            document.getElementById('pbUp').disabled = d.parent === undefined || d.parent === null;
            document.getElementById('pbSelect').disabled = !d.path;
            pbl.innerHTML = '';
            (d.items || []).forEach(it => {
                const row = document.createElement('div');
                row.className = 'pb-row';
                row.title = it.file || it.label;
                row.innerHTML = `<span class="pb-icon">${it.dir ? '&#128193;' : '&#128196;'}</span><span>${esc(it.label || it.file || '')}</span>`;
                row.onclick = () => it.dir ? pbLoad(it.file) : pbPick(it.file);
                pbl.appendChild(row);
            });
            if (!(d.items || []).length) pbl.innerHTML = '<div class="empty-note">Empty folder</div>';
        } catch (e) { pbl.innerHTML = '<div class="empty-note">Browse timed out or failed: ' + e.message + '</div>'; }
        finally { clearTimeout(timer); }
    }

    function pbUp() { if (pbParent !== undefined) pbLoad(pbParent === null ? '' : pbParent); }

    function pbPick(path) {
        if (!path) return;
        if (!currentPaths.includes(path)) currentPaths.push(path);
        document.getElementById('pathBrowser').classList.add('hidden');
        onChannelSelect();
    }

    function pbSelect() {
        if (!pbCurrent) return;
        pbPick(pbCurrent);
    }

    function addManualPath() {
        // /api/browse only descends Files.GetSources/Files.GetDirectory, so plugin://,
        // multipath and other non-browsable sources could not be entered at all.
        const p = prompt('Enter path (plugin://, multipath, http, or filesystem):', '');
        if (p === null) return;
        const v = p.trim();
        if (!v) return;
        if (!currentPaths.includes(v)) currentPaths.push(v);
        onChannelSelect();
    }
    async function searchLogo() {
        const ch = channels[editingIndex];
        if (!ch) return;
        const q = prompt('Search logo for:', (ch && ch.name) || '');
        if (!q) return;
        setBusy(true, 'SEARCHING LOGOS...');
        try {
            const r = await fetch(`http://${activeInstance.host}/api/logo_select?name=${encodeURIComponent(q)}&type=${encodeURIComponent(ch.type || '')}`);
            const d = await r.json();
            const logos = (d.logos || []).filter(x => x && x.url);
            if (!logos.length) { alert('No logos found for "' + q + '"'); return; }
            // Picking a result only fills the logo field — it's saved to the
            // channel when the user clicks Save.
            showLogoPicker(logos, (url) => {
                document.getElementById('logo').value = storeLogoURL(url);
                renderLogoPreview(url);
            });
        } catch (e) { alert('Logo search failed: ' + e.message); }
        finally { setBusy(false); }
    }

    function showLogoPicker(logos, onSelect) {
        const modal = document.getElementById('logoPicker');
        const grid = document.getElementById('logoPickerGrid');
        grid.innerHTML = '';
        logos.forEach(l => {
            const cell = document.createElement('div');
            cell.className = 'lp-cell';
            cell.title = l.name || '';
            cell.innerHTML = `<img src="${esc(logoURL(l.url))}" loading="lazy" onerror="this.closest('.lp-cell').classList.add('noimg')"><div class="lp-name">${esc((l.name || '').split('/').pop())}</div>`;
            cell.onclick = () => { modal.classList.add('hidden'); onSelect(l.url); };
            grid.appendChild(cell);
        });
        modal.classList.remove('hidden');
    }

    let allRules = [];
    async function populateRuleSelector() {
        const sel = document.getElementById('ruleSelector');
        sel.innerHTML = '<option value="">-- Select Rule --</option>';
        if (!allRules.length) {
            try { allRules = await fetch(`http://${activeInstance.host}/api/rules`).then(r => r.json()); } catch (e) { allRules = []; }
        }
        const nameOf = {};
        (allRules || []).forEach(r => nameOf[String(r.myId)] = r.name || '');
        Object.keys(activeRules || {}).forEach(rid => {
            sel.add(new Option(`Rule ${rid} — ${nameOf[rid] || 'custom'}`, rid));
        });
    }

    async function showRulePicker() {
        const list = document.getElementById('rulePickerList');
        if (!allRules.length) {
            try { allRules = await fetch(`http://${activeInstance.host}/api/rules`).then(r => r.json()); } catch (e) { allRules = []; }
        }
        list.innerHTML = '';
        const set = new Set(Object.keys(activeRules || {}));
        (allRules || []).forEach(r => {
            const rid = String(r.myId);
            const row = document.createElement('div');
            row.className = 'rp-row';
            row.innerHTML = `<span>Rule ${rid} — ${esc(r.name || '')}</span>${set.has(rid) ? '<span class="rp-set">set</span>' : ''}`;
            row.onclick = () => pickRule(rid);
            list.appendChild(row);
        });
        document.getElementById('rulePicker').classList.remove('hidden');
    }

    function pickRule(rid) {
        if (!activeRules[rid]) activeRules[rid] = { values: { '0': 1, '1': 1, '2': 1, '3': 1 } };
        document.getElementById('rulePicker').classList.add('hidden');
        populateRuleSelector();
        document.getElementById('ruleSelector').value = rid;
        loadRuleValues();
    }

    function loadRuleValues() {
        const rId = document.getElementById('ruleSelector').value;
        const container = document.getElementById('ruleValueFields');
        container.innerHTML = '';
        if (!rId) return;
        // Selecting a rule that isn't set yet adopts it with default values.
        if (!activeRules[rId]) activeRules[rId] = { values: { '0': 1, '1': 1, '2': 1, '3': 1 } };
        const vals = activeRules[rId].values || {};
        for (const vKey in vals) {
            const div = document.createElement('div');
            div.style.marginBottom = '8px';
            div.innerHTML = `<label>Value ${vKey}</label><input type="text" name="rules.${rId}.values.${vKey}" value='${esc(JSON.stringify(vals[vKey]))}'>`;
            container.appendChild(div);
        }
    }

    function toggleField(btn) {
        const on = btn.dataset.val !== 'true';
        btn.dataset.val = on ? 'true' : 'false';
        btn.classList.toggle('on', on);
        btn.textContent = btn.dataset.label + (on ? 'ON' : 'OFF');
    }

    function coerce(value, key) {
        if (key === 'number') { const n = parseInt(value); return isNaN(n) ? 0 : n; }
        if (key === 'radio' || key === 'favorite' || key === 'enable' || key === 'changed' || key === 'enabled') return value === 'true' || value === true;
        if (key === 'group') return String(value).split(',').map(s=>s.trim()).filter(Boolean);
        if (key === 'path') return Array.isArray(value) ? value : [value].filter(Boolean);
        return value;
    }

    function collectRules() {
        // Value inputs overlay the active rule's values; the rest come from
        // activeRules (the channel's rule set). Builds the {rid: {values}} map.
        // Works on a copy: formState()/formDirty() call this on every keystroke,
        // and writing back into activeRules meant a CANCELLED edit was already
        // absorbed into the model and got posted with the next unrelated save.
        const out = JSON.parse(JSON.stringify(activeRules || {}));
        document.querySelectorAll('#ruleValueFields input').forEach(el => {
            const m = el.name.match(/^rules\.(.+)\.values\.(.+)$/);
            if (!m) return;
            let val;
            try { val = JSON.parse(el.value); } catch (e) { val = el.value; }
            out[m[1]] = out[m[1]] || { values: {} };
            out[m[1]].values[m[2]] = val;
        });
        return out;
    }

    async function saveChannel() {
        if (editingIndex < 0) return;
        // Validate inputs (mirrors Manager.validateInputs): name 2-127 chars,
        // at least one path. Never save an invalid channel.
        const nameEl = document.getElementById('name');
        const name = (nameEl ? nameEl.value : '').toString().trim();
        if (name.length < 2 || name.length > 127) { alert('Channel name must be 2-127 characters.'); return; }
        if (!Array.isArray(currentPaths) || !currentPaths.length) { alert('Channel must have at least one path — use the "+ Add" path browser.'); return; }
        setBusy(true, 'SAVING CHANNELS...');
        try {
            const edited = Object.assign({}, channels[editingIndex]);
            document.querySelectorAll('#channelFields input, #channelFields select').forEach(el => {
                if (el.id === 'logo') return; // collected via hidden input below
                edited[el.id] = coerce(el.value, el.id);
            });
            // enable/radio/favorite are toggle buttons in the action row — read state.
            document.querySelectorAll('#toggleRow .btn-toggle').forEach(btn => {
                edited[btn.dataset.key] = btn.dataset.val === 'true';
            });
            edited.logo = storeLogoURL(document.getElementById('logo').value);
            edited.rules = collectRules();
            edited.path = currentPaths;
            edited.changed = true;  // any save marks the channel changed
            // Validate through the server (mirrors Manager.validateInputs: name
            // sanitize/length, setName fallback, group cleaning) before saving.
            const vRes = await fetch(`http://${activeInstance.host}/api/channel/validate`, {
                method: 'POST',
                headers: authHeaders(),
                body: JSON.stringify({ payload: edited })
            });
            const vData = await vRes.json().catch(() => ({}));
            const final = (vData && vData.citem && typeof vData.citem === 'object') ? vData.citem : edited;
            channels[editingIndex] = final;
            const res = await fetch(`http://${activeInstance.host}/api/channels`, {
                method: 'POST',
                headers: authHeaders(),
                body: JSON.stringify({ payload: channels })
            });
            const body = await res.json().catch(() => ({}));
            if (res.ok && body.status === 'ok') { alert('Channel Saved'); onChannelSelect(); }
            else alert('Save failed: ' + (body.error || res.status));
        } catch (e) { alert('Save error: ' + e.message); }
        finally { setBusy(false); }
    }

    function cancelEdit() {
        document.getElementById('channelForm').classList.add('hidden');
        document.getElementById('channelSelector').value = '';
    }

    async function createChannel() {
        // Seed from /api/template like clearChannel does, then append a fresh slot.
        // saveChannel() posts the whole array and webpoint.saveChannels() assigns the
        // missing id, so the new channel persists on the next Save.
        if (formDirty() && !confirm('Discard unsaved changes to the current channel?')) return;
        let blank = {};
        try { blank = await fetch(`http://${activeInstance.host}/api/template`).then(r => r.json()); } catch (e) {}
        blank = (blank && typeof blank === 'object' && !Array.isArray(blank)) ? Object.assign({}, blank) : {};
        blank.name = '';
        blank.path = []; blank.group = []; blank.logo = '';
        blank.rules = {}; blank.radio = false; blank.favorite = false; blank.enable = true;
        blank.id = ''; blank.changed = true;
        const used = new Set(channels.map(c => c && c.number).filter(n => n != null && !isNaN(n)));
        let n = 1;
        while (used.has(n) && n <= 999) n++;
        blank.number = n;
        channels.push(blank);
        const sel = document.getElementById('channelSelector');
        sel.innerHTML = '<option value="">-- Select Channel --</option>';
        channels.forEach((ch, i) => sel.add(new Option(`Ch ${ch.number}: ${ch.name || 'New Channel'}`, i)));
        sel.value = String(channels.length - 1);
        onChannelSelect();
        const nameEl = document.getElementById('name');
        if (nameEl) nameEl.focus();
    }

    async function clearChannel() {
        if (editingIndex < 0) return;
        if (!confirm('Clear this channel to a blank template?')) return;
        try {
            let blank = {};
            try { blank = await fetch(`http://${activeInstance.host}/api/template`).then(r => r.json()); } catch (e) {}
            blank = (blank && typeof blank === 'object' && !Array.isArray(blank)) ? Object.assign({}, blank) : {};
            // Keep the slot identity; blank the editable config.
            blank.number = channels[editingIndex].number;
            blank.id = channels[editingIndex].id;
            blank.name = ''; blank.path = []; blank.group = []; blank.logo = '';
            blank.rules = {}; blank.radio = false; blank.favorite = false; blank.enable = true;
            channels[editingIndex] = blank;
            onChannelSelect();
        } catch (e) { alert('Clear failed: ' + e.message); }
    }

    function moveChannel() {
        if (editingIndex < 0) return;
        const used = channels.filter((c, i) => i !== editingIndex)
            .map(c => c.number).filter(n => n != null && !isNaN(n)).sort((a, b) => a - b);
        const free = [];
        for (let n = 1; n <= 999; n++) { if (!used.includes(n)) free.push(n); }
        const hint = used.length ? (' Used: ' + [...new Set(used)].join(', ')) : '';
        const inp = prompt('Move to a free channel number (1-999).' + hint, '');
        if (inp === null) return;
        const n = parseInt(inp, 10);
        if (isNaN(n) || n < 1 || n > 999) { alert('Invalid channel number.'); return; }
        if (used.includes(n)) { alert('Channel ' + n + ' is already in use.'); return; }
        channels[editingIndex].number = n;
        onChannelSelect();
    }
    // ===================== GUIDE =====================
    function parseXMLDate(s) { if (!s) return new Date(); return new Date(s.substring(0,4), s.substring(4,6)-1, s.substring(6,8), s.substring(8,10), s.substring(10,12)); }

    let epgPage = 0, epgPages = 1, epgLoading = false, epgScroller = null;

    async function loadGuide() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING GUIDE...');
        try {
            const gText = await fetchTabData(activeInstance.host, 'genres', '/remotes/genres.xml');
            const gDoc = new DOMParser().parseFromString(String(gText), 'text/xml');
            genreColorMap = {};
            gDoc.querySelectorAll('genre').forEach(g => {
                const id = g.getAttribute('genreId'); const title = g.textContent.trim().toLowerCase();
                if (id) { const base = id.substring(0,3) + '0'; if (genrePalette[base]) genreColorMap[title] = genrePalette[base]; }
            });
            document.getElementById('epg-rows-container').innerHTML = '';
            document.getElementById('epg-time-header').innerHTML = '';
            buildEPGHeader();
            const d = await fetchTabData(activeInstance.host, 'guide', '/api/guide?page=0');
            appendEPGPage(d);
            epgPage = d.page || 0; epgPages = d.pages || 1;
            const ui = document.getElementById('epgUI');
            ui.classList.remove('hidden');
            const now = new Date(); const mins = now.getHours()*60 + now.getMinutes();
            ui.scrollLeft = mins * (340/60) - 100;
            setupEPGScroll(ui);
            updateNowBar();
            document.getElementById('guideStatus').innerText = `Guide for ${activeInstance.name} — ${d.total || 0} channels` + (activeInstance.online === false ? ' | OFFLINE (cached)' : '');
        } catch (e) { document.getElementById('guideStatus').innerText = 'Guide error: ' + e.message; }
        finally { setBusy(false); }
    }

    function setupEPGScroll(ui) {
        if (epgScroller) { ui.removeEventListener('scroll', epgScroller); epgScroller = null; }
        epgScroller = () => {
            if (epgLoading || epgPage >= epgPages - 1) return;
            if (ui.scrollTop + ui.clientHeight > ui.scrollHeight - 400) loadEPGPage(epgPage + 1);
        };
        ui.addEventListener('scroll', epgScroller);
    }

    async function loadEPGPage(page) {
        if (epgLoading || !activeInstance) return;
        epgLoading = true;
        const status = document.getElementById('guideStatus');
        status.innerText += ' (loading more...)';
        try {
            const d = await fetch(`http://${activeInstance.host}/api/guide?page=${page}`).then(r => r.json());
            appendEPGPage(d);
            epgPage = d.page || page; epgPages = d.pages || epgPages;
            status.innerText = `Guide for ${activeInstance.name} — ${d.total || 0} channels`;
        } catch (e) { /* keep current state on error */ }
        finally { epgLoading = false; }
    }

    function buildEPGHeader() {
        const header = document.getElementById('epg-time-header');
        const dayStart = new Date(); dayStart.setHours(0,0,0,0);
        for (let i = 0; i < 48; i++) {
            const t = new Date(dayStart.getTime() + i*30*60000);
            header.innerHTML += `<div class="time-slot">${t.getHours()%12||12}:${t.getMinutes()===0?'00':'30'} ${t.getHours()>=12?'PM':'AM'}</div>`;
        }
    }

    // Vertical "now" timebar: a 2px line at the current minute position that
    // scrolls with the guide content (inside .epg-table) and spans the channel
    // rows. left = channel column width + nowMinutes * px-per-minute. Refreshed
    // every 60s so it stays accurate while the tab is open.
    let nowBarTimer = null;
    function updateNowBar() {
        const table = document.querySelector('.epg-table');
        if (!table) return;
        let bar = table.querySelector('.now-timebar');
        if (!bar) {
            bar = document.createElement('div'); bar.className = 'now-timebar';
            bar.innerHTML = '<div class="now-head"></div>';
            table.appendChild(bar);
        }
        const now = new Date();
        const mins = now.getHours()*60 + now.getMinutes() + now.getSeconds()/60;
        const px = 340/60;
        const chCol = getComputedStyle(document.documentElement).getPropertyValue('--channel-col-width').trim().replace('px','') || 180;
        bar.style.left = (parseFloat(chCol) + mins * px) + 'px';
        bar.style.background = 'var(--focus, #e74c3c)';
        bar.querySelector('.now-head').textContent = `${now.getHours()%12||12}:${String(now.getMinutes()).padStart(2,'0')}`;
        if (nowBarTimer) clearTimeout(nowBarTimer);
        nowBarTimer = setTimeout(updateNowBar, 60000);
    }
    function stopNowBar() { if (nowBarTimer) { clearTimeout(nowBarTimer); nowBarTimer = null; } }

    function appendEPGPage(data) {
        const rowsCont = document.getElementById('epg-rows-container');
        const byChan = {};
        (data.programmes || []).forEach(p => { (byChan[p.channel] = byChan[p.channel] || []).push(p); });
        const dayStart = new Date(); dayStart.setHours(0,0,0,0);
        // Sort channels by number ascending so the guide reads top-to-bottom
        // like a real TV listing (Ch 1 at the top).
        (data.channels || []).slice().sort((a, b) => {
            const na = Number(a.num), nb = Number(b.num);
            return (isNaN(na) ? Infinity : na) - (isNaN(nb) ? Infinity : nb);
        }).forEach(ch => {
            const num = ch.num, name = ch.name || '', logo = ch.logo || '';
            const row = document.createElement('div'); row.className = 'epg-data-row';
            row.innerHTML = `<div class="epg-channel-name">${logo ? `<img src="${esc(logoURL(logo))}" loading="lazy" onerror="this.style.display='none'">` : ''}<div class="epg-ch-label">${num ? `<div class="epg-ch-num">Ch ${esc(num)}</div>` : ''}<div class="epg-ch-title">${esc(name)}</div></div></div>`;
            const progCont = document.createElement('div'); progCont.className = 'epg-programs-container';
            (byChan[ch.id] || []).forEach(p => {
                const start = parseXMLDate(p.start), stop = parseXMLDate(p.stop);
                const offset = (start - dayStart)/60000, dur = (stop - start)/60000, px = 340/60;
                if (offset < 1440 && (offset+dur) > 0) {
                    const div = document.createElement('div'); div.className = 'epg-program';
                    div.style.left = (offset*px)+'px'; div.style.width = (dur*px)+'px';
                    (p.genre || []).forEach(g => {
                        const t = String(g).toLowerCase();
                        for (const [key,color] of Object.entries(genreColorMap)) { if (t.includes(key) || key.includes(t)) { div.style.backgroundColor = color; return; } }
                    });
                    div.innerHTML = `<b>${esc(p.title || '')}</b>`;
                    div.title = p.title || '';
                    div.onclick = () => {
                        document.querySelectorAll('.epg-program.selected').forEach(e => e.classList.remove('selected'));
                        div.classList.add('selected');
                        showEPGDetail({ title: p.title, desc: p.desc, icon: p.icon, cats: p.genre, channel: name, num, start, stop,
                                        chLogo: logo, vid: p.vid, subTitle: p['sub-title'], length: p.length, stars: p.stars, rating: p.rating,
                                        date: p.date, epnum: p['episode-num'], credits: p.credits, country: p.country,
                                        language: p.language, aspect: p.aspect });
                    };
                    progCont.appendChild(div);
                }
            });
            row.appendChild(progCont); rowsCont.appendChild(row);
        });
    }

    function fmtTime(d) { return `${d.getHours()%12||12}:${String(d.getMinutes()).padStart(2,'0')} ${d.getHours()>=12?'PM':'AM'}`; }

    function cleanPlot(s) {
        if (!s) return '';
        return String(s)
            .replace(/\[COLOR[^\]]*\]\s*[\s\S]*?\s*\[\/COLOR\]/gi, '')  // drop the whole COLOR block
            .replace(/\[[\/]?COLOR[^\]]*\]/gi, '')                       // stray/unclosed color tags
            .replace(/\[[\/]?[BIU]\]/gi, '')                             // [B] [I] [U] formatting tags
            .replace(/\s+/g, ' ').trim();
    }

    function showEPGDetail(p) {
        const box = document.getElementById('epgDetail');
        const chThumb = p.chLogo ? logoURL(p.chLogo) : '';
        const thumb = p.icon ? logoURL(p.icon) : '';
        const meta = [p.num ? 'Ch ' + p.num : '', p.channel || ''].filter(Boolean).join(' \u00b7 ');
        const time = (p.start && p.stop) ? fmtTime(p.start) + ' - ' + fmtTime(p.stop) : '';
        const year = p.date ? p.date.substring(0, 4) : '';
        const rating = [p.rating, p.stars ? p.stars + ' stars' : ''].filter(Boolean).join(' \u00b7 ');
        const credits = [];
        ['director','writer','actor','studio'].forEach(k => {
            const list = p.credits && p.credits[k];
            if (list && list.length) credits.push(`${k.charAt(0).toUpperCase()+k.slice(1)}: ${list.join(', ')}`);
        });
        let html = '';
        if (thumb) html += `<div class="epg-d-imgs"><img class="epg-d-thumb" src="${esc(thumb)}" onerror="this.style.display='none'"></div>`;
        html += `<div class="epg-d-body">`;
        html += `<div class="epg-d-title">${esc(p.title || '')}</div>`;
        if (p.subTitle) html += `<div class="epg-d-meta">${esc(p.subTitle)}</div>`;
        if (meta) html += `<div class="epg-d-meta">${esc(meta)}</div>`;
        if (time) html += `<div class="epg-d-meta">${esc(time)}${p.length ? ' \u00b7 ' + esc(p.length) + 'm' : ''}${year ? ' \u00b7 ' + esc(year) : ''}${p.vid ? ' \u00b7 <a class="epg-d-play" href="' + esc(safeUrl(p.vid)) + '" target="_blank" rel="noopener">&#9654; Play</a>' : ''}</div>`;
        if ((p.cats || []).length) html += `<div class="epg-d-meta">${esc(p.cats.join(' \u00b7 '))}</div>`;
        if (rating) html += `<div class="epg-d-meta">${esc(rating)}</div>`;
        if (p.epnum) html += `<div class="epg-d-meta">S/E ${esc(p.epnum)}</div>`;
        const extras = [p.country, p.language, p.aspect ? p.aspect + ' aspect' : ''].filter(Boolean);
        if (extras.length) html += `<div class="epg-d-meta">${esc(extras.join(' \u00b7 '))}</div>`;
        if (credits.length) html += `<div class="epg-d-meta">${esc(credits.join(' \u00b7 '))}</div>`;
        if (p.desc) html += `<div class="epg-d-desc">${esc(cleanPlot(p.desc))}</div>`;
        html += `</div>`;
        if (chThumb) html += `<img class="epg-d-ch" src="${esc(chThumb)}" onerror="this.style.display='none'">`;
        box.innerHTML = html;
        box.classList.remove('hidden');
    }

    // ===================== SYSTEM INFO =====================
    let pvrData = null;
    let logsData = null;

    async function loadInfo() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING SYSTEM INFO...');
        try {
            // bonjour is the core "meta" snapshot — cache it separately so an
            // offline instance still fills the grid from the last known state.
            const bonjour = await fetchTabData(activeInstance.host, 'bonjour', '/api/bonjour.json');
            let system = {}, pvr = null, logs = null;
            system = await fetchTabData(activeInstance.host, 'system', '/api/system') || {};
            pvr    = await fetchTabData(activeInstance.host, 'pvr', '/api/pvr.json') || null;
            logs   = await fetchTabData(activeInstance.host, 'logs', '/api/logs.json') || null;
            pvrData = pvr;
            logsData = logs;
            document.getElementById('infoStatus').innerText = `System Info for ${activeInstance.name}` + (activeInstance.online === false ? ' | OFFLINE (cached)' : '');
            renderInfoGrid(Object.assign({}, bonjour, system));
            renderPVR();
            renderLogs();
            await renderMultiroom();
            await renderRemotes((bonjour && bonjour.remotes) || {});
        } catch (e) { document.getElementById('infoStatus').innerText = 'System info error: ' + e.message; }
        finally { setBusy(false); }
    }

    async function renderMultiroom() {
        const body = document.getElementById('multiroomBody');
        if (!body) return;
        const entries = Object.entries(serverData || {}).sort(([a], [b]) => a === localName ? -1 : b === localName ? 1 : a.localeCompare(b));
        if (!entries.length) {
            body.innerHTML = '<div style="opacity:0.7">No multi-room instances discovered.</div>';
            return;
        }
        body.innerHTML = '';
        for (const [name, srv] of entries) {
            const row = document.createElement('div');
            row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:6px 4px;border-bottom:1px solid rgba(255,255,255,0.08);gap:10px;';
            const left = document.createElement('div');
            left.style.cssText = 'display:flex;align-items:center;gap:8px;';
            const dot = document.createElement('span');
            dot.className = 'srv-dot ' + (srv.online === false ? 'off' : 'on');
            left.appendChild(dot);
            const label = document.createElement('span');
            label.textContent = `${name} (${srv.host || ''})` + (name === localName ? ' [this instance]' : '');
            left.appendChild(label);
            row.appendChild(left);
            if (name !== localName) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'btn-action';
                btn.textContent = srv.enabled ? 'Disable' : 'Enable';
                btn.onclick = () => toggleMultiroom(name, !srv.enabled);
                row.appendChild(btn);
            }
            body.appendChild(row);
            if (srv.host) {
                hostOnline(srv.host).then(online => {
                    srv.online = online;
                    dot.className = 'srv-dot ' + (online ? 'on' : 'off');
                });
            }
        }
    }

    async function toggleMultiroom(name, enabled) {
        try {
            const res = await fetch('/api/servers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, enabled })
            });
            const json = await res.json();
            if (!res.ok) throw new Error(json.error || 'Failed to update server');
            if (json.servers && json.servers[name]) serverData[name] = json.servers[name];
            else if (serverData[name]) serverData[name].enabled = enabled;
            await init();
            await renderMultiroom();
        } catch (e) {
            alert('Multi-room toggle failed: ' + e.message);
        }
    }

    function fmtTs(ts) { if (!ts || ts < 0) return ''; try { return new Date(ts*1000).toLocaleString(); } catch(e) { return String(ts); } }

    function kvCard(k, v, cls) {
        if (v === undefined || v === null || v === '') return '';
        if (Array.isArray(v)) v = v.length;
        if (typeof v === 'object') v = JSON.stringify(v).slice(0, 80);
        return `<div class="kv-card ${cls||''}"><h4>${esc(k)}</h4><p>${esc(v)}</p></div>`;
    }

    function renderPVR() {
        const view = document.getElementById('pvrFilter').value;
        const body = document.getElementById('pvrBody');
        if (!pvrData) { body.innerHTML = '<div class="empty-note">No PVR data (instance may not be a PVR provider).</div>'; return; }
        const syncCls = s => ({fresh:'good', stale:'bad', outdated:'bad', unknown:''}[s] || '');
        let html = '';
        if (view === 'overview') {
            const m3u = pvrData.m3u || {}, xml = pvrData.xmltv || {}, log = pvrData.log || {};
            html = `<div class="kv-grid">`
                + kvCard('Name', pvrData.name)
                + kvCard('In Sync', pvrData.in_sync ? 'YES' : 'NO', pvrData.in_sync ? 'good' : 'bad')
                + kvCard('PVR Connected', log.pvr_connected ? 'YES' : 'NO', log.pvr_connected ? 'good' : 'bad')
                + kvCard('M3U State', m3u.sync_state, syncCls(m3u.sync_state))
                + kvCard('XMLTV State', xml.sync_state, syncCls(xml.sync_state))
                + kvCard('M3U Channels', m3u.channels)
                + kvCard('XMLTV Channels', xml.channels)
                + kvCard('XMLTV Programmes', xml.programmes)
                + kvCard('Channels Available', log.channels_available)
                + kvCard('Radio Available', log.radio_available)
                + kvCard('M3U Missing EPG', m3u.missing_epg)
                + kvCard('XMLTV Missing Local', xml.missing_from_local)
                + kvCard('Last Update', fmtTs(log.last_update))
                + '</div>';
        } else if (view === 'm3u') {
            const m3u = pvrData.m3u || {};
            html = `<div class="kv-grid">`
                + kvCard('URL', m3u.url)
                + kvCard('Sync State', m3u.sync_state, syncCls(m3u.sync_state))
                + kvCard('Channels', m3u.channels)
                + kvCard('Channel IDs', m3u.channel_ids)
                + kvCard('Last Write', fmtTs(m3u.last_write))
                + kvCard('Missing EPG', m3u.missing_epg, m3u.missing_epg ? 'bad' : 'good')
                + kvCard('Unloaded by PVR', m3u.unloaded_by_pvr, m3u.unloaded_by_pvr ? 'bad' : 'good')
                + '</div>'
                + (m3u.missing_epg && m3u.missing_epg.length ? `<div class="log-list">${m3u.missing_epg.slice(0,50).map(x=>`<div class="log-line err">${esc(x)}</div>`).join('')}</div>` : '');
        } else if (view === 'xmltv') {
            const xml = pvrData.xmltv || {};
            html = `<div class="kv-grid">`
                + kvCard('URL', xml.url)
                + kvCard('Sync State', xml.sync_state, syncCls(xml.sync_state))
                + kvCard('Channels', xml.channels)
                + kvCard('Programmes', xml.programmes)
                + kvCard('Channel IDs', xml.channel_ids)
                + kvCard('Last Write', fmtTs(xml.last_write))
                + kvCard('Missing from Local', xml.missing_from_local, xml.missing_from_local ? 'bad' : 'good')
                + '</div>'
                + (xml.missing_from_local && xml.missing_from_local.length ? `<div class="log-list">${xml.missing_from_local.slice(0,50).map(x=>`<div class="log-line err">${esc(x)}</div>`).join('')}</div>` : '');
        } else if (view === 'log') {
            const log = pvrData.log || {};
            const errs = [].concat(log.m3u_errors||[], log.epg_errors||[]).slice(0,100);
            html = `<div class="kv-grid">`
                + kvCard('PVR Connected', log.pvr_connected ? 'YES' : 'NO', log.pvr_connected ? 'good' : 'bad')
                + kvCard('Provider', log.pvr_provider)
                + kvCard('PVR Instance', log.pvr_instance_id)
                + kvCard('PVR Client', log.pvr_client_id)
                + kvCard('Channels Loaded', log.channels_available)
                + kvCard('M3U Errors', log.m3u_errors)
                + kvCard('EPG Errors', log.epg_errors)
                + kvCard('Connect Failed', log.connect_failed ? 'YES' : 'NO', log.connect_failed ? 'bad' : 'good')
                + kvCard('URL Check Failed', log.url_check_failed ? 'YES' : 'NO', log.url_check_failed ? 'bad' : 'good')
                + kvCard('Load Playlist Started', log.load_playlist && log.load_playlist.started)
                + kvCard('Load EPG Started', log.load_epg && log.load_epg.started)
                + kvCard('Genres Count', log.load_genres && log.load_genres.genres_count)
                + '</div>'
                + (errs.length ? `<div class="log-list">${errs.map(x=>`<div class="log-line err">${esc(x)}</div>`).join('')}</div>` : '');
        } else if (view === 'notifications') {
            const n = pvrData.notifications || {};
            const evs = n.events || [];
            html = `<div class="kv-grid">`
                + kvCard('Last Event', n.last_event)
                + kvCard('Last Time', fmtTs(n.last_time))
                + '</div>'
                + (evs.length ? `<div class="log-list">${evs.slice(-50).map(e=>`<div class="log-line">${esc(typeof e==='string'?e:JSON.stringify(e))}</div>`).join('')}</div>` : '');
        }
        body.innerHTML = html || '<div class="empty-note">No data.</div>';
    }

    function renderLogs() {
        const view = document.getElementById('logsFilter').value;
        const body = document.getElementById('logsBody');
        if (!logsData) { body.innerHTML = '<div class="empty-note">No log data.</div>'; return; }
        // Accept both string entries and the dict style {time, level, message}.
        const fmt = (x) => (typeof x === 'object' && x !== null)
            ? (x.message || x.msg || x.text || [x.time, x.level].filter(Boolean).join(' ') || JSON.stringify(x))
            : x;
        let html = '';
        if (view === 'summary') {
            const s = logsData.summary || {}, sys = logsData.system || {};
            html = `<div class="kv-grid">`
                + kvCard('Project Log Lines', s.project_logs)
                + kvCard('Total Errors', s.total_errors, s.total_errors ? 'bad' : 'good')
                + kvCard('Total Warnings', s.total_warnings, s.total_warnings ? 'warn' : 'good')
                + kvCard('Lines Read', s.log_lines || sys.log_lines)
                + kvCard('Last Modified', s.last_modified)
                + kvCard('Kodi Build', sys.build)
                + kvCard('OS', sys.os)
                + kvCard('Free Memory', sys.memory_free)
                + kvCard('Log Path', sys.log_path)
                + '</div>';
        } else if (view === 'errors') {
            const errs = logsData.errors || [];
            html = `<div class="kv-grid">${kvCard('Error Lines', errs.length, errs.length ? 'bad' : 'good')}</div>`
                + (errs.length ? `<div class="log-list">${errs.slice(-200).map(x=>`<div class="log-line err">${esc(fmt(x))}</div>`).join('')}</div>` : '<div class="empty-note">No errors found.</div>');
        } else if (view === 'project') {
            const proj = logsData.project || [];
            html = `<div class="kv-grid">${kvCard('Project Lines', proj.length)}</div>`
                + (proj.length ? `<div class="log-list">${proj.slice(-300).map(x=>`<div class="log-line">${esc(fmt(x))}</div>`).join('')}</div>` : '<div class="empty-note">No project logs found.</div>');
        } else if (view === 'system') {
            const sys = logsData.system || {};
            html = `<div class="kv-grid">` + Object.entries(sys).map(([k,v]) => kvCard(k, v)).join('') + '</div>';
        }
        body.innerHTML = html || '<div class="empty-note">No data.</div>';
    }

    function renderInfoGrid(bonjour) {
        const grid = document.getElementById('infoGrid');
        grid.innerHTML = '';
        const specs = [
            ['Instance', bonjour.name], ['Host', bonjour.host], ['Addon', bonjour.addon],
            ['Version', bonjour.version], ['Build', bonjour.build], ['Platform', bonjour.platform],
            ['Machine', bonjour.machine], ['Python', bonjour.python],
            ['RAM', bonjour.ram_gb ? bonjour.ram_gb + ' GB' : ''], ['CPUs', bonjour.cpus],
            ['Channels', bonjour.channels], ['Updated', bonjour.updated], ['UUID', bonjour.uuid],
            ['Author', bonjour.author],
        ];
        specs.forEach(([k, v]) => {
            if (v === undefined || v === null || v === '') return;
            const card = document.createElement('div'); card.className = 'info-card';
            card.innerHTML = `<h4>${k}</h4><p>${esc(v)}</p>`;
            grid.appendChild(card);
        });
        // External links
        const links = [
            ['GitHub', bonjour.github], ['Wiki', bonjour.wiki], ['Support', bonjour.support],
            ['README', bonjour.readme_url], ['Changelog', bonjour.changelog_url],
        ].filter(([, u]) => u);
        if (links.length) {
            const card = document.createElement('div'); card.className = 'info-card wide';
            card.innerHTML = '<h4>External Links</h4><div class="res-tags">' + links.map(([k, u]) =>
                `<a class="res-tag" style="text-decoration:none;" href="${esc(u)}" target="_blank" rel="noopener">${k}</a>`).join('') + '</div>';
            grid.appendChild(card);
        }
        if (bonjour.settings) {
            const card = document.createElement('div'); card.className = 'info-card wide';
            // Build the full fragment first, then assign once — a second innerHTML
            // append would auto-close the hidden container and leave the rows
            // outside it (never collapsible).
            let html = '<h4 onclick="toggleInfo(this)" style="cursor:pointer;">Resources <span style="opacity:.5;">(click to expand)</span></h4><div class="res-rows hidden">';
            for (const [k, list] of Object.entries(bonjour.settings)) {
                if (Array.isArray(list) && list.length) {
                    html += `<div class="res-row"><span class="res-key">${k.replace(/_/g,' ')}</span><span class="res-tags">${list.filter(Boolean).map(i=>`<span class="res-tag">${esc(i)}</span>`).join('')}</span></div>`;
                }
            }
            html += (html.includes('res-row') ? '' : '<p style="opacity:.6">None configured</p>') + '</div>';
            card.innerHTML = html;
            grid.appendChild(card);
        }
        // README / Changelog (collapsible, markdown-formatted). README starts
        // expanded with a window tall enough to show the first image.
        [['README', bonjour.readme, false], ['Changelog', bonjour.changelog, true]].forEach(([k, txt, startHidden]) => {
            if (!txt) return;
            const card = document.createElement('div'); card.className = 'info-card wide';
            card.innerHTML = `<h4 onclick="toggleInfo(this)" style="cursor:pointer;">${k} <span style="opacity:.5;">(click to ${startHidden ? 'expand' : 'collapse'})</span></h4>
                <div class="markdown-body ${startHidden ? 'hidden' : ''}">${renderMarkdown(txt)}</div>`;
            grid.appendChild(card);
        });
    }

    function toggleInfo(h) {
        const pre = h.nextElementSibling;
        if (pre) pre.classList.toggle('hidden');
    }

    async function renderRemotes(remotes) {
        const sec = document.getElementById('remotesSection');
        sec.innerHTML = '<h2 style="font-size:1rem;letter-spacing:2px;text-transform:uppercase;border-bottom:1px solid var(--border);padding-bottom:10px;">Remote Endpoints</h2>';
        // These are visualized elsewhere (EPG grid, channel list, Library/Seasons/
        // PVR/Logs tabs) — show a link only.
        const linkOnly = ['m3u', 'xmltv', 'genre', 'channels', 'holidays', 'seasons',
                          'bonjour', 'servers', 'library', 'resume', 'pvr', 'logs'];
        const links = document.createElement('div'); links.className = 'remote-links';
        sec.appendChild(links);
        for (const [key, url] of Object.entries(remotes)) {
            if (linkOnly.includes(key)) {
                const lnk = document.createElement('div'); lnk.className = 'remote-link';
                lnk.innerHTML = `<a href="${esc(url)}" target="_blank" rel="noopener">${key}</a>`;
                links.appendChild(lnk);
                continue;
            }
            const frame = document.createElement('div'); frame.className = 'remote-frame';
            frame.innerHTML = `<div class="frame-title">${key} <span style="opacity:.5;text-transform:none;letter-spacing:0;">— ${esc(url)}</span></div><pre>loading...</pre><div class="remote-status">fetching</div>`;
            sec.appendChild(frame);
            fetch(url).then(r => r.text()).then(text => {
                let pretty = text;
                let kind = 'text';
                // JSON is shown in full - never truncated. ('logs' is link-only above,
                // so the old log-truncation branch that lived here never ran.)
                try { pretty = JSON.stringify(JSON.parse(text), null, 2); kind = 'json'; } catch (e) {}
                frame.querySelector('pre').textContent = pretty;
                frame.querySelector('.remote-status').textContent = `${(text.length/1024).toFixed(1)} KB · ${kind}`;
            }).catch(e => {
                frame.querySelector('pre').textContent = 'Error: ' + e.message;
                frame.querySelector('.remote-status').textContent = 'failed';
            });
        }
        if (links.children.length === 0) links.remove();
    }

    function navigateTab(t) {
        // Row-2 content tabs only — the server bar (row 1) keeps its own active tab.
        // The Channels form is index-based: fetchChannels() rebuilds it, so leaving
        // with edits used to silently discard them.
        if (formDirty() && !confirm('You have unsaved channel edits.\n\nOK discards them and continues.')) return;
        if (t !== 'guide') stopNowBar();
        document.querySelectorAll('.tab-bar .tab, .tab-content').forEach(el => el.classList.remove('active'));
        document.getElementById('btn-'+t).classList.add('active');
        document.getElementById('tab-'+t).classList.add('active');
        if (t === 'channels') loadChannels();
        if (t === 'guide') loadGuide();
        if (t === 'info') loadInfo();
        if (t === 'library') loadLibrary();
        if (t === 'resume') loadResume();
        if (t === 'seasons') loadSeasons();
        if (t === 'settings') loadSettings();
        if (t === 'imports') loadImports();
        if (t === 'groups') loadGroups();
    }

    // ============ SETTINGS / IMPORTS / BACKUPS / GROUPS ============
    // Thin wrappers over the four admin endpoints. Every route already existed
    // server-side (/api/settings, /api/imports, /api/backups, /api/groups) - only
    // the UI was missing. {payload: ...} is understood by all four POST handlers.
    async function getAPI(path) {
        const res = await fetch(`http://${activeInstance.host}${path}`);
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json().catch(() => ({}));
    }

    async function postAPI(path, body) {
        const res = await fetch(`http://${activeInstance.host}${path}`, {
            method: 'POST', headers: authHeaders(), body: JSON.stringify({ payload: body })
        });
        return { ok: res.ok, data: await res.json().catch(() => ({})) };
    }

    // ---- settings -----------------------------------------------------------
    let settingsData = {};     // raw GET /api/settings (string values, bools forced)
    let settingsChanged = {};  // key -> new value; only these get POSTed

    async function loadSettings() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING SETTINGS...');
        try {
            settingsData = await getAPI('/api/settings') || {};
            document.getElementById('settingsStatus').innerText = 'Global settings for ' + activeInstance.name;
            renderSettings();
        } catch (e) {
            document.getElementById('settingsStatus').innerText = 'Settings unavailable: ' + e.message;
        } finally { setBusy(false); }
    }

    function isBoolSetting(v) {
        return typeof v === 'boolean' || v === 'true' || v === 'false';
    }

    const CURATED_SETTINGS = [
        { key: 'Debug_Enable',         label: 'Enable Debugging',             type: 'bool' },
        { key: 'Min_Days',             label: 'Minimum Guide Days',           type: 'number', min: 1, max: 14 },
        { key: 'Max_Days',             label: 'Maximum Guide Days',           type: 'number', min: 1, max: 14 },
        { key: 'Remote_NAME',          label: 'Remote / Instance Name',       type: 'text' },
        { key: 'User_Folder',          label: 'User Folder',                  type: 'text' },
        { key: 'Enable_Grouping',      label: 'Enable Channel Grouping',      type: 'bool' },
        { key: 'Nearest_Holiday',      label: 'Nearest Holiday Fallback',     type: 'bool' },
        { key: 'Enable_ChannelBug',    label: 'Show Channel Bug',             type: 'bool' },
        { key: 'Enable_OnInfo',        label: 'Show Info on Channel Change',  type: 'bool' },
        { key: 'Overlay_Enable',       label: 'Show Up Next Overlay',         type: 'bool' },
        { key: 'Run_While_Playing',    label: 'Update Guide While Playing',   type: 'bool' },
        { key: 'Notify_While_Playing', label: 'Notify While Playing',         type: 'bool' },
        { key: 'Auto_Allow_Servers',   label: 'Auto-Allow Multi-Room Servers',type: 'bool' },
    ];

    function renderSettings() {
        const q = (document.getElementById('settingsFilter').value || '').toLowerCase();
        const items = CURATED_SETTINGS.filter(s =>
            (s.key in settingsData) &&
            (!q || s.label.toLowerCase().includes(q) || s.key.toLowerCase().includes(q))
        );
        settingsChanged = {};  // a re-render discards un-saved edits on purpose
        const body = document.getElementById('settingsBody');
        body.innerHTML = items.length ? items.map(s => {
            const v = settingsData[s.key];
            const on = (v === true || v === 'true');
            const val = (v === true || v === false) ? String(v) : String(v == null ? '' : v);
            let input;
            if (s.type === 'bool') {
                input = `<input type="checkbox" data-k="${esc(s.key)}" ${on ? 'checked' : ''} onchange="markSetting(this)">`;
            } else if (s.type === 'number') {
                input = `<input type="number" data-k="${esc(s.key)}" min="${s.min || 1}" max="${s.max || 30}" value="${esc(val)}" oninput="markSetting(this)" style="width:90px">`;
            } else {
                input = `<input type="text" data-k="${esc(s.key)}" value="${esc(val)}" oninput="markSetting(this)">`;
            }
            return `<div class="field-row" style="justify-content:space-between;margin-bottom:8px">
                <label title="${esc(s.key)}" style="font-size:0.78rem;opacity:0.85">${esc(s.label)}</label>${input}</div>`;
        }).join('') : '<div style="opacity:0.6">No settings match that filter.</div>';
    }

    function markSetting(el) {
        settingsChanged[el.dataset.k] = el.type === 'checkbox' ? el.checked : el.value;
    }

    async function saveSettings() {
        const keys = Object.keys(settingsChanged);
        if (!keys.length) { alert('No settings have been changed.'); return; }
        setBusy(true, 'SAVING SETTINGS...');
        try {
            // Booleans stay booleans so the server takes setSettingBool; everything
            // else round-trips as the same string it was read as.
            const payload = {};
            keys.forEach(k => { payload[k] = settingsChanged[k]; });
            const r = await postAPI('/api/settings', payload);
            if (r.ok && r.data.status === 'ok') { settingsChanged = {}; alert('Settings saved'); }
            else alert('Save failed: ' + (r.data.error || r.data.status || 'unknown'));
        } catch (e) { alert('Save error: ' + e.message); }
        finally { setBusy(false); }
    }

    // ---- imports ------------------------------------------------------------
    let importsData = {};   // {DisplayName: {name: path, channels: [], updated: }}
    let importsList = [];   // display-name keys, index-addressed (paths are not JS-safe)

    async function loadImports() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING IMPORTS...');
        try {
            const d = await getAPI('/api/imports') || {};
            importsData = d.imports || {};
            importsList = Object.keys(importsData);
            document.getElementById('importsStatus').innerText = importsList.length
                ? `${importsList.length} importable file(s) on ${activeInstance.name}`
                : 'No import files found on ' + activeInstance.name;
            document.getElementById('importsBody').innerHTML = importsList.length
                ? importsList.map((n, i) => {
                    const f = importsData[n] || {};
                    const chs = Array.isArray(f.channels) ? f.channels : [];
                    const rows = chs.map(c => {
                        const p = Array.isArray(c.path) ? c.path.join(' | ') : (c.path || '');
                        const g = Array.isArray(c.group) ? c.group.join(', ') : (c.group || '');
                        return `<tr style="border-top:1px solid rgba(255,255,255,0.06)">
                            <td style="padding:4px 8px;opacity:0.75">${esc(String(c.number ?? ''))}</td>
                            <td style="padding:4px 8px"><b>${esc(c.name || '')}</b></td>
                            <td style="padding:4px 8px;opacity:0.8">${esc(c.type || '')}</td>
                            <td style="padding:4px 8px;opacity:0.75">${esc(g)}</td>
                            <td style="padding:4px 8px;opacity:0.65;word-break:break-all">${esc(p)}</td>
                        </tr>`;
                    }).join('');
                    return `<details style="margin-bottom:10px;border:1px solid rgba(255,255,255,0.1);border-radius:6px;padding:6px 10px">
                        <summary style="display:flex;align-items:center;justify-content:space-between;cursor:pointer;gap:10px">
                            <div style="font-size:0.78rem"><b>${esc(n)}</b>
                                <span style="opacity:0.6">&nbsp;${chs.length} channel(s) &middot; ${esc(String(f.updated || 'unknown date'))}</span>
                            </div>
                            <button type="button" class="btn-action" onclick="event.preventDefault();event.stopPropagation();importFile(${i})">Import</button>
                        </summary>
                        <div style="margin-top:8px;overflow-x:auto">
                            ${chs.length
                                ? `<table style="width:100%;border-collapse:collapse;font-size:0.72rem;text-align:left">
                                    <thead><tr style="opacity:0.6">
                                        <th style="padding:4px 8px">#</th>
                                        <th style="padding:4px 8px">Name</th>
                                        <th style="padding:4px 8px">Type</th>
                                        <th style="padding:4px 8px">Groups</th>
                                        <th style="padding:4px 8px">Path</th>
                                    </tr></thead>
                                    <tbody>${rows}</tbody>
                                   </table>`
                                : '<div style="opacity:0.6;font-size:0.72rem">No channels in this file.</div>'}
                        </div>
                    </details>`;
                }).join('')
                : '<div style="opacity:0.6">Nothing to import. Use Backup Now to create one.</div>';
        } catch (e) {
            document.getElementById('importsStatus').innerText = 'Imports unavailable: ' + e.message;
        } finally { setBusy(false); }
    }

    async function importFile(i) {
        const f = importsList[i];
        const file = f ? (importsData[f] || {}).name : '';
        if (!file) return;
        // The server also asks for confirmation on the Kodi side - this only stops
        // a mis-click from reaching it.
        if (!confirm(`Replace your current channels with "${f}"?`)) return;
        setBusy(true, 'IMPORTING...');
        try {
            const r = await postAPI('/api/imports', { file });
            if (r.ok && r.data.status === 'ok') { alert('Import complete'); loadImports(); }
            else alert('Import failed: ' + (r.data.error || r.data.status || 'unknown'));
        } catch (e) { alert('Import error: ' + e.message); }
        finally { setBusy(false); }
    }

    async function createBackup() {
        setBusy(true, 'CREATING BACKUP...');
        try {
            const r = await postAPI('/api/backups', {});
            if (r.ok && r.data.status === 'ok') { alert('Backup created'); loadImports(); }
            else alert('Backup failed: ' + (r.data.error || r.data.status || 'unknown'));
        } catch (e) { alert('Backup error: ' + e.message); }
        finally { setBusy(false); }
    }

    // ---- groups -------------------------------------------------------------
    let groupData = { types: [], user: [] };

    async function loadGroups() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING GROUPS...');
        try {
            const d = await getAPI('/api/groups') || {};
            groupData = { types: d.types || [], user: d.user || [] };
            document.getElementById('groupsStatus').innerText =
                `${groupData.types.length} built-in + ${groupData.user.length} custom group(s)`;
            renderGroups();
        } catch (e) {
            document.getElementById('groupsStatus').innerText = 'Groups unavailable: ' + e.message;
        } finally { setBusy(false); }
    }

    function renderGroups() {
        const chips = arr => arr.map(g =>
            `<span class="btn-toggle" style="display:inline-block;margin:0 6px 6px 0">${esc(g)}</span>`).join('');
        document.getElementById('groupsBody').innerHTML =
            `<div class="section-label">Built-in groups</div>
             <div style="margin-bottom:12px">${groupData.types.length ? chips(groupData.types) : '<span style="opacity:0.6">None.</span>'}</div>
             <div class="section-label">Your groups</div>
             <div>${groupData.user.length ? chips(groupData.user) : '<span style="opacity:0.6">None yet - type a name above to add one.</span>'}</div>`;
    }

    async function addGroup() {
        const el = document.getElementById('newGroup');
        const g = (el.value || '').trim();
        if (!g) return;
        setBusy(true, 'ADDING GROUP...');
        try {
            const r = await postAPI('/api/groups', { group: g });
            if (r.ok && r.data.status === 'ok') { el.value = ''; loadGroups(); }
            else alert('Could not add group: ' + (r.data.status || 'unknown'));
        } catch (e) { alert('Add group error: ' + e.message); }
        finally { setBusy(false); }
    }

    // ===================== LIBRARY =====================
    async function loadLibrary() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING LIBRARY...');
        try {
            const data = await fetchTabData(activeInstance.host, 'library', '/api/library.json');
            // API returns the {type: [items]} map directly — some older exports
            // wrapped it as {library: {...}}, accept both.
            const library = (data && data.library && !Array.isArray(data.library)) ? data.library : (data || {});
            const cont = document.getElementById('libraryGrid');
            cont.innerHTML = '';
            let total = 0;
            let collapsed = {};
            try { collapsed = JSON.parse(localStorage.getItem('libCollapsed') || '{}') || {}; } catch (e) {}
            for (const [type, items] of Object.entries(library)) {
                if (!Array.isArray(items) || !items.length) continue;
                total += items.length;
                const sec = document.createElement('div'); sec.className = 'lib-section';
                const grid = document.createElement('div'); grid.className = 'lib-grid';
                grid.style.display = collapsed[type] ? 'none' : '';
                const head = document.createElement('div'); head.className = 'lib-type'; head.dataset.type = type;
                head.innerHTML = `${collapsed[type] ? '&#9656;' : '&#9662;'} ${esc(type)} (${items.length})`;
                head.addEventListener('click', () => toggleLib(type));
                items.forEach(it => grid.appendChild(buildLibCard(it)));
                sec.appendChild(head); sec.appendChild(grid); cont.appendChild(sec);
            }
            document.getElementById('libraryStatus').innerText = `Library for ${activeInstance.name} — ${total} items` + (activeInstance.online === false ? ' | OFFLINE (cached)' : '');
            if (!total) document.getElementById('libraryStatus').innerText += ' — empty, run Autotune to populate.';
        } catch (e) { document.getElementById('libraryStatus').innerText = 'Library error: ' + e.message; }
        finally { setBusy(false); }
    }

    // ===================== RESUME =====================
    async function loadResume() {
        if (!activeInstance) return;
        setBusy(true, 'LOADING RESUME...');
        const status = document.getElementById('resumeStatus');
        const grid = document.getElementById('resumeGrid');
        try {
            const entries = await fetchTabData(activeInstance.host, 'resume', '/api/resume');
            const list = Array.isArray(entries) ? entries : [];
            if (!list.length) {
                // No resume entries: grey the tab out, show a hint, keep it empty.
                document.getElementById('btn-resume').classList.add('dim');
                status.innerText = 'No resume entries — nothing is paused/in-progress.';
                grid.innerHTML = '';
                return;
            }
            document.getElementById('btn-resume').classList.remove('dim');
            status.innerText = `${list.length} resume entr${list.length === 1 ? 'y' : 'ies'} for ${activeInstance.name}` + (activeInstance.online === false ? ' | OFFLINE (cached)' : '');
            grid.innerHTML = '';
            list.forEach(e => {
                const card = document.createElement('div'); card.className = 'lib-card resume-card';
                const pct = (e.total > 0) ? Math.round((e.position / e.total) * 100) : 0;
                const file = e.file || '';
                const name = file.split(/[\\/]/).pop() || e.key;
                const when = (e.time && e.time > 0) ? new Date(e.time * 1000).toLocaleString() : '';
                card.innerHTML = `<div class="lib-card-title">${esc(name)}</div>`
                    + `<div class="resume-meta">${esc(file)}</div>`
                    + `<div class="resume-bar"><div class="resume-fill" style="width:${pct}%"></div></div>`
                    + `<div class="resume-meta">${pct}% · idx ${e.idx}${when ? ' · ' + esc(when) : ''}${e.instance ? ' · ' + esc(e.instance) : ''}</div>`
                    + `<a class="resume-play" href="${esc(e.url)}" target="_blank" rel="noopener">&#9654; Resume</a>`;
                grid.appendChild(card);
            });
        } catch (e) {
            status.innerText = 'Resume error: ' + e.message;
        }
        finally { setBusy(false); }
    }

    function toggleLib(type) {
        let collapsed = {};
        try { collapsed = JSON.parse(localStorage.getItem('libCollapsed') || '{}') || {}; } catch (e) {}
        collapsed[type] = !collapsed[type];
        try { localStorage.setItem('libCollapsed', JSON.stringify(collapsed)); } catch (e) {}
        document.querySelectorAll('.lib-section').forEach(sec => {
            const head = sec.querySelector('.lib-type');
            if (!head || head.dataset.type !== type) return;
            const grid = sec.querySelector('.lib-grid');
            grid.style.display = collapsed[type] ? 'none' : '';
            head.innerHTML = `${collapsed[type] ? '&#9656;' : '&#9662;'} ${esc(type)} (${grid.children.length})`;
        });
    }

    function buildLibCard(it) {
        const card = document.createElement('div'); card.className = 'lib-card';
        const name = it.name || it.title || it.label || '';
        const logo = it.logo || it.thumb || it.icon || '';
        card.innerHTML = `${logo ? `<img src="${esc(logoURL(logo))}" loading="lazy" onerror="this.closest('.lib-card').classList.add('noimg')">` : ''}
            <div class="lib-body"><h4>${esc(name)}</h4>
            ${it.year ? `<div class="lib-meta">${esc(it.year)}</div>` : ''}
            ${Array.isArray(it.path) && it.path.length ? `<div class="lib-meta">${esc(it.path.length)} path${it.path.length>1?'s':''}</div>` : ''}
            </div>`;
        return card;
    }

    // ===================== SEASONS (calendar + holiday editor) =====================
    let seasonsData = {};
    let holidaysData = {};
    let holidaySnapshot = null; //deep copy taken when the season editor opens - cancelSeasonEdit() restores it
    let seasonsEditKey = null;   // "Month|day"
    let editingHoliday = null;
    let calYear = 0, calMonth = 0;

    const MONTH_NAMES = ['January','February','March','April','May','June','July','August','September','October','November','December'];
    const DOW = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];

    // Kodi JSONRPC filter helper catalogs (same as pvr.iptvsimple smart rules).
    const FILTER_FIELDS = ['title', 'plot', 'genre', 'year', 'tvshow', 'season', 'episode', 'actor',
                           'director', 'studio', 'writer', 'country', 'mpaa', 'set', 'tag', 'dateadded',
                           'playcount', 'runtime', 'rating', 'status', 'originaltitle', 'album', 'artist'];
    const FILTER_OPS = ['contains', 'doesnotcontain', 'is', 'isnot', 'startswith', 'endswith',
                        'greaterthan', 'lessthan', 'after', 'before', 'inthelast', 'regex'];
    const SORT_METHODS = ['title', 'year', 'episode', 'dateadded', 'lastplayed', 'playcount', 'rating', 'runtime', 'sorttitle', 'random'];

    async function loadSeasons() {
        // Seasons/holidays are LOCAL-first: they belong to the instance serving
        // this manager (same origin), and edits are synced out to multiroom
        // instances server-side (WebPoint.syncSeasonalToRemotes). They must NOT
        // follow the selected server-bar instance — the calendar is always the
        // local instance's, regardless of which remote tab is active.
        setBusy(true, 'LOADING SEASONS...');
        try {
            const [sRes, hRes] = await Promise.all([
                fetch('/api/seasons'),
                fetch('/api/holidays')
            ]);
            seasonsData = await sRes.json();
            holidaysData = await hRes.json();
            const now = new Date();
            calYear = now.getFullYear(); calMonth = now.getMonth();
            document.getElementById('seasonsStatus').innerText = `Seasonal content (${localName || 'local instance'}) — click a day to edit. Changes sync to all enabled multiroom instances.`;
            renderSeasons();
        } catch (e) { document.getElementById('seasonsStatus').innerText = 'Seasons error: ' + e.message; }
        finally { setBusy(false); }
    }

    function calShift(d) {
        calMonth += d;
        if (calMonth < 0) { calMonth = 11; calYear--; }
        if (calMonth > 11) { calMonth = 0; calYear++; }
        renderSeasons();
    }

    function calToday() {
        const now = new Date(); calYear = now.getFullYear(); calMonth = now.getMonth();
        renderSeasons();
    }

    function renderSeasons() {
        document.getElementById('calTitle').textContent = `${MONTH_NAMES[calMonth]} ${calYear}`;
        const grid = document.getElementById('seasonsGrid');
        grid.innerHTML = '';
        DOW.forEach(d => { const h = document.createElement('div'); h.className = 'cal-head'; h.textContent = d; grid.appendChild(h); });
        const firstDow = new Date(calYear, calMonth, 1).getDay();
        const daysInMonth = new Date(calYear, calMonth + 1, 0).getDate();
        const days = seasonsData[MONTH_NAMES[calMonth]] || {};
        const now = new Date();
        for (let i = 0; i < firstDow; i++) { const c = document.createElement('div'); c.className = 'cal-blank'; grid.appendChild(c); }
        for (let d = 1; d <= daysInMonth; d++) {
            grid.appendChild(buildSeasonCell(MONTH_NAMES[calMonth], String(d), days[String(d)] || {}, now));
        }
    }

    // Inline calendar-event placeholder for named entries without a logo.
    const CAL_DEFAULT = "data:image/svg+xml," + encodeURIComponent(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" rx="10" fill="#1a4a70"/>' +
        '<rect x="14" y="18" width="52" height="48" rx="6" fill="none" stroke="#5dade2" stroke-width="3"/>' +
        '<line x1="14" y1="32" x2="66" y2="32" stroke="#5dade2" stroke-width="3"/>' +
        '<line x1="26" y1="12" x2="26" y2="24" stroke="#5dade2" stroke-width="3"/>' +
        '<line x1="54" y1="12" x2="54" y2="24" stroke="#5dade2" stroke-width="3"/>' +
        '<circle cx="26" cy="42" r="3" fill="#5dade2"/><circle cx="40" cy="42" r="3" fill="#5dade2"/><circle cx="54" cy="42" r="3" fill="#5dade2"/>' +
        '<circle cx="26" cy="54" r="3" fill="#5dade2"/><circle cx="40" cy="54" r="3" fill="#5dade2"/><circle cx="54" cy="54" r="3" fill="#5dade2"/></svg>');

    function buildSeasonCell(m, day, info, now) {
        const cell = document.createElement('div');
        cell.className = 'cal-cell' + (info.name ? '' : ' empty');
        if (now.getFullYear() === calYear && now.getMonth() === calMonth && now.getDate() === parseInt(day)) cell.classList.add('today');
        if (seasonsEditKey === `${m}|${day}`) cell.classList.add('editing');
        const img = info.logo ? `<img src="${esc(logoURL(info.logo))}" loading="lazy" onerror="this.style.display='none'">`
                              : (info.name ? `<img src="${CAL_DEFAULT}" class="cal-default" alt="">` : '<div class="cal-add">+</div>');
        cell.innerHTML = `
            <div class="cal-day">${day}</div>
            ${img}
            ${info.name ? `<div class="cal-name">${esc(info.name)}</div>` : ''}`;
        cell.onclick = () => editSeasonDay(m, day, info);
        return cell;
    }

    function editSeasonDay(m, day, info) {
        seasonsEditKey = `${m}|${day}`;
        holidaySnapshot = JSON.parse(JSON.stringify(holidaysData)); //pre-edit snapshot for cancelSeasonEdit()
        document.getElementById('editDayLabel').textContent = `${m} ${day}`;
        document.getElementById('editName').value = info.name || '';
        document.getElementById('editTagline').value = info.tagline || '';
        document.getElementById('editKeyword').value = info.keyword || '';
        document.getElementById('editLogo').value = info.logo || '';
        document.getElementById('seasonEdit').classList.remove('hidden');
        syncHolidayBuilder();
        renderSeasons();
    }

    function syncHolidayBuilder() {
        const kw = document.getElementById('editKeyword').value.trim();
        if (!kw) {
            document.getElementById('holEpisodes').innerHTML = '<div class="empty-note">Enter a keyword above to build holiday library rules.</div>';
            document.getElementById('holMovies').innerHTML = '';
            return;
        }
        editingHoliday = kw;
        holidaysData[kw] = holidaysData[kw] || {episodes: [], movies: []};
        renderHolidayType('episodes', holidaysData[kw].episodes || []);
        renderHolidayType('movies', holidaysData[kw].movies || []);
    }

    function renderHolidayType(type, queries) {
        const cont = document.getElementById(type === 'episodes' ? 'holEpisodes' : 'holMovies');
        cont.innerHTML = '';
        queries.forEach((q, i) => cont.appendChild(buildQueryCard(type, i, q)));
    }

    function buildQueryCard(type, idx, q) {
        q = q || {};
        const card = document.createElement('div'); card.className = 'query-card';
        const sort = q.sort || {};
        card.innerHTML = `
            <div class="q-head">
                <span>Query ${idx + 1}</span>
                <label>Sort</label><select class="sort-method" onchange="holidaySortChanged(this)">${SORT_METHODS.map(m => `<option value="${m}" ${sort.method===m?'selected':''}>${m}</option>`).join('')}</select>
                <select class="sort-order" onchange="holidaySortChanged(this)">
                    <option value="ascending" ${sort.order==='ascending'?'selected':''}>ascending</option>
                    <option value="descending" ${sort.order==='descending'?'selected':''}>descending</option>
                </select>
                <span class="q-remove" onclick="removeHolidayQuery('${type}',${idx})">&#10005;</span>
            </div>
            <div class="qb-builder"></div>
            <div class="qb-json"></div>`;
        card._model = q;
        card._type = type;
        card._idx = idx;
        renderFilterBuilder(card.querySelector('.qb-builder'), q.filter || {}, card);
        updateQueryJSON(card);
        return card;
    }

    // Recursive AND/OR filter builder. Containers carry a data-path into the model
    // tree ("" = root filter, "0" = and/or[0], "0.1" = nested group) so add/join
    // mutations edit the real model, not a DOM copy.
    function renderFilterBuilder(cont, node, card, path) {
        cont.dataset.path = path || '';
        cont.innerHTML = '';
        const keys = Object.keys(node).filter(k => k !== 'field' && k !== 'operator' && k !== 'value');
        if (keys.length && node[keys[0]] && Array.isArray(node[keys[0]])) {
            const joinKey = keys[0];
            const children = node[joinKey];
            const join = document.createElement('div'); join.className = 'qb-join';
            join.innerHTML = `<label>Join</label><select onchange="qbJoinChanged(this)"><option value="and" ${joinKey==='and'?'selected':''}>AND</option><option value="or" ${joinKey==='or'?'selected':''}>OR</option></select>`;
            cont.appendChild(join);
            children.forEach((child, i) => {
                const g = document.createElement('div'); g.className = 'qb-group';
                renderFilterBuilder(g, child, card, (path ? path + '.' : '') + i);
                const rm = document.createElement('span'); rm.className = 'q-remove'; rm.textContent = '\u2715';
                rm.onclick = () => { removeModelNode(card, g.dataset.path); renderFromModel(card); };
                g.appendChild(rm);
                cont.appendChild(g);
            });
            const tools = document.createElement('div'); tools.className = 'qb-tools';
            tools.innerHTML = `<button onclick="qbAdd(this,'rule')">+ Rule</button>
                               <button onclick="qbAdd(this,'group')">+ Group</button>`;
            cont.appendChild(tools);
        } else {
            // leaf rule: field / operator / value
            const row = document.createElement('div'); row.className = 'qb-row';
            row.innerHTML = `
                <select class="field" onchange="refreshQueryModel(this)"><option value="">-- field --</option>${FILTER_FIELDS.map(f => `<option value="${f}" ${node.field===f?'selected':''}>${f}</option>`).join('')}</select>
                <select class="op" onchange="refreshQueryModel(this)"><option value="">-- op --</option>${FILTER_OPS.map(o => `<option value="${o}" ${node.operator===o?'selected':''}>${o}</option>`).join('')}</select>
                <input class="val" placeholder="value (comma = list)" value="${esc(Array.isArray(node.value)?node.value.join(', '):node.value||'')}" onchange="refreshQueryModel(this)">
                <span class="q-remove" onclick="removeModelNode(this.closest('.query-card'), this.closest('.qb-group').dataset.path); renderFromModel(this.closest('.query-card'))">&#10005;</span>`;
            cont.appendChild(row);
        }
    }

    function modelAt(filter, path) {
        if (!path) return filter;
        const parts = path.split('.');
        let node = filter;
        for (let i = 0; i < parts.length; i++) {
            const key = node.and ? 'and' : (node.or ? 'or' : null);
            if (!key) return null;
            node = node[key][parseInt(parts[i])];
        }
        return node;
    }

    function removeModelNode(card, path) {
        if (!path) { card._model.filter = {and: []}; return; }
        const parts = path.split('.'); const leaf = parseInt(parts.pop());
        const parent = modelAt(card._model.filter, parts.join('.'));
        if (!parent) return;
        const key = parent.and ? 'and' : (parent.or ? 'or' : null);
        if (key) parent[key].splice(leaf, 1);
    }

    function renderFromModel(card) {
        renderFilterBuilder(card.querySelector('.qb-builder'), card._model.filter || {}, card);
        updateQueryJSON(card);
    }

    function qbJoinChanged(sel) {
        const card = sel.closest('.query-card');
        const path = sel.closest('.qb-group, .qb-builder').dataset.path;
        const node = modelAt(card._model.filter, path);
        if (!node) return;
        const oldKey = node.and ? 'and' : (node.or ? 'or' : 'and');
        const nk = sel.value;
        if (nk !== oldKey) { node[nk] = node[oldKey]; delete node[oldKey]; }
        renderFromModel(card);
    }

    function qbAdd(btn, kind) {
        const card = btn.closest('.query-card');
        const path = btn.closest('.qb-group, .qb-builder').dataset.path;
        const node = modelAt(card._model.filter, path);
        if (!node) return;
        const key = node.and ? 'and' : (node.or ? 'or' : 'and');
        node[key] = node[key] || [];
        node[key].push(kind === 'group' ? {or: []} : {field: '', operator: 'contains', value: []});
        renderFromModel(card);
    }

    function refreshQueryModel(el) {
        const card = el.closest('.query-card');
        const path = el.closest('.qb-group, .qb-builder').dataset.path;
        const node = modelAt(card._model.filter, path);
        if (!node) return;
        node.field = el.closest('.qb-row').querySelector('.field').value;
        node.operator = el.closest('.qb-row').querySelector('.op').value;
        node.value = el.closest('.qb-row').querySelector('.val').value.split(',').map(s=>s.trim()).filter(Boolean);
        updateQueryJSON(card);
    }

    function updateQueryJSON(card) {
        const pre = card.querySelector('.qb-json');
        if (pre) pre.textContent = JSON.stringify({sort: card._model.sort, filter: card._model.filter}, null, 2);
    }

    function holidaySortChanged(sel) {
        const card = sel.closest('.query-card');
        const sort = card._model.sort || {};
        sort.method = card.querySelector('.sort-method').value;
        sort.order = card.querySelector('.sort-order').value;
        card._model.sort = sort;
        updateQueryJSON(card);
    }

    function addHolidayQuery(type) {
        if (!editingHoliday) return;
        const h = holidaysData[editingHoliday];
        h[type] = h[type] || [];
        h[type].push({sort: {method: type === 'movies' ? 'year' : 'episode', order: 'ascending'},
                      filter: {and: [{or: [{field: 'title', operator: 'contains', value: []}]}]}});
        renderHolidayType(type, h[type]);
    }

    function removeHolidayQuery(type, idx) {
        if (!editingHoliday) return;
        holidaysData[editingHoliday][type].splice(idx, 1);
        renderHolidayType(type, holidaysData[editingHoliday][type]);
    }

    function cancelSeasonEdit() {
        // The holiday builder mutates holidaysData in place (add/removeHolidayQuery)
        // and saveSeasonEdit posts the WHOLE object, so a cancelled edit used to be
        // silently written on the next save of any day. Restore the snapshot.
        if (holidaySnapshot) { holidaysData = holidaySnapshot; holidaySnapshot = null; }
        seasonsEditKey = null;
        editingHoliday = null;
        document.getElementById('seasonEdit').classList.add('hidden');
        renderSeasons();
    }

    async function saveSeasonEdit() {
        if (!seasonsEditKey) return;
        const [m, day] = seasonsEditKey.split('|');
        const kw = document.getElementById('editKeyword').value.trim();
        seasonsData[m] = seasonsData[m] || {};
        seasonsData[m][day] = {
            name: document.getElementById('editName').value.trim(),
            tagline: document.getElementById('editTagline').value.trim(),
            keyword: kw,
            logo: storeLogoURL(document.getElementById('editLogo').value)
        };
        if (kw) {
            // Flush builder edits back into the holidays model before saving.
            holidaysData[kw] = holidaysData[kw] || {episodes: [], movies: []};
            ['episodes', 'movies'].forEach(type => {
                const cont = document.getElementById(type === 'episodes' ? 'holEpisodes' : 'holMovies');
                const out = [];
                cont.querySelectorAll('.query-card').forEach(card => out.push(card._model));
                holidaysData[kw][type] = out;
            });
        }
        setBusy(true, 'SAVING...');
        try {
            // Save to the LOCAL instance (same-origin) to match loadSeasons —
            // the calendar is always the local instance's. The server pushes
            // the change out to all enabled multiroom instances.
            const [sRes, hRes] = await Promise.all([
                fetch('/api/seasons', {
                    method: 'POST', headers: authHeaders(),
                    body: JSON.stringify({ payload: seasonsData })
                }),
                fetch('/api/holidays', {
                    method: 'POST', headers: authHeaders(),
                    body: JSON.stringify({ payload: holidaysData })
                })
            ]);
            const sb = await sRes.json().catch(() => ({}));
            const hb = await hRes.json().catch(() => ({}));
            if (sRes.ok && sb.status === 'ok' && hRes.ok && hb.status === 'ok') {
                document.getElementById('seasonsStatus').innerText = `Saved ${m} ${day}${kw ? ' + holiday "' + kw + '"' : ''}`;
                cancelSeasonEdit();
            } else {
                document.getElementById('seasonsStatus').innerText = 'Save failed: ' + (sb.error || hb.error || sRes.status);
            }
        } catch (e) { document.getElementById('seasonsStatus').innerText = 'Save error: ' + e.message; }
        finally { setBusy(false); }
    }

    // ===================== NOW PLAYING =====================
    let npDismissed = false;

    function dismissNowPlaying() { npDismissed = true; document.getElementById('nowPlaying').style.display = 'none'; }

    async function pollNowPlaying() {
        if (!activeInstance || npDismissed) return;
        const w = document.getElementById('nowPlaying');
        try {
            const res = await fetch(`http://${activeInstance.host}/api/playback`);
            const p = await res.json();
            if (!p || !p.is_playing || !p.is_pseudotv) { w.style.display = 'none'; return; }
            const item = p.item || {};
            const img = document.getElementById('npImg');
            const src = logoURL(item.thumb || item.logo || (p.channel && p.channel.logo) || '');
            img.src = src || '';
            img.style.display = src ? '' : 'none';
            document.getElementById('npTitle').textContent = item.title || (p.channel && p.channel.name) || '';
            const parts = [];
            if (p.channel && p.channel.name) parts.push(p.channel.name);
            if (p.channel && p.channel.number) parts.push('Ch ' + p.channel.number);
            if (item.season && item.episode) parts.push(`S${item.season}E${item.episode}`);
            else if (item.year) parts.push(item.year);
            document.getElementById('npMeta').textContent = parts.join(' \u00b7 ');
            w.style.display = 'flex';
        } catch (e) { /* keep previous state on transient errors */ }
    }
    setInterval(pollNowPlaying, 3000);

    // ===================== BUILD STATUS =====================
    let bsDismissed = false;

    function dismissBuildStatus() { bsDismissed = true; document.getElementById('buildStatus').style.display = 'none'; }

    async function pollBuildStatus() {
        if (!activeInstance || bsDismissed) return;
        const w = document.getElementById('buildStatus');
        try {
            const res = await fetch(`http://${activeInstance.host}/api/build`);
            const b = await res.json();
            if (b.idle) { w.style.display = 'none'; return; }
            document.getElementById('bsTitle').textContent = b.building
                ? (b.channel || 'Building channels...')
                : (b.pending ? 'Tasks queued...' : 'Working...');
            document.getElementById('bsFill').style.width = (b.pct || 0) + '%';
            // Logo only belongs to the channel being built — hide it when just
            // draining queue tasks so the empty box doesn't show a stale icon.
            const img = document.getElementById('bsImg');
            if (b.building && b.logo) {
                img.src = logoURL(b.logo);
                img.style.display = '';
            } else {
                img.style.display = 'none';
            }
            const meta = [];
            if (b.building && b.total) meta.push(`${b.built}/${b.total} channels`);
            if (b.pending) meta.push(`${b.pending} queued`);
            const other = (b.running || []).filter(n => n !== 'buildChannels');
            if (other.length) meta.push(other.join(', '));
            if (b.running_more) meta.push(`+${b.running_more} more`);
            document.getElementById('bsMeta').textContent = meta.join(' \u00b7 ') || 'Working...';
            w.style.display = 'flex';
        } catch (e) { /* keep previous state on transient errors */ }
    }
    setInterval(pollBuildStatus, 3000);

    window.onload = init;
