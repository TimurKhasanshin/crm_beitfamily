/* ── CONFIG ──────────────────────────────────────────────────────────────── */
const API = ['3000','5500'].includes(location.port)
  ? location.protocol + '//' + location.hostname + ':8000'
  : '';

/* ── STATE ───────────────────────────────────────────────────────────────── */
const state = {
  token:      localStorage.getItem('bf_token') || '',
  addrLang:   localStorage.getItem('bf_addr_lang') || 'en',
  agent:      null,
  stats:      null,
  properties: [],
  clients:    [],
  showings:   [],
  tasks:      [],
  weekDots:   {},
  selectedPropertyId: null,
  propDealFilter:   '',
  propSearchText:   '',
  propCity:         '',
  propType:         '',
  propRoomsMin:     '',
  propPriceMin:     '',
  propPriceMax:     '',
  propFeatures:     {},        // { is_exclusive:true, has_mamad:true, ... }
  propFacetsLoaded: false,
  clientTypeFilter: '',
  clientSearchText: '',
  leases:            [],
  leaseStatusFilter: '',
  leaseSearchText:   '',
  currentWeekStart: getMondayOf(new Date()),
  selectedDate:     isoDate(new Date()),
};

/* ── HELPERS ─────────────────────────────────────────────────────────────── */
function getMondayOf(date) {
  const d = new Date(date);
  const day = d.getDay();
  const diff = d.getDate() - day + (day === 0 ? -6 : 1);
  d.setDate(diff);
  d.setHours(0,0,0,0);
  return d;
}

/* ── ADDRESS LANGUAGE HELPER ─────────────────────────────────────────────── */
function getAddr(prop, field = 'address') {
  // Priority: preferred lang → en → ru → he → any
  const lang = state.addrLang || 'en';
  const keys = {
    address: { en: 'address', ru: 'address_ru', he: 'address_he' },
    city:    { en: 'city',    ru: 'city_ru',    he: 'city_he'    },
  };
  const map   = keys[field] || keys.address;
  const order = lang === 'en' ? ['en','ru','he'] :
                lang === 'ru' ? ['ru','en','he'] :
                                ['he','en','ru'];
  for (const l of order) {
    const val = prop[map[l]];
    if (val && val.trim()) return val;
  }
  return prop[field] || '—';
}

function setAddrLang(lang) {
  state.addrLang = lang;
  localStorage.setItem('bf_addr_lang', lang);
  updateAddrLangButtons();
  // Persist to agent profile
  apiFetch('/auth/me', { method: 'PATCH', body: JSON.stringify({ preferred_address_lang: lang }) }).catch(() => {});
  // Re-render wherever addresses are shown
  if (state.properties.length) renderProperties();
  const active = document.querySelector('.page.active')?.id?.replace('page-','');
  if (active === 'home') renderHome();
  if (active === 'calendar') renderCalendar();
  // Если открыта карточка объекта — перерисуем её на новом языке
  if (App._openPropId && document.getElementById('detail-overlay')?.classList.contains('open')) {
    loadPropertyDetail(App._openPropId);
  }
}

function updateAddrLangButtons() {
  document.querySelectorAll('.addr-lang-btn').forEach(btn => {
    const isActive = btn.dataset.addrLang === state.addrLang;
    btn.style.background  = isActive ? 'var(--navy-pale)' : 'transparent';
    btn.style.borderColor = isActive ? 'var(--navy)'      : 'var(--border)';
    btn.style.color       = isActive ? 'var(--navy)'      : 'var(--text)';
    btn.style.fontWeight  = isActive ? '600'              : '500';
  });
}

function fmtPrice(n) {
  if (!n && n !== 0) return '—';
  return Number(n).toLocaleString('ru');
}

function fmtTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return d.getHours().toString().padStart(2,'0') + ':' + d.getMinutes().toString().padStart(2,'0');
}

function fmtDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  const months = t('months_short');
  const m = Array.isArray(months) ? months : t('months');
  return d.getDate() + ' ' + (m[d.getMonth()] || '');
}

function isoDate(date) {
  // Use local timezone — toISOString() returns UTC which causes date shifts
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function initials(name) {
  return (name || '').split(' ').map(w => w[0]).join('').slice(0,2).toUpperCase();
}

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

/* ── API ─────────────────────────────────────────────────────────────────── */
async function apiFetch(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: {
      'Content-Type': 'application/json',
      ...(state.token ? { Authorization: 'Bearer ' + state.token } : {}),
    },
    ...opts,
  });
  if (res.status === 401) {
    // Token expired or invalid — redirect to login
    state.token = '';
    localStorage.removeItem('bf_token');
    showLogin();
    throw new Error('Unauthorized');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  if (res.status === 204) return null;
  return res.json();
}

async function apiFetchForm(path, formData) {
  const res = await fetch(API + path, {
    method: 'POST',
    headers: { ...(state.token ? { Authorization: 'Bearer ' + state.token } : {}) },
    body: formData,
  });
  if (res.status === 401) { state.token=''; localStorage.removeItem('bf_token'); showLogin(); throw new Error('Unauthorized'); }
  if (!res.ok) { const err = await res.json().catch(() => ({})); throw new Error(err.detail || `HTTP ${res.status}`); }
  return res.json();
}

/* ── WHATSAPP BROADCAST ──────────────────────────────────────────────────── */
function openBroadcast() {
  const ids = (state.clients || []).filter(c => c.phone).map(c => c.id);
  App._bcIds = ids;
  document.getElementById('bc-recipients').textContent = t('bc_recipients') + ' ' + ids.length;
  document.getElementById('bc-text').value = '';
  document.getElementById('bc-file').value = '';
  document.getElementById('bc-result').innerHTML = '';
  openModal('modal-broadcast');
}

async function sendBroadcast() {
  const ids = App._bcIds || [];
  if (!ids.length) { toast(t('bc_no_recipients'), true); return; }
  const text = document.getElementById('bc-text').value.trim();
  const file = document.getElementById('bc-file').files[0];
  if (!text && !file) { toast(t('bc_empty'), true); return; }
  const btn = document.getElementById('bc-send');
  btn.disabled = true;
  document.getElementById('bc-result').innerHTML = '⏳ ' + t('bc_sending');
  try {
    const fd = new FormData();
    fd.append('text', text);
    fd.append('client_ids', ids.join(','));
    if (file) fd.append('file', file);
    const r = await apiFetchForm('/whatsapp/broadcast', fd);
    document.getElementById('bc-result').innerHTML =
      `✅ ${t('bc_done')}: ${r.sent}/${r.total}` +
      (r.failed ? ` · ${t('bc_failed')}: ${r.failed}` : '') +
      (r.skipped ? ` · ${t('bc_skipped')}: ${r.skipped}` : '');
  } catch(e) {
    document.getElementById('bc-result').innerHTML = '❌ ' + e.message;
  } finally { btn.disabled = false; }
}

/* ── AUTH ────────────────────────────────────────────────────────────────── */
async function login(email, password) {
  const form = new URLSearchParams({ username: email, password });
  const res = await fetch(API + '/auth/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: form,
  });
  if (!res.ok) throw new Error(t('err_wrong_pass'));
  const data = await res.json();
  state.token = data.access_token;
  localStorage.setItem('bf_token', state.token);
}

function logout() {
  state.token = '';
  localStorage.removeItem('bf_token');
  showLogin();
}

/* ── NAVIGATION ──────────────────────────────────────────────────────────── */
function PAGE_TITLES(s) {
  const map = { home:'topbar_home', objects:'topbar_objects', crm:'topbar_clients', leads:'topbar_leads', calendar:'topbar_calendar', leases:'topbar_leases', profile:'topbar_profile' };
  return t(map[s] || s);
}

// ── Мобильное меню-гамбургер ──────────────────────────────────────────────────
function toggleSidebar() {
  document.querySelector('.sidebar')?.classList.toggle('open');
  document.getElementById('sidebar-overlay')?.classList.toggle('show');
}
function closeSidebar() {
  document.querySelector('.sidebar')?.classList.remove('open');
  document.getElementById('sidebar-overlay')?.classList.remove('show');
}

// ── Принудительное обновление (сброс кэша PWA + перезагрузка) ──────────────────
async function forceUpdate() {
  try {
    if ('serviceWorker' in navigator) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map(r => r.update().catch(() => {})));
    }
    if (window.caches) {
      const keys = await caches.keys();
      await Promise.all(keys.map(k => caches.delete(k)));
    }
  } catch (e) { /* ignore */ }
  // bust HTTP-кэш и перезагрузить
  const u = new URL(location.href);
  u.searchParams.set('_r', Date.now());
  location.replace(u.toString());
}

function navTo(section) {
  closeSidebar();
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  document.getElementById('page-' + section)?.classList.add('active');
  document.querySelectorAll('.nav-item').forEach(n => {
    if (n.dataset.section === section) n.classList.add('active');
  });
  document.getElementById('topbar-title').textContent = PAGE_TITLES(section);

  // Lazy-load data on navigation
  if (section === 'home')     loadHome();
  if (section === 'objects')  loadProperties();
  if (section === 'crm')      loadClients();
  if (section === 'leads')    loadLeadsAgent();
  if (section === 'calendar') loadCalendar();
  if (section === 'leases')   loadLeases();
  if (section === 'profile')  loadProfile();
}

/* ── DATA LOADERS ────────────────────────────────────────────────────────── */
async function loadHome() {
  try {
    const [stats, tasks, props, showings] = await Promise.all([
      apiFetch('/stats/agent'),
      apiFetch('/tasks/?is_done=false&on_date=' + isoDate(new Date())),
      apiFetch('/properties/?sort_by=created_at&limit=1'),
      apiFetch('/showings/?on_date=' + isoDate(new Date())),
    ]);
    state.stats    = stats;
    state.tasks    = tasks;
    state.showings = showings;
    if (props.length) state.properties = props;
    renderHome();
  } catch(e) { toast(e.message, true); }
}

async function loadProperties() {
  setLoading('props-grid', true);
  try {
    if (!state.propFacetsLoaded) await loadPropFacets();
    const params = new URLSearchParams();
    if (state.propDealFilter)  params.set('deal_type', state.propDealFilter);
    if (state.propSearchText)  params.set('q', state.propSearchText);
    if (state.propCity)        params.set('city', state.propCity);
    if (state.propType)        params.set('property_type', state.propType);
    if (state.propRoomsMin)    params.set('rooms_min', state.propRoomsMin);
    if (state.propPriceMin)    params.set('price_min', state.propPriceMin);
    if (state.propPriceMax)    params.set('price_max', state.propPriceMax);
    if (state.propLeaseFrom)   params.set('lease_end_from', state.propLeaseFrom);
    if (state.propLeaseTo)     params.set('lease_end_to', state.propLeaseTo);
    Object.entries(state.propFeatures).forEach(([k, v]) => { if (v) params.set(k, 'true'); });
    state.properties = await apiFetch('/properties/?' + params);
    renderProperties();
  } catch(e) { toast(e.message, true); }
}

// Один раз подгружаем полный список, чтобы наполнить выпадающие города/типы
async function loadPropFacets() {
  try {
    const all = await apiFetch('/properties/?limit=2000');
    const cities = [...new Set(all.map(p => p.city).filter(c => c && c !== '—'))].sort();
    const types  = [...new Set(all.map(p => p.property_type).filter(Boolean))].sort();
    const citySel = document.getElementById('prop-f-city');
    const typeSel = document.getElementById('prop-f-type');
    if (citySel) citySel.innerHTML = `<option value="">${t('filter_city_all')}</option>` +
      cities.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
    if (typeSel) typeSel.innerHTML = `<option value="">${t('filter_type_all')}</option>` +
      types.map(ty => `<option value="${esc(ty)}">${esc(ptypeLabel(ty))}</option>`).join('');
    state.propFacetsLoaded = true;
  } catch(e) { /* фасеты необязательны */ }
}

async function loadClients() {
  setLoading('clients-list', true);
  try {
    const params = new URLSearchParams();
    if (state.clientTypeFilter)  params.set('client_type', state.clientTypeFilter);
    if (state.clientSearchText)  params.set('q', state.clientSearchText);
    state.clients = await apiFetch('/clients/?' + params);
    renderClients();
  } catch(e) { toast(e.message, true); }
}

async function loadLeases() {
  setLoading('leases-list', true);
  try {
    const params = new URLSearchParams();
    if (state.leaseStatusFilter) params.set('status', state.leaseStatusFilter);
    state.leases = await apiFetch('/leases/?' + params);
    renderLeases();
  } catch(e) { toast(e.message, true); }
}

function _leaseDate(iso) {
  if (!iso) return '—';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}.${m[2]}.${m[1]}` : iso;
}

function setLeaseStatusFilter(val, el) {
  state.leaseStatusFilter = val;
  document.querySelectorAll('#lease-chips .chip').forEach(c => c.classList.remove('active'));
  if (el) el.classList.add('active');
  loadLeases();
}

function onLeaseSearch(val) {
  state.leaseSearchText = (val || '').toLowerCase();
  renderLeases();
}

function _leaseDaysToEnd(l) {
  if (!l.end_date) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(l.end_date);
  if (!m) return null;
  const end = new Date(+m[1], +m[2]-1, +m[3]);
  const today = new Date(); today.setHours(0,0,0,0);
  return Math.round((end - today) / 86400000);
}

function toggleLeaseFilters() {
  const p = document.getElementById('lease-filters-panel');
  if (p) p.style.display = (p.style.display === 'none' || !p.style.display) ? 'grid' : 'none';
}
function onLeaseFilter() { renderLeases(); }
function resetLeaseFilters() {
  ['lf-a-city','lf-a-price-min','lf-a-price-max'].forEach(id => { const e = document.getElementById(id); if (e) e.value=''; });
  const term = document.getElementById('lf-a-term'); if (term) term.value='';
  renderLeases();
}

function renderLeases() {
  const box = document.getElementById('leases-list');
  if (!box) return;
  let list = state.leases || [];
  const q = state.leaseSearchText;
  if (q) {
    list = list.filter(l =>
      (l.property_address || '').toLowerCase().includes(q) ||
      (l.tenant_name || '').toLowerCase().includes(q) ||
      (l.landlord_name || '').toLowerCase().includes(q) ||
      (l.tenant_phone || '').includes(q) ||
      (l.landlord_phone || '').includes(q)
    );
  }
  const term = document.getElementById('lf-a-term')?.value || '';
  const city = (document.getElementById('lf-a-city')?.value || '').toLowerCase().trim();
  const pmin = document.getElementById('lf-a-price-min')?.value;
  const pmax = document.getElementById('lf-a-price-max')?.value;
  if (term || city || pmin || pmax) {
    list = list.filter(l => {
      if (city) {
        const c = [l.property_city, l.property_city_ru, l.property_city_he, l.property_address]
          .map(x => (x||'').toLowerCase()).join(' ');
        if (!c.includes(city)) return false;
      }
      if (pmin !== '' && pmin != null && !(Number(l.rent_price) >= +pmin)) return false;
      if (pmax !== '' && pmax != null && !(Number(l.rent_price) <= +pmax)) return false;
      if (term) {
        const d = _leaseDaysToEnd(l);
        if (term === 'soon'    && !(d !== null && d >= 0 && d <= 30)) return false;
        if (term === 'overdue' && !(d !== null && d < 0)) return false;
      }
      return true;
    });
  }
  if (!list.length) {
    box.innerHTML = `<div class="empty-state">${t('no_leases')}</div>`;
    return;
  }
  const statusMeta = {
    active:   { cls: 'ss-confirmed', lbl: t('lease_status_active') },
    expired:  { cls: 'ss-pending',   lbl: t('lease_status_expired') },
    archived: { cls: 'ss-done',      lbl: t('lease_status_archived') },
  };
  box.innerHTML = list.map(l => {
    const sm = statusMeta[l.status] || statusMeta.archived;
    const price = l.rent_price ? '₪' + fmtPrice(l.rent_price) + ' ' + t('per_month') : '—';
    const scan = l.contract_url
      ? `<a class="btn btn-outline btn-sm" href="${esc(l.contract_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()"><i class="ti ti-file-text"></i> ${t('lease_open_scan')}</a>`
      : '';
    const _openBtn = (fn, id) => id
      ? ` <button class="btn-icon" style="padding:0 5px" onclick="event.stopPropagation();App.${fn}('${id}')" title="↗"><i class="ti ti-external-link"></i></button>`
      : '';
    return `<div class="card lease-card" style="cursor:pointer" onclick="App.openLeaseModal('${l.id}')">
      <div class="lease-head">
        <div class="lease-addr"><i class="ti ti-map-pin"></i> ${esc(l.property_address || '—')}${_openBtn('openProperty', l.property_id)}</div>
        <span class="show-status ${sm.cls}">${sm.lbl}</span>
      </div>
      <div class="lease-grid">
        <div><div class="lease-lbl">${t('lease_tenant')}</div><div class="lease-val">${esc(l.tenant_name || '—')}${l.tenant_phone ? ' · ' + esc(l.tenant_phone) : ''}${_openBtn('openClientModal', l.tenant_id)}</div></div>
        <div><div class="lease-lbl">${t('lease_landlord')}</div><div class="lease-val">${esc(l.landlord_name || '—')}${l.landlord_phone ? ' · ' + esc(l.landlord_phone) : ''}${_openBtn('openClientModal', l.landlord_id)}</div></div>
        <div><div class="lease-lbl">${t('lease_period')}</div><div class="lease-val">${_leaseDate(l.move_in_date)} — ${_leaseDate(l.end_date)}</div></div>
        <div><div class="lease-lbl">${t('lease_rent')}</div><div class="lease-val">${price}</div></div>
      </div>
      ${l.notes ? `<div class="lease-notes">${esc(l.notes)}</div>` : ''}
      ${scan ? `<div class="lease-actions">${scan}</div>` : ''}
    </div>`;
  }).join('');
}

/* ── LEADS (лиды) ────────────────────────────────────────────────────────── */
const LEAD_SOURCES_A = ['whatsapp','telegram','facebook','instagram','site','marketplace','yad2','call','referral','other'];
function leadSrcLbl(s){ return s ? t('lead_src_'+s) : '—'; }
function leadKindLbl(k){ return k ? t('lead_k_'+k) : '—'; }
function leadStLbl(s){ return s ? t('lead_st_'+s) : '—'; }
function leadQLbl(q){ return q ? t('lead_q_'+q) : '—'; }
function leadStCls(s){ return { new:'ss-pending', accepted:'ss-confirmed', in_progress:'ss-confirmed', waiting:'ss-pending', closed:'ss-done' }[s] || 'ss-pending'; }

async function loadLeadsAgent() {
  setLoading('leads-list', true);
  try {
    const params = new URLSearchParams();
    if (state.leadStatusFilterA) params.set('status', state.leadStatusFilterA);
    state.leadsA = await apiFetch('/leads/?' + params);
    renderLeadsAgent();
  } catch(e) { toast(e.message, true); }
}

function setLeadStatusFilter(val, el) {
  state.leadStatusFilterA = val;
  document.querySelectorAll('#lead-chips .chip').forEach(c => c.classList.remove('active'));
  if (el) el.classList.add('active');
  loadLeadsAgent();
}

function onLeadSearch(val) {
  state.leadSearchTextA = (val || '').toLowerCase();
  renderLeadsAgent();
}

function renderLeadsAgent() {
  const box = document.getElementById('leads-list');
  if (!box) return;
  let list = state.leadsA || [];
  const q = state.leadSearchTextA;
  if (q) {
    list = list.filter(l =>
      (l.client_name || l.name || '').toLowerCase().includes(q) ||
      (l.phone || '').includes(q) ||
      (l.email || '').toLowerCase().includes(q)
    );
  }
  if (!list.length) {
    box.innerHTML = `<div class="empty-state">${t('lead_empty')}</div>`;
    return;
  }
  box.innerHTML = list.map(l => {
    const contact = [l.phone, l.email].filter(Boolean).map(esc).join(' · ');
    const name = esc(l.client_name || l.name || '—');
    const openClientBtn = l.client_id
      ? ` <button class="btn-icon" style="padding:0 5px" onclick="event.stopPropagation();App.openClientModal('${l.client_id}')" title="${esc(t('open_client') || 'Открыть клиента')}"><i class="ti ti-external-link"></i></button>`
      : '';
    return `<div class="card lease-card" style="cursor:pointer" onclick="App.openLeadCard('${l.id}')">
      <div class="lease-head">
        <div class="lease-addr"><i class="ti ti-flame"></i> ${name}${openClientBtn}</div>
        <span class="show-status ${leadStCls(l.status)}">${esc(leadStLbl(l.status))}</span>
      </div>
      <div class="lease-grid">
        <div><div class="lease-lbl">${t('lead_f_source')}</div><div class="lease-val">${esc(leadSrcLbl(l.source))}</div></div>
        <div><div class="lease-lbl">${t('lead_f_kind')}</div><div class="lease-val">${l.deal_kind ? esc(leadKindLbl(l.deal_kind)) : '—'}</div></div>
        <div><div class="lease-lbl">${t('lead_f_qual')}</div><div class="lease-val">${l.qualification ? esc(leadQLbl(l.qualification)) : '—'}</div></div>
        <div style="grid-column:1 / -1"><div class="lease-lbl">${t('lead_f_contact')}</div><div class="lease-val">${contact || '—'}</div></div>
        ${l.property_address ? `<div style="grid-column:1 / -1"><div class="lease-lbl">${t('lead_f_object')}</div><div class="lease-val">${esc(l.property_address)}${l.property_id ? ` <button class="btn-icon" style="padding:0 5px" onclick="event.stopPropagation();App.openProperty('${l.property_id}')" title="${esc(t('open_object') || 'Открыть объект')}"><i class="ti ti-external-link"></i></button>` : ''}</div></div>` : ''}
      </div>
    </div>`;
  }).join('');
}

function _fillLeadSourceSelect() {
  const sel = document.getElementById('lead-a-source');
  if (sel) sel.innerHTML = `<option value="">—</option>` +
    LEAD_SOURCES_A.map(s => `<option value="${s}">${esc(leadSrcLbl(s))}</option>`).join('');
}

async function createClientFromLead() {
  const id = App._editingLeadId;
  if (!id) return;
  const btn = document.getElementById('lead-a-mkclient');
  if (btn) btn.disabled = true;
  try {
    const c = await apiFetch('/leads/' + id + '/create-client', { method: 'POST' });
    toast(t('lead_client_created') + (c && c.name ? ': ' + c.name : ''));
    App._editingLeadClientId = c.id;
    if (btn) btn.style.display = 'none';
    // привязать в комбобоксе и обновить список заявок
    try { selectComboItem('lead-client', c.id, c.name || ''); } catch(e){}
    if (document.getElementById('page-leads')?.classList.contains('active')) loadLeadsAgent();
  } catch(e) {
    toast(e.message, true);
  } finally { if (btn) btn.disabled = false; }
}

function openLeadLinked(which) {
  const id = getComboValue(which);
  if (!id) { toast(t('lead_link_empty') || 'Не выбрано', true); return; }
  closeModal('modal-lead-a');
  if (which === 'lead-client') openClientModal(id);
  else openProperty(id);
}

async function _initLeadCombos(preClient, preProp) {
  if (!state.clients.length)    state.clients = await apiFetch('/clients/').catch(() => []);
  if (!state.properties.length) state.properties = await apiFetch('/properties/?limit=200').catch(() => []);
  const clientItems = state.clients.map(c => ({ id: c.id, main: c.name, sub: c.phone || '', tags: [c.email || ''] }));
  initCombo('lead-client', clientItems, {
    remoteSearch: async (q) => (await apiFetch('/clients/?q=' + encodeURIComponent(q)).catch(() => []))
      .map(c => ({ id: c.id, main: c.name, sub: c.phone || '', tags: [] })),
  });
  resetCombo('lead-client');
  const propToItem = p => ({ id: p.id, main: getAddr(p,'address') + ', ' + getAddr(p,'city'),
    sub: [p.rooms ? p.rooms + ' ' + t('rooms') : null, p.price ? '₪' + fmtPrice(p.price) : null].filter(Boolean).join(' · '),
    tags: [p.city || '', p.neighborhood || ''] });
  initCombo('lead-prop', state.properties.map(propToItem), {
    remoteSearch: async (q) => (await apiFetch('/properties/?limit=50&q=' + encodeURIComponent(q)).catch(() => [])).map(propToItem),
  });
  resetCombo('lead-prop');
  if (preClient && preClient.id) selectComboItem('lead-client', preClient.id, preClient.name || '');
  if (preProp && preProp.id)     selectComboItem('lead-prop', preProp.id, preProp.address || '');
}

async function openLeadCard(id) {
  _fillLeadSourceSelect();
  const _cb = document.getElementById('lead-a-contacts');
  if (_cb) _cb.style.display = _contactsSupported() ? '' : 'none';
  const setV = (el, v) => { const e = document.getElementById(el); if (e) e.value = v ?? ''; };
  const cw = document.getElementById('lead-a-comments-wrap');
  const del = document.getElementById('lead-a-delete');
  if (!id) {
    App._editingLeadId = null;
    _setText('lead-a-title', t('lead_new'));
    ['lead-a-id','lead-a-name','lead-a-phone','lead-a-email','lead-a-campaign','lead-a-notes'].forEach(x => setV(x, ''));
    setV('lead-a-source',''); setV('lead-a-kind',''); setV('lead-a-status','new'); setV('lead-a-qual',''); setV('lead-a-outcome','');
    if (cw) cw.style.display = 'none';
    if (del) del.style.display = 'none';
    const mk0 = document.getElementById('lead-a-mkclient'); if (mk0) mk0.style.display = 'none';
    _initLeadCombos(null, null);
    openModal('modal-lead-a');
    return;
  }
  try {
    const l = await apiFetch('/leads/' + id);
    App._editingLeadId = l.id;
    _setText('lead-a-title', l.client_name || l.name || t('lead_title'));
    setV('lead-a-id', l.id);
    setV('lead-a-name', l.name || l.client_name || '');
    setV('lead-a-phone', l.phone || '');
    setV('lead-a-email', l.email || '');
    setV('lead-a-campaign', l.ad_campaign || '');
    setV('lead-a-notes', l.notes || '');
    setV('lead-a-source', l.source || '');
    setV('lead-a-kind', l.deal_kind || '');
    setV('lead-a-status', l.status || 'new');
    setV('lead-a-qual', l.qualification || '');
    setV('lead-a-outcome', l.outcome || '');
    _renderLeadComments(l.comments || []);
    if (cw) cw.style.display = '';
    if (del) del.style.display = '';
    App._editingLeadClientId = l.client_id || null;
    const mk = document.getElementById('lead-a-mkclient');
    if (mk) mk.style.display = l.client_id ? 'none' : '';
    _initLeadCombos(
      l.client_id ? { id: l.client_id, name: l.client_name || l.name || '' } : null,
      l.property_id ? { id: l.property_id, address: l.property_address || '' } : null,
    );
    openModal('modal-lead-a');
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

function _renderLeadComments(list) {
  const box = document.getElementById('lead-a-comments');
  if (!box) return;
  if (!list.length) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('lead_no_comments')}</div>`; return; }
  box.innerHTML = list.map(c => `
    <div style="background:var(--navy-pale);border-radius:8px;padding:8px 10px">
      <div style="font-size:11px;color:var(--muted);margin-bottom:2px">${esc(c.agent_name || '—')} · ${_leaseDate(c.created_at)}</div>
      <div style="font-size:13px;white-space:pre-wrap">${esc(c.text)}</div>
    </div>`).join('');
}

async function saveLeadCard() {
  const val = id => (document.getElementById(id).value || '').trim();
  const body = {
    name: val('lead-a-name') || null,
    phone: val('lead-a-phone') || null,
    email: val('lead-a-email') || null,
    source: document.getElementById('lead-a-source').value || null,
    deal_kind: document.getElementById('lead-a-kind').value || null,
    status: document.getElementById('lead-a-status').value,
    qualification: document.getElementById('lead-a-qual').value || null,
    outcome: document.getElementById('lead-a-outcome').value || null,
    ad_campaign: val('lead-a-campaign') || null,
    notes: val('lead-a-notes') || null,
    client_id: getComboValue('lead-client') || null,
    property_id: getComboValue('lead-prop') || null,
  };
  try {
    if (App._editingLeadId) await apiFetch('/leads/' + App._editingLeadId, { method:'PATCH', body: JSON.stringify(body) });
    else                    await apiFetch('/leads/', { method:'POST', body: JSON.stringify(body) });
    toast(t('lead_saved'));
    closeModal('modal-lead-a');
    loadLeadsAgent();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function deleteLead() {
  if (!App._editingLeadId || !confirm(t('lead_del_confirm'))) return;
  try {
    await apiFetch('/leads/' + App._editingLeadId, { method:'DELETE' });
    toast(t('lead_deleted'));
    closeModal('modal-lead-a');
    loadLeadsAgent();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function addLeadComment() {
  const input = document.getElementById('lead-a-comment-input');
  const text = (input.value || '').trim();
  if (!App._editingLeadId || !text) return;
  try {
    await apiFetch('/leads/' + App._editingLeadId + '/comments', { method:'POST', body: JSON.stringify({ text }) });
    input.value = '';
    const l = await apiFetch('/leads/' + App._editingLeadId);
    _renderLeadComments(l.comments || []);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── CALENDAR NAVIGATION ─────────────────────────────────────────────────── */

async function loadCalendar(date) {
  if (date) state.selectedDate = date;

  // Update week strip
  const strip = document.querySelectorAll('.week-day[data-offset]');
  strip.forEach(el => {
    const offset = parseInt(el.dataset.offset);
    const day = new Date(state.currentWeekStart);
    day.setDate(day.getDate() + offset);
    el.dataset.date = isoDate(day);
    el.querySelector('.wd-num').textContent = day.getDate();
    el.classList.toggle('today',        isoDate(day) === isoDate(new Date()));
    el.classList.toggle('selected-day', isoDate(day) === state.selectedDate);
  });

  // Month/year title
  const refDate   = new Date(state.selectedDate);
  const calTitle  = document.getElementById('cal-month-title');
  if (calTitle) calTitle.textContent = t('months')[refDate.getMonth()] + ' ' + refDate.getFullYear();

  // Selected day subtitle
  const selTitle = document.getElementById('cal-today-title');
  if (selTitle) {
    const d = new Date(state.selectedDate);
    selTitle.textContent = d.getDate() + ' ' + t('months')[d.getMonth()];
  }

  setLoading('showings-list', true);
  try {
    const weekStart = isoDate(state.currentWeekStart);
    const [showings, dots, dayTasks] = await Promise.all([
      apiFetch('/showings/?on_date=' + state.selectedDate),
      apiFetch('/showings/week-dots?week_start=' + weekStart),
      apiFetch('/tasks/?on_date=' + state.selectedDate).catch(() => []),
    ]);
    state.showings = showings;
    state.weekDots = dots;
    state.dayTasks = dayTasks || [];
    renderCalendar();
  } catch(e) { toast(e.message, true); }
}

function prevWeek() {
  const d = new Date(state.currentWeekStart);
  d.setDate(d.getDate() - 7);
  state.currentWeekStart = d;
  const sel = new Date(state.selectedDate);
  sel.setDate(sel.getDate() - 7);
  loadCalendar(isoDate(sel));
}

function nextWeek() {
  const d = new Date(state.currentWeekStart);
  d.setDate(d.getDate() + 7);
  state.currentWeekStart = d;
  const sel = new Date(state.selectedDate);
  sel.setDate(sel.getDate() + 7);
  loadCalendar(isoDate(sel));
}

function goToday() {
  state.currentWeekStart = getMondayOf(new Date());
  loadCalendar(isoDate(new Date()));
}

function selectDay(dateStr) {
  _calClearClientSearch();      // выбор дня выходит из режима поиска по клиенту
  loadCalendar(dateStr);
}

// ── Поиск/отбор событий по клиенту ───────────────────────────────────────────
let _calSearchTimer = null;
function _calClearClientSearch() {
  state.calClient = '';
  const inp = document.getElementById('cal-client-search');
  if (inp) inp.value = '';
  const clr = document.getElementById('cal-client-clear');
  if (clr) clr.style.display = 'none';
}
function calClientSearch(v) {
  state.calClient = (v || '').trim();
  const clr = document.getElementById('cal-client-clear');
  if (clr) clr.style.display = state.calClient ? '' : 'none';
  clearTimeout(_calSearchTimer);
  _calSearchTimer = setTimeout(() => {
    if (state.calClient) loadClientEvents();
    else loadCalendar(state.selectedDate);
  }, 300);
}
function calClientClear() {
  _calClearClientSearch();
  loadCalendar(state.selectedDate);
}

async function loadClientEvents() {
  const q = state.calClient.toLowerCase();
  setLoading('showings-list', true);
  try {
    const [shows, tasks] = await Promise.all([
      apiFetch('/showings/'),
      apiFetch('/tasks/').catch(() => []),
    ]);
    const ev = [];
    (shows || []).forEach(s => {
      if ((s.client_name || '').toLowerCase().includes(q))
        ev.push({ type: 'show', dt: s.scheduled_at, data: s });
    });
    (tasks || []).forEach(x => {
      if (x.due_date && (x.client_name || '').toLowerCase().includes(q))
        ev.push({ type: 'task', dt: x.due_date, data: x });
    });
    ev.sort((a, b) => (a.dt || '').localeCompare(b.dt || ''));
    renderClientEvents(ev);
  } catch (e) { toast(e.message, true); }
}

function _showRowHtml(s) {
  const statusMap = { confirmed: ['ss-confirmed', t('status_confirmed')], pending: ['ss-pending', t('status_pending')], done: ['ss-done', t('status_done')], cancelled: ['ss-cancelled', t('status_cancelled')] };
  const [cls, lbl] = statusMap[s.status] || ['ss-pending', '—'];
  const sub = [s.client_name,
    s.property_rooms ? s.property_rooms + ' ' + t('rooms') : null,
    s.property_price ? '₪' + fmtPrice(s.property_price) : null].filter(Boolean).join(' · ');
  return `<div class="show-row" onclick="App.openShowingDetail('${s.id}')" style="cursor:pointer">
    <div class="show-time">${fmtTime(s.scheduled_at)}</div>
    <div class="show-vline"></div>
    <div class="show-info">
      <div class="show-title">${esc(s['property_address_' + state.addrLang] || s.property_address || '—')}${s.property_city ? ', ' + esc(s['property_city_' + state.addrLang] || s.property_city) : ''}</div>
      <div class="show-sub">${esc(sub)}</div>
    </div>
    <span class="show-status ${cls}">${lbl}</span>
  </div>`;
}
function _taskRowHtml(x) {
  const tm = x.due_date ? fmtTime(x.due_date) : '';
  const icon = x.is_done ? 'ti-check' : 'ti-phone';
  const col = x.is_done ? 'var(--muted)' : 'var(--gold)';
  const sub = [x.client_name, x.notes].filter(Boolean).join(' · ');
  return `<div class="show-row" onclick="App.openTaskDetail('${x.id}')" style="cursor:pointer">
    <div class="show-time">${tm || '<i class="ti ti-flag"></i>'}</div>
    <div class="show-vline" style="background:${col}"></div>
    <div class="show-info">
      <div class="show-title"><i class="ti ${icon}" style="color:${col};font-size:13px"></i> ${esc(x.title)}</div>
      ${sub ? `<div class="show-sub">${esc(sub)}</div>` : ''}
    </div>
  </div>`;
}
function renderClientEvents(ev) {
  const list = document.getElementById('showings-list');
  if (!list) return;
  const title = document.getElementById('cal-today-title');
  if (title) title.textContent = t('cal_client_events');
  const cnt = document.getElementById('showings-count');
  if (cnt) cnt.textContent = ev.length + ' ' + t('showings_count_suffix', ev.length);
  if (!ev.length) {
    list.innerHTML = `<div class="empty-state">${t('no_showings')}</div>`;
    return;
  }
  let html = '', lastDate = '';
  ev.forEach(e => {
    const d = (e.dt || '').slice(0, 10);
    if (d !== lastDate) {
      lastDate = d;
      html += `<div class="cal-date-head" style="font-size:12px;font-weight:600;color:var(--gold);padding:10px 0 4px">${esc(fmtDate(e.dt))}</div>`;
    }
    html += e.type === 'show' ? _showRowHtml(e.data) : _taskRowHtml(e.data);
  });
  list.innerHTML = html;
}

async function loadProfile() {
  try {
    const [agent, stats] = await Promise.all([
      apiFetch('/auth/me'),
      apiFetch('/stats/agent'),
    ]);
    state.agent = agent;
    state.stats = stats;
    renderProfile();
  } catch(e) { toast(e.message, true); }
}

async function loadPropertyDetail(id) {
  App._openPropId = id;
  try {
    const prop = await apiFetch('/properties/' + id);
    renderDetailPanel(prop);
    openDetailPanel();
  } catch(e) { toast(e.message, true); }
}

/* ── RENDERERS ───────────────────────────────────────────────────────────── */
function renderHome() {
  const s = state.stats;
  const a = state.agent;

  // Greeting
  if (a) {
    const firstName = a.name.split(' ')[0];
    setHtml('hero-greeting', t('greeting', esc(firstName)));
    setHtml('topbar-av', initials(a.name));
  }
  const d = new Date();
  setHtml('hero-date', t('days')[d.getDay()] + ', ' + d.getDate() + ' ' + t('months')[d.getMonth()] + ' ' + d.getFullYear());

  // Stats pills
  if (s) {
    setHtml('pill-properties', s.total_properties);
    setHtml('pill-showings',   s.showings_this_month);
    setHtml('pill-deals',      s.deals_this_month);
    setHtml('pill-clients',    s.total_clients);
  }

  // Tasks
  const tb = document.getElementById('tasks-list');
  if (tb) {
    if (!state.tasks.length) {
      tb.innerHTML = `<div class="empty-state">${t('no_tasks')}</div>`;
    } else {
      const bdayLabel = t('task_birthday');
      const bdayPrepLabel = t('task_birthday_prep');
      tb.innerHTML = state.tasks.map(tk => {
        if (tk.is_birthday) {
          const isPrep = tk.birthday_kind === 'prep';
          const lbl  = isPrep ? bdayPrepLabel : bdayLabel;
          const icon = isPrep ? '🎁' : '🎂';
          return `<div class="task-item">
            <div class="tdot dot-gold"></div>
            <div class="task-text">${icon} ${esc(lbl)}${tk.client_name ? ` · <span style="color:var(--muted)">${esc(tk.client_name)}</span>` : ''}</div>
            <div class="task-time"></div>
          </div>`;
        }
        const dotClass  = tk.priority === 'high' ? 'dot-red' : tk.priority === 'low' ? 'dot-gold' : 'dot-navy';
        const timeStr   = tk.due_date ? fmtTime(tk.due_date) : '!';
        const timeClass = (tk.priority === 'high' && !tk.due_date) ? 'task-time urgent' : 'task-time';
        return `<div class="task-item" onclick="App.openTaskDetail('${tk.id}')" style="cursor:pointer">
          <div class="tdot ${dotClass}"></div>
          <div class="task-text">${esc(tk.title)}${tk.client_name ? ` · <span style="color:var(--muted)">${esc(tk.client_name)}</span>` : ''}</div>
          <div class="${timeClass}">${timeStr}</div>
        </div>`;
      }).join('');
    }
  }

  // Today showings (home widget)
  const sl = document.getElementById('home-shows-list');
  const sc = document.getElementById('home-shows-count');
  if (sl) {
    if (!state.showings.length) {
      sl.innerHTML = `<div class="empty-state">${t('no_showings')}</div>`;
      if (sc) sc.textContent = '';
    } else {
      if (sc) sc.textContent = state.showings.length + ' ' + t('showings_count_suffix', state.showings.length);
      sl.innerHTML = state.showings.slice(0, 4).map(show => {
        const [cls, lbl] = ({ confirmed: ['ss-confirmed', t('status_conf_short')], pending: ['ss-pending', t('status_pend_short')], done: ['ss-done', t('status_done')], cancelled: ['ss-cancelled', t('status_cancelled')] }[show.status] || ['ss-pending','—']);
        const sub = [show.client_name, show.property_rooms ? show.property_rooms + ' ' + t('rooms') : null, show.property_price ? '₪' + fmtPrice(show.property_price) : null].filter(Boolean).join(' · ');
        return `<div class="show-row" onclick="App.openShowingDetail('${show.id}')" style="cursor:pointer">
          <div class="show-time">${fmtTime(show.scheduled_at)}</div>
          <div class="show-vline"></div>
          <div class="show-info">
            <div class="show-title">${esc(show['property_address_' + state.addrLang] || show.property_address || '—')}</div>
            <div class="show-sub">${esc(sub)}</div>
          </div>
          <span class="show-status ${cls}">${lbl}</span>
        </div>`;
      }).join('');
    }
  }

  // Latest property
  const lp = document.getElementById('latest-prop');
  if (lp && state.properties.length) {
    lp.innerHTML = buildPropCard(state.properties[0]);
  } else if (lp) {
    lp.innerHTML = `<div class="empty-state">${t('no_props')}</div>`;
  }
}

function renderProperties() {
  const grid = document.getElementById('props-grid');
  if (!grid) return;
  grid.innerHTML = '';

  if (!state.properties.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1">${t('no_props')}</div>`;
    return;
  }

  state.properties.forEach(p => {
    const div = document.createElement('div');
    div.innerHTML = buildPropCard(p);
    grid.appendChild(div.firstElementChild);
  });
}

function _pubIcons(p) {
  // Статус публикации: серый — выкл., зелёный — опубликован/в выгрузке, красный — вкл., но не выгружен на сайт.
  const mk = p.marketing_active !== false;
  const grey = '#9aa5b1', green = '#25D366', red = '#d9534f';
  let siteColor = grey;
  if (mk && p.publish_site !== false) siteColor = p.site_external_id ? green : red;
  const waColor = (mk && p.publish_whatsapp !== false) ? green : grey;
  const dot = (icon, color) => `<span style="width:20px;height:20px;border-radius:50%;background:rgba(255,255,255,.9);display:inline-flex;align-items:center;justify-content:center;color:${color};font-size:12px"><i class="ti ${icon}"></i></span>`;
  return dot('ti-world', siteColor) + dot('ti-brand-whatsapp', waColor);
}

function buildPropCard(p) {
  const photos = p.photo_urls ? p.photo_urls.split(',').map(s => s.trim()).filter(Boolean) : [];
  const img = photos.length
    ? `<img src="${esc(photos[0])}" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'" alt="">
       <div class="prop-img-ph" style="display:none"><i class="ti ti-building"></i></div>`
    : `<div class="prop-img-ph"><i class="ti ti-building"></i></div>`;

  const badgeClass = p.deal_type === 'rent' ? 'prop-badge prop-badge-rent' : 'prop-badge';
  const dealLabel  = p.deal_type === 'rent' ? t('badge_rent') : t('badge_sale');
  const priceSuffix = p.deal_type === 'rent' ? ' ' + t('per_month') : '';

  return `<div class="prop-card" onclick="App.openProperty('${p.id}')" style="position:relative">
    <div class="prop-img">
      ${img}
      <span class="${badgeClass}">${dealLabel}</span>
      <span style="position:absolute;top:8px;right:8px;display:flex;gap:4px">${_pubIcons(p)}</span>
    </div>
    <div class="prop-body">
      <div class="prop-price">₪ ${fmtPrice(p.price)}${priceSuffix}</div>
      ${p.price && p.area_sqm ? `<div class="prop-price-sub">₪${fmtPrice(p.price_per_sqm)}/м²</div>` : ''}
      <div class="prop-addr"><i class="ti ti-map-pin" style="color:var(--gold);font-size:12px"></i>${esc(getAddr(p,'address'))}, ${esc(getAddr(p,'city'))}</div>
      <div class="prop-meta">
        ${p.rooms    ? `<span><i class="ti ti-bed"></i>${p.rooms} ${t('rooms')}</span>` : ''}
        ${p.area_sqm ? `<span><i class="ti ti-ruler-measure"></i>${p.area_sqm} ${t('dp_area')}</span>` : ''}
        ${p.floor    ? `<span><i class="ti ti-building"></i>${t('floor')} ${p.floor}${p.total_floors ? '/'+p.total_floors : ''}</span>` : ''}
        ${p.has_elevator ? `<span><i class="ti ti-elevator"></i>${t('elevator')}</span>` : ''}
      </div>
    </div>
  </div>`;
}

function renderDetailPanel(p) {
  const photos = p.photo_urls ? p.photo_urls.split(',').map(s => s.trim()).filter(Boolean) : [];

  // Gallery
  const mainImg = document.getElementById('dp-main-img');
  const dpImgPh = document.getElementById('dp-img-ph');
  const dpCtr   = document.getElementById('dp-ctr');
  const dpThumbs = document.getElementById('dp-thumbs');

  const dpPrev = document.getElementById('dp-prev');
  const dpNext = document.getElementById('dp-next');
  if (photos.length) {
    mainImg.src = photos[0];
    mainImg.style.display = 'block';
    dpImgPh.style.display = 'none';
    dpCtr.textContent = '1 / ' + photos.length;
    dpThumbs.innerHTML = photos.map((src, i) =>
      `<div class="dp-thumb ${i===0?'active':''}" onclick="App.switchPhoto(${i})">
         <img src="${esc(src)}" onerror="this.style.display='none'" alt="">
       </div>`
    ).join('');
  } else {
    mainImg.style.display = 'none';
    dpImgPh.style.display = 'flex';
    dpCtr.textContent = '';
    dpThumbs.innerHTML = '';
  }
  // store photos + reset index; show arrows only when there is more than one photo
  App._currentPhotos = photos;
  App._currentPhotoIdx = 0;
  App._currentPropId = p.id;
  const addBar = document.getElementById('dp-photo-add');
  if (addBar) addBar.style.display = 'flex';
  const navDisplay = photos.length > 1 ? 'flex' : 'none';
  if (dpPrev) dpPrev.style.display = navDisplay;
  if (dpNext) dpNext.style.display = navDisplay;

  // Price & header
  const dealLabel = p.deal_type === 'rent' ? t('badge_rent') : t('badge_sale');
  const priceSuf  = p.deal_type === 'rent' ? ' ' + t('per_month') : '';
  setHtml('dp-price',     `₪ ${fmtPrice(p.price)}${priceSuf}`);
  setHtml('dp-price-sub', p.price_per_sqm ? `₪${fmtPrice(p.price_per_sqm)}/м²` : '');
  setHtml('dp-deal-badge', dealLabel);
  const _houseApt = [p.house_number ? t('house_no_short') + ' ' + p.house_number : '', p.apt_number ? t('apt_no_short') + ' ' + p.apt_number : ''].filter(Boolean).join(', ');
  setHtml('dp-addr', `<i class="ti ti-map-pin" style="color:var(--gold);font-size:14px"></i>${esc(getAddr(p,'address'))}, ${esc(getAddr(p,'city'))}${p.neighborhood ? ', ' + esc(p.neighborhood) : ''}${_houseApt ? ', ' + esc(_houseApt) : ''}`);

  // Feats
  setHtml('dp-feat-rooms',    p.rooms ?? '—');
  setHtml('dp-feat-area',     p.area_sqm ?? '—');
  setHtml('dp-feat-baths',    p.bathrooms ?? '—');
  setHtml('dp-feat-floor',    p.floor ? `${p.floor}${p.total_floors?'/'+p.total_floors:''}` : '—');

  // Tags
  const tagsList = [];
  if (p.has_elevator) tagsList.push('🛗 ' + t('elevator'));
  if (p.has_parking)  tagsList.push('🚗 ' + t('tag_parking'));
  if (p.has_storage)  tagsList.push('📦 ' + t('tag_storage'));
  if (p.has_mamad)    tagsList.push('🛡️ ' + t('tag_mamad'));
  if (p.has_shelter_building) tagsList.push('🚪 ' + t('tag_shelter'));
  if (p.has_balcony)  tagsList.push('🌿 ' + t('tag_balcony'));
  if (p.has_garden)   tagsList.push('🌳 ' + t('tag_garden'));
  if (p.has_ac)       tagsList.push('❄️ ' + t('tag_ac'));
  if (p.has_solar_water) tagsList.push('☀️ ' + t('tag_solar'));
  if (p.has_pool)     tagsList.push('🏊 ' + t('tag_pool'));
  if (p.is_exclusive) tagsList.push('⭐ ' + t('tag_exclusive'));
  setHtml('dp-tags', tagsList.map(t => `<span class="dp-tag">${t}</span>`).join(''));

  // Статус публикации (сайт / WhatsApp)
  const mk = p.marketing_active !== false;
  const pubTag = (label, color, text) =>
    `<span class="dp-tag" style="border-color:${color};color:${color}">${label}: ${text}</span>`;
  const green='#25D366', red='#d9534f', grey='#9aa5b1';
  let siteTxt, siteCol;
  if (!mk || p.publish_site === false) { siteTxt = t('pub_off'); siteCol = grey; }
  else if (p.site_external_id)         { siteTxt = t('pub_published'); siteCol = green; }
  else                                 { siteTxt = t('pub_not_yet'); siteCol = red; }
  const waOn = mk && p.publish_whatsapp !== false;
  setHtml('dp-pub-status',
    pubTag(t('pub_site'), siteCol, siteTxt) +
    pubTag('WhatsApp', waOn ? green : grey, waOn ? t('pub_in_catalog') : t('pub_off')));

  setHtml('dp-desc', esc(p.description || t('no_description')));

  // Info grid
  setHtml('dp-info-arnona',    p.arnona    ? `₪${fmtPrice(p.arnona)}/2${t('per_month').replace('/','')}` : '—');
  setHtml('dp-info-vaad',      p.vaad_bayit ? `₪${fmtPrice(p.vaad_bayit)}/мес` : '—');
  setHtml('dp-info-year',      p.year_built ?? '—');
  setHtml('dp-info-condition', conditionLabel(p.condition));
  setHtml('dp-info-entry',     entryLabel(p.entry_date));
  setHtml('dp-info-furniture', furnitureLabel(p.furniture));

  // Store id for showing creation
  document.getElementById('dp-showing-btn').dataset.propertyId = p.id;

  // Заинтересованные (интересы по объекту)
  App._dpPropId = p.id;
  _setText('dp-int-title', t('prop_interested'));
  _initPintCombo();
  _loadPropInterests(p.id);
  // История объекта
  _setText('dp-history-title', t('prop_history'));
  _loadPropHistory(p.id);

  // Responsible agent (контакт по объекту)
  const agName    = p.agent_name || '—';
  const agPhone   = p.agent_phone || '';
  const agCompany = p.agent_company || 'Beit CRM';
  setHtml('dp-agent-name', esc(agName));
  setHtml('dp-agent-company', esc(agCompany));
  const agAv = document.getElementById('dp-agent-av');
  if (agAv) agAv.textContent = agName !== '—' ? initials(agName) : '—';

  const wirePhone = (id, mode) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (agPhone) {
      el.style.display = '';
      el.title = agPhone;
      el.onclick = () => {
        if (mode === 'wa') window.open('https://wa.me/' + agPhone.replace(/[^0-9]/g, ''), '_blank');
        else window.location = 'tel:' + agPhone;
      };
    } else {
      el.style.display = 'none';
      el.onclick = null;
    }
  };
  wirePhone('dp-agent-call', 'tel');
  wirePhone('dp-agent-wa', 'wa');
  wirePhone('dp-call-btn', 'tel');
}

function renderClients() {
  const list = document.getElementById('clients-list');
  if (!list) return;
  if (!state.clients.length) {
    list.innerHTML = `<div class="empty-state">${t('no_clients')}</div>`;
    return;
  }
  const typeColors = { buyer: '#EEF2F8', renter: '#FAF4E0', seller: '#EAF5EE', landlord: '#EEF2F8', realtor: '#F3EEF8' };
  const roleMeta = {
    buyer:    [t('type_buyer'),    'type-buyer'],
    renter:   [t('type_renter'),   'type-renter'],
    seller:   [t('type_seller'),   'type-seller'],
    landlord: [t('type_landlord'), 'type-buyer'],
    realtor:  [t('type_realtor'),  'type-renter'],
  };
  list.innerHTML = state.clients.map(c => {
    const roleList = (c.roles || c.client_type || '').split(',').map(s => s.trim()).filter(Boolean);
    const first = roleList[0] || 'buyer';
    const bg = typeColors[first] || '#EEF2F8';
    const badges = roleList.map(r => {
      const [lbl, cls] = roleMeta[r] || [r, 'type-buyer'];
      return `<span class="type-badge ${cls}">${esc(lbl)}</span>`;
    }).join('');
    const sub = [
      first === 'buyer' ? t('verb_buys') : first === 'renter' ? t('verb_rents') : first === 'seller' ? t('verb_sells') : (roleMeta[first] || [''])[0],
      c.rooms_needed ? c.rooms_needed + ' ' + t('rooms') : null,
      c.budget_max   ? 'до ₪' + fmtPrice(c.budget_max) : null,
      c.city_preference || null,
      c.birth_date ? '🎂 ' + _leaseDate(c.birth_date) : null,
    ].filter(Boolean).join(' · ');
    const avImg = c.avatar_url
      ? `<img src="${esc(API + c.avatar_url)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:50%" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'"><span style="display:none;width:100%;height:100%;align-items:center;justify-content:center">${initials(c.name)}</span>`
      : initials(c.name);
    return `<div class="client-row">
      <div class="client-av" style="background:${bg};overflow:hidden">${avImg}</div>
      <div>
        <div class="client-name">${esc(c.name)}</div>
        <div class="client-sub">${esc(sub)}</div>
        ${c.agent_name ? `<div class="client-sub" style="color:var(--navy);margin-top:2px"><i class="ti ti-user"></i> ${esc(c.agent_name)}</div>` : ''}
      </div>
      <div style="display:flex;flex-direction:column;gap:3px;align-items:flex-end">${badges}</div>
      <div class="client-acts">
        <button class="btn-icon" onclick="event.stopPropagation();App.openEventForClient('${c.id}')" title="${esc(t('event_new'))}"><i class="ti ti-calendar-plus"></i></button>
        <button class="btn-icon" onclick="App.openClientModal('${c.id}')" title="${esc(t('btn_edit'))}"><i class="ti ti-edit"></i></button>
        ${c.phone ? `<button class="btn-icon" id="wa-refresh-${c.id}" onclick="event.stopPropagation();App.refreshFromWhatsApp('${c.id}')" title="${esc(t('wa_refresh'))}"><i class="ti ti-refresh"></i></button>` : ''}
        ${c.phone ? `<button class="btn-icon" onclick="window.location='tel:${esc(c.phone)}'" title="${esc(c.phone)}"><i class="ti ti-phone"></i></button>` : ''}
        ${c.phone ? `<button class="btn-icon" onclick="window.open('https://wa.me/${c.phone.replace(/[^0-9]/g,'')}','_blank')" title="WhatsApp" style="color:#25D366"><i class="ti ti-brand-whatsapp"></i></button>` : ''}
      </div>
    </div>`;
  }).join('');
}

/* ── Обновление клиента из WhatsApp (Green API) ──────────────────────────── */
async function refreshFromWhatsApp(clientId) {
  const btn = document.getElementById('wa-refresh-' + clientId);
  if (btn) { btn.disabled = true; btn.classList.add('spinning'); }
  try {
    const r = await apiFetch('/clients/' + clientId + '/refresh-from-whatsapp?overwrite_name=true', { method: 'POST' });
    const i = state.clients.findIndex(c => c.id === clientId);
    if (i !== -1) state.clients[i] = r.client;
    renderClients();
    if (!r.exists) { toast(t('wa_not_found'), true); return; }
    const got = [];
    if (r.name_updated)   got.push(t('wa_got_name') + ': ' + r.client.name);
    if (r.avatar_updated) got.push(t('wa_got_photo'));
    if (got.length) { toast(t('wa_updated') + ' · ' + got.join(' · ')); return; }
    if (r.wa_name && r.wa_name !== r.client.name) { toast(t('wa_name_is') + ': ' + r.wa_name); return; }
    toast(r.avatar_hidden ? t('wa_hidden') : t('wa_nothing'));
  } catch (e) {
    toast(e.message, true);
    const b = document.getElementById('wa-refresh-' + clientId);
    if (b) { b.disabled = false; b.classList.remove('spinning'); }
  }
}

function renderCalendar() {
  // Week strip dots
  const days = document.querySelectorAll('.week-day[data-date]');
  days.forEach(d => {
    const existing = d.querySelector('.wd-dot');
    if (existing) existing.remove();
    const count = state.weekDots[d.dataset.date] || 0;
    if (count > 0) {
      const dot = document.createElement('div');
      dot.className = 'wd-dot';
      dot.title = count + ' показ' + (count > 1 ? 'а' : '');
      d.appendChild(dot);
    }
  });

  // Showings list
  const list = document.getElementById('showings-list');
  if (!list) return;
  const tasks = (state.dayTasks || []).filter(x => !x.is_birthday);
  if (!state.showings.length && !tasks.length) {
    list.innerHTML = `<div class="empty-state">${t('no_showings')}</div>`;
    document.getElementById('showings-count').textContent = '0 ' + t('showings_count_suffix', 0);
    return;
  }
  document.getElementById('showings-count').textContent = state.showings.length + ' ' + t('showings_count_suffix', state.showings.length);
  const showingsHtml = state.showings.map(s => {
    const statusMap = { confirmed: ['ss-confirmed', t('status_confirmed')], pending: ['ss-pending', t('status_pending')], done: ['ss-done', t('status_done')], cancelled: ['ss-cancelled', t('status_cancelled')] };
    const [cls, lbl] = statusMap[s.status] || ['ss-pending','—'];
    const sub = [
      s.client_name,
      s.property_rooms    ? s.property_rooms + ' ' + t('rooms') : null,
      s.property_area_sqm ? s.property_area_sqm + ' ' + t('dp_area') : null,
      s.property_price ? '₪' + fmtPrice(s.property_price) : null,
    ].filter(Boolean).join(' · ');
    return `<div class="show-row" onclick="App.openShowingDetail('${s.id}')" style="cursor:pointer">
      <div class="show-time">${fmtTime(s.scheduled_at)}</div>
      <div class="show-vline"></div>
      <div class="show-info">
        <div class="show-title">${esc(s['property_address_' + state.addrLang] || s.property_address || '—')}${s.property_city ? ', ' + esc(s['property_city_' + state.addrLang] || s.property_city) : ''}</div>
        <div class="show-sub">${esc(sub)}</div>
      </div>
      <span class="show-status ${cls}">${lbl}</span>
    </div>`;
  }).join('');

  // События/задачи этого дня (в т.ч. перенесённые из 1С)
  const tasksHtml = tasks.map(x => {
    const tm = x.due_date ? fmtTime(x.due_date) : '';
    const icon = x.is_done ? 'ti-check' : 'ti-phone';
    const col  = x.is_done ? 'var(--muted)' : 'var(--gold)';
    const sub  = [x.client_name, x.notes].filter(Boolean).join(' · ');
    return `<div class="show-row" onclick="App.openTaskDetail('${x.id}')" style="cursor:pointer">
      <div class="show-time">${tm || '<i class="ti ti-flag"></i>'}</div>
      <div class="show-vline" style="background:${col}"></div>
      <div class="show-info">
        <div class="show-title"><i class="ti ${icon}" style="color:${col};font-size:13px"></i> ${esc(x.title)}</div>
        ${sub ? `<div class="show-sub">${esc(sub)}</div>` : ''}
      </div>
    </div>`;
  }).join('');
  list.innerHTML = showingsHtml + tasksHtml;

  // Week summary
  const confirmed = state.showings.filter(s => s.status === 'confirmed').length;
  const pending   = state.showings.filter(s => s.status === 'pending').length;
  setHtml('week-total',     state.showings.length);
  setHtml('week-confirmed', confirmed);
  setHtml('week-pending',   pending);
}

function renderProfile() {
  const a = state.agent;
  const s = state.stats;
  if (!a) return;

  const av = initials(a.name);
  setHtml('profile-av',      av);
  setHtml('profile-name',    esc(a.name));
  setHtml('profile-role-t',  a.company ? `${roleLabel(a.role)} · ${esc(a.company)}` : roleLabel(a.role));
  setHtml('profile-deals',   s ? s.career_deals + t('deals_suffix') : '—');
  setHtml('profile-exp',     a.experience_years ? a.experience_years + t('exp_suffix') : '—');
  setHtml('profile-phone',   esc(a.phone || '—'));
  setHtml('profile-email',   esc(a.email));
  setHtml('stat-showings',   s ? s.showings_this_month : '—');
  setHtml('stat-deals',      s ? s.deals_this_month    : '—');

  // Sidebar avatar
  const sav = document.getElementById('s-agent-av');
  if (sav) sav.textContent = av;
  const sname = document.getElementById('s-agent-name');
  if (sname) sname.textContent = a.name;
  const srole = document.getElementById('s-agent-role');
  if (srole) srole.textContent = roleLabel(a.role);
  const tav = document.getElementById('topbar-av');
  if (tav) tav.textContent = av;
}

/* ── PROPERTY FILTERS ────────────────────────────────────────────────────── */
function setPropDealFilter(val, el) {
  state.propDealFilter = val;
  document.querySelectorAll('#prop-chips .chip').forEach(c => c.classList.remove('active'));
  el.classList.add('active');
  loadProperties();
}

function onPropSearch(val) {
  state.propSearchText = val;
  clearTimeout(App._propSearchTimer);
  App._propSearchTimer = setTimeout(loadProperties, 300);
}

function ptypeLabel(ty) {
  const k = 'ptype_' + ty;
  const v = t(k);
  return v === k ? ty : v;
}

// Показать / скрыть панель расширенных фильтров
function togglePropFilters() {
  const panel = document.getElementById('prop-filters-panel');
  const btn   = document.getElementById('prop-filters-toggle');
  if (!panel) return;
  const open = panel.style.display === 'none' || !panel.style.display;
  panel.style.display = open ? 'grid' : 'none';
  if (btn) btn.classList.toggle('active', open);
}

function onPropCity(val)  { state.propCity = val; loadProperties(); }
function onPropType(val)  { state.propType = val; loadProperties(); }
function onPropLeaseEnd(which, val) {
  if (which === 'from') state.propLeaseFrom = val || '';
  else state.propLeaseTo = val || '';
  loadProperties();
}

function onPropNum(field, val) {
  state[field] = (val || '').trim();
  clearTimeout(App._propNumTimer);
  App._propNumTimer = setTimeout(loadProperties, 400);
}

function togglePropFeature(key, el) {
  if (state.propFeatures[key]) delete state.propFeatures[key];
  else state.propFeatures[key] = true;
  if (el) el.classList.toggle('active', !!state.propFeatures[key]);
  loadProperties();
}

function resetPropFilters() {
  state.propCity = ''; state.propType = '';
  state.propRoomsMin = ''; state.propPriceMin = ''; state.propPriceMax = '';
  state.propLeaseFrom = ''; state.propLeaseTo = '';
  state.propFeatures = {};
  ['prop-f-city','prop-f-type'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  ['prop-f-rooms','prop-f-price-min','prop-f-price-max','prop-f-lease-from','prop-f-lease-to'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  document.querySelectorAll('#prop-feature-chips .chip').forEach(c => c.classList.remove('active'));
  loadProperties();
}

/* ── CLIENT FILTERS ──────────────────────────────────────────────────────── */
function setClientTypeFilter(val, el) {
  state.clientTypeFilter = val;
  document.querySelectorAll('#client-chips .chip').forEach(c => c.classList.remove('active'));
  el.classList.add('active');
  loadClients();
}

function onClientSearch(val) {
  state.clientSearchText = val;
  clearTimeout(App._clientSearchTimer);
  App._clientSearchTimer = setTimeout(loadClients, 300);
}

/* ── DETAIL PANEL ────────────────────────────────────────────────────────── */
function openDetailPanel() {
  document.getElementById('detail-overlay').classList.add('open');
  document.body.style.overflow = 'hidden';
}
function closeDetailPanel(e) {
  if (e && e.target !== document.getElementById('detail-overlay')) return;
  document.getElementById('detail-overlay').classList.remove('open');
  document.body.style.overflow = '';
}
function closeDetailPanelBtn() {
  document.getElementById('detail-overlay').classList.remove('open');
  document.body.style.overflow = '';
}

/* ── LABEL HELPERS ───────────────────────────────────────────────────────── */
function conditionLabel(v) {
  return { new: t('cond_new'), renovated: t('cond_renovated'), good: t('cond_good'), requires_renovation: t('cond_requires') }[v] || v || '—';
}
function entryLabel(v) {
  if (!v) return '—';
  if (v === 'flexible')  return t('entry_flexible');
  if (v === 'immediate') return t('entry_immediate');
  return v;
}
function furnitureLabel(v) {
  return { none: t('furn_none'), partial: t('furn_partial'), full: t('furn_full') }[v] || v || '—';
}
function roleLabel(v) {
  return { agent: t('role_agent'), manager: t('role_manager'), admin: t('role_admin') }[v] || v || '';
}

/* ── DOM HELPERS ─────────────────────────────────────────────────────────── */
function setHtml(id, html) {
  const el = document.getElementById(id);
  if (el) el.innerHTML = html;
}
function setLoading(id, on) {
  const el = document.getElementById(id);
  if (!el) return;
  if (on) el.innerHTML = `<div class="loading-row"><div class="spinner"></div> ${t('loading')}</div>`;
}

/* ── MODAL ───────────────────────────────────────────────────────────────── */
function openModal(id)  { document.getElementById(id)?.classList.add('open'); }
function closeModal(id) { document.getElementById(id)?.classList.remove('open'); }

/* ── TOAST ───────────────────────────────────────────────────────────────── */
let _toastTimer;
function toast(msg, isError = false) {
  const el = document.getElementById('toast');
  document.getElementById('toast-msg').textContent = msg;
  el.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => { el.className = 'toast'; }, 3500);
}

/* ── LOGIN SCREEN ────────────────────────────────────────────────────────── */
function showLogin() {
  document.getElementById('app-wrap').style.display   = 'none';
  document.getElementById('login-screen').style.display = 'flex';
}
function showApp() {
  document.getElementById('app-wrap').style.display    = 'flex';
  document.getElementById('login-screen').style.display = 'none';
}

async function handleLogin() {
  const email = document.getElementById('login-email').value.trim();
  const pass  = document.getElementById('login-pass').value;
  const btn   = document.getElementById('login-btn');
  if (!email || !pass) { toast(t('err_enter_credentials'), true); return; }
  btn.disabled = true;
  btn.textContent = t('login_loading');
  try {
    await login(email, pass);
    showApp();
    await bootstrapApp();
  } catch(e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = t('login_btn');
  }
}

/* ── FORGOT / RESET PASSWORD ─────────────────────────────────────────────── */
function openForgotModal() {
  const el = document.getElementById('forgot-email');
  if (el) el.value = document.getElementById('login-email')?.value.trim() || '';
  openModal('modal-forgot');
  _setText('forgot-modal-title', t('forgot_title'));
  _setText('forgot-hint',        t('forgot_hint'));
  _setText('lbl-forgot-email',   t('login_email'));
  _setText('forgot-btn-cancel',  t('btn_cancel'));
  _setText('forgot-btn-save',    t('forgot_send'));
  if (el) el.focus();
}

async function sendForgotPassword() {
  const email = document.getElementById('forgot-email').value.trim();
  const emailRe = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  if (!emailRe.test(email)) { toast(t('email_invalid'), true); return; }
  const btn = document.getElementById('forgot-btn-save');
  if (btn) btn.disabled = true;
  try {
    await apiFetch('/auth/forgot-password', {
      method: 'POST',
      body: JSON.stringify({ email }),
    });
    // Ответ всегда одинаковый — не раскрываем, существует ли аккаунт
    toast(t('forgot_sent'));
    closeModal('modal-forgot');
  } catch(e) {
    toast(t('err_prefix') + e.message, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function openResetModal(token) {
  App._resetToken = token;
  ['reset-new','reset-confirm'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  showLogin();  // фон — экран входа
  openModal('modal-reset');
  _setText('reset-modal-title',  t('reset_title'));
  _setText('lbl-reset-new',      t('sec_new_lbl'));
  _setText('lbl-reset-confirm',  t('sec_confirm_lbl'));
  _setText('reset-btn-cancel',   t('btn_cancel'));
  _setText('reset-btn-save',     t('sec_save'));
  _setAttr('reset-new', 'placeholder', t('sec_min_ph'));
  const el = document.getElementById('reset-new');
  if (el) el.focus();
}

async function saveResetPassword() {
  const nw = document.getElementById('reset-new').value;
  const cf = document.getElementById('reset-confirm').value;
  if (!nw)            { toast(t('sec_fill'), true); return; }
  if (nw.length < 8)  { toast(t('sec_min_ph'), true); return; }
  if (nw !== cf)      { toast(t('sec_mismatch'), true); return; }
  try {
    await apiFetch('/auth/reset-password', {
      method: 'POST',
      body: JSON.stringify({ token: App._resetToken, new_password: nw }),
    });
    toast(t('reset_ok'));
    closeModal('modal-reset');
    // Убираем токен из URL и показываем экран входа
    if (window.history && window.history.replaceState) {
      window.history.replaceState({}, document.title, window.location.pathname);
    }
    showLogin();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── BOOTSTRAP ───────────────────────────────────────────────────────────── */
async function bootstrapApp() {
  try {
    state.agent = await apiFetch('/auth/me');
    renderProfile(); // populates sidebar avatar
    navTo('home');
  } catch(e) {
    if (e.message !== 'Unauthorized') toast(e.message, true);
  }
}



/* ── TASK DETAIL ─────────────────────────────────────────────────────────── */

function _findTask(taskId) {
  return (state.tasks || []).find(x => x.id === taskId)
      || (state.dayTasks || []).find(x => x.id === taskId)
      || null;
}

function openTaskDetail(taskId) {
  const task = _findTask(taskId);
  if (!task) return;

  document.getElementById('td-task-id').value = taskId;
  setHtml('td-title', esc(task.title));
  setHtml('td-time',  task.due_date ? fmtTime(task.due_date) + ' · ' + fmtDate(task.due_date) : '—');

  // Priority badge
  const prioMap = {
    high:   { color: 'var(--red)',   bg: 'var(--red-bg)',    label: t('prio_high').replace('● ','') },
    low:    { color: '#7A5A10',      bg: 'var(--gold-pale)', label: t('prio_low').replace('● ','') },
    normal: { color: 'var(--navy)',  bg: 'var(--navy-pale)', label: t('prio_normal').replace('● ','') },
  };
  const p = prioMap[task.priority] || prioMap.normal;
  setHtml('td-priority', `<span style="background:${p.bg};color:${p.color};padding:3px 9px;border-radius:10px;font-size:11px;font-weight:600">${p.label}</span>`);

  // Client
  const clientRow = document.getElementById('td-client-row');
  if (task.client_name) {
    if (task.client_id) {
      setHtml('td-client', `<a href="#" onclick="App.closeModal('modal-task-detail');App.openClientModal('${task.client_id}');return false" style="color:var(--navy);font-weight:600;text-decoration:underline">${esc(task.client_name)}</a>`);
    } else {
      setHtml('td-client', esc(task.client_name));
    }
    clientRow.style.display = 'block';
  } else {
    clientRow.style.display = 'none';
  }

  // Notes
  const notesRow = document.getElementById('td-notes-row');
  if (task.notes) {
    setHtml('td-notes', esc(task.notes));
    notesRow.style.display = 'block';
  } else {
    notesRow.style.display = 'none';
  }

  // Done button state
  const doneBtn = document.getElementById('td-done-btn');
  if (doneBtn) {
    if (task.is_done) {
      doneBtn.textContent = '↩ Восстановить';
      doneBtn.style.background = '#F0F0F0';
      doneBtn.style.color = '#555';
    } else {
      doneBtn.textContent = '✓ Выполнено';
      doneBtn.style.background = 'var(--navy)';
      doneBtn.style.color = '#fff';
    }
  }

  openModal('modal-task-detail');
}

async function toggleTaskDone() {
  const id   = document.getElementById('td-task-id').value;
  const task = _findTask(id);
  if (!id || !task) return;
  try {
    await apiFetch('/tasks/' + id, {
      method: 'PATCH',
      body: JSON.stringify({ is_done: !task.is_done }),
    });
    toast(task.is_done ? t('toast_task_restored') : t('toast_task_done'));
    closeModal('modal-task-detail');
    if (document.getElementById('page-home').classList.contains('active')) loadHome();
    if (document.getElementById('page-calendar').classList.contains('active')) loadCalendar(state.selectedDate);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function deleteTask() {
  const id = document.getElementById('td-task-id').value;
  if (!id) return;
  if (!confirm(t('confirm_delete_task'))) return;
  try {
    await apiFetch('/tasks/' + id, { method: 'DELETE' });
    toast(t('toast_task_deleted'));
    closeModal('modal-task-detail');
    if (document.getElementById('page-home').classList.contains('active')) loadHome();
    if (document.getElementById('page-calendar').classList.contains('active')) loadCalendar(state.selectedDate);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── TASK MODAL ──────────────────────────────────────────────────────────── */

let _taskPriority = 'normal';

async function openTaskModal(preClient = null) {
  _taskPriority = 'normal';
  App._eventClientId = preClient && preClient.id ? preClient.id : null;

  // Reset form
  document.getElementById('task-title').value = '';
  document.getElementById('task-date').value  = isoDate(new Date());
  document.getElementById('task-time').value  = '10:00';
  document.getElementById('task-notes').value = '';

  // Reset priority buttons
  document.querySelectorAll('.task-prio-btn').forEach(btn => {
    const isNormal = btn.dataset.prio === 'normal';
    btn.style.background = isNormal ? 'var(--navy-pale)' : 'transparent';
    btn.style.color      = isNormal ? 'var(--navy)'      : 'var(--muted)';
    btn.style.borderColor= isNormal ? 'var(--navy)'      : 'var(--border)';
  });

  // Init client combobox
  if (!state.clients.length) {
    state.clients = await apiFetch('/clients/').catch(() => []);
  }
  const clientItems = state.clients.map(c => ({
    id: c.id, main: c.name, sub: c.phone || '',
  }));
  initCombo('task-client', clientItems);
  resetCombo('task-client');
  if (preClient && preClient.id) selectComboItem('task-client', preClient.id, preClient.name || '');

  // Если открыли поверх карточки клиента — поднимаем над ней
  const tOv = document.getElementById('modal-task');
  if (tOv) tOv.style.zIndex = preClient ? '700' : '';

  openModal('modal-task');
  // Translate all modal elements directly by id
  _setText('task-modal-title',  preClient ? t('event_new') : t('task_modal_title'));
  _setText('task-btn-cancel',   t('btn_cancel'));
  _setText('task-btn-create',   t('btn_create_task'));
  _setText('lbl-task-title',    t('task_title_lbl'));
  _setText('lbl-task-date',     t('task_date_lbl'));
  _setText('lbl-task-time',     t('task_time_lbl'));
  _setText('lbl-task-prio',     t('task_priority_lbl'));
  _setText('lbl-task-client',   t('task_client_lbl'));
  _setText('lbl-task-notes',    t('task_notes_lbl'));
  _setText('lbl-prio-normal',   t('prio_normal'));
  _setText('lbl-prio-high',     t('prio_high'));
  _setText('lbl-prio-low',      t('prio_low'));
  _setAttr('task-title',              'placeholder', t('task_title_ph'));
  _setAttr('task-notes',              'placeholder', t('task_notes_ph'));
  _setAttr('combo-task-client-input', 'placeholder', t('task_client_ph'));
  document.getElementById('task-title').focus();
}

function setTaskPrio(prio, el) {
  _taskPriority = prio;
  const colors = {
    normal: { bg: 'var(--navy-pale)', color: 'var(--navy)',  border: 'var(--navy)' },
    high:   { bg: 'var(--red-bg)',    color: 'var(--red)',   border: 'var(--red)' },
    low:    { bg: 'var(--gold-pale)', color: '#7A5A10',      border: 'var(--gold)' },
  };
  document.querySelectorAll('.task-prio-btn').forEach(btn => {
    const active = btn === el;
    const c = active ? colors[prio] : {};
    btn.style.background  = active ? c.bg     : 'transparent';
    btn.style.color       = active ? c.color  : 'var(--muted)';
    btn.style.borderColor = active ? c.border : 'var(--border)';
  });
}

async function saveTask() {
  const title = document.getElementById('task-title').value.trim();
  if (!title) { toast(t('task_title_lbl').replace(' *','') + ' — ' + t('err_no_property').split(' ')[0], true); return; }

  const date  = document.getElementById('task-date').value;
  const time  = document.getElementById('task-time').value;
  const notes = document.getElementById('task-notes').value.trim();
  const clientId = getComboValue('task-client');

  const dueDate = date
    ? date + 'T' + (time || '00:00') + ':00'
    : null;

  try {
    await apiFetch('/tasks/', {
      method: 'POST',
      body: JSON.stringify({
        title,
        priority:  _taskPriority,
        due_date:  dueDate,
        notes:     notes || null,
        client_id: clientId || null,
      }),
    });
    toast(t('toast_task_ok'));
    closeModal('modal-task');
    // Reload home tasks if visible
    if (document.getElementById('page-home').classList.contains('active')) {
      loadHome();
    }
    // Обновить историю в открытой карточке клиента + календарь
    if (clientId && document.getElementById('modal-client')?.classList.contains('open')) {
      _loadClientHistory(clientId);
    }
    if (document.getElementById('page-calendar')?.classList.contains('active')) {
      loadCalendar(state.selectedDate);
    }
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

// Создать событие (задачу) по конкретному клиенту — из списка или карточки
function openEventForClient(id) {
  if (!id) return;
  const c = (state.clients || []).find(x => x.id === id);
  openTaskModal({ id, name: c ? c.name : '' });
}

/* ── CLIENT MODAL ─────────────────────────────────────────────────────────── */
let _clientRoles = new Set(['buyer']);   // роли клиента (можно несколько)
let _editingClientId = null;

const _CT_COLORS = {
  buyer:    { bg: 'var(--navy-pale)', color: 'var(--navy)',      border: 'var(--navy)' },
  renter:   { bg: 'var(--gold-pale)', color: 'var(--navy-dark)', border: 'var(--gold)' },
  seller:   { bg: 'var(--green-bg)',  color: 'var(--green)',     border: 'var(--green)' },
  landlord: { bg: 'var(--navy-pale)', color: 'var(--navy)',      border: 'var(--navy)' },
};
function _applyClientTypeButtons() {
  document.querySelectorAll('.client-type-btn').forEach(btn => {
    const active = _clientRoles.has(btn.dataset.ctype);
    const c = active ? (_CT_COLORS[btn.dataset.ctype] || _CT_COLORS.buyer) : {};
    btn.classList.toggle('active', active);
    btn.style.background  = active ? c.bg     : 'transparent';
    btn.style.color       = active ? c.color  : 'var(--muted)';
    btn.style.borderColor = active ? c.border : 'var(--border)';
  });
}

// ── Импорт клиентов из контактов телефона (Contact Picker API) ────────────────
function _contactsSupported() {
  return 'contacts' in navigator && 'ContactsManager' in window;
}
function _normPhone(v) {
  if (!v) return '';
  const s = String(v).trim();
  const digits = s.replace(/\D/g, '');
  return digits ? ((s.startsWith('+') ? '+' : '') + digits) : '';
}
async function pickContactForLead() {
  if (!_contactsSupported()) { toast(t('contacts_unsupported'), true); return; }
  let picked;
  try { picked = await navigator.contacts.select(['name','tel'], { multiple: false }); }
  catch (e) { return; }
  if (!picked || !picked.length) return;
  const c = picked[0];
  const name = (c.name && c.name[0] || '').trim();
  const phone = _normPhone(c.tel && c.tel[0]);
  if (name) document.getElementById('lead-a-name').value = name;
  if (phone) document.getElementById('lead-a-phone').value = phone;
  if (phone) await _linkLeadClientByPhone(phone);
}

// Ищем клиента по номеру телефона и, если нашли, подставляем его в заявку
async function _linkLeadClientByPhone(phone) {
  const digits = (phone || '').replace(/\D/g, '');
  if (!digits) return;
  try {
    const list = await apiFetch('/clients/?q=' + encodeURIComponent(digits));
    const match = (list || []).find(c => {
      const nums = [c.phone, ...String(c.phones_extra || '').split(',')]
        .map(p => (p || '').replace(/\D/g, ''));
      return nums.some(n => n && (n === digits || n.endsWith(digits) || digits.endsWith(n)));
    });
    if (match) {
      selectComboItem('lead-client', match.id, match.name || '');
      // имя заявки оставляем из контакта; клиент привязан
      toast(t('lead_client_found') + ': ' + (match.name || match.phone || ''));
    }
  } catch(e) { /* тихо */ }
}

async function importFromContacts() {
  if (!_contactsSupported()) { toast(t('contacts_unsupported'), true); return; }
  let picked;
  try {
    picked = await navigator.contacts.select(['name', 'tel'], { multiple: true });
  } catch (e) {
    toast(t('contacts_cancelled'), true);
    return;
  }
  if (!picked || !picked.length) return;

  // текущие телефоны для дедупа
  let existingPhones = new Set();
  try {
    const cur = await apiFetch('/clients/');
    (cur || []).forEach(c => {
      [c.phone, ...(String(c.phones_extra || '').split(','))].forEach(p => {
        const n = _normPhone(p); if (n) existingPhones.add(n);
      });
    });
  } catch (e) { /* не критично */ }

  let added = 0, skipped = 0, failed = 0;
  for (const c of picked) {
    const name = (c.name && c.name[0] || '').trim();
    const phone = _normPhone(c.tel && c.tel[0]);
    if (!name) { skipped++; continue; }
    if (phone && existingPhones.has(phone)) { skipped++; continue; }
    try {
      await apiFetch('/clients/', { method: 'POST', body: JSON.stringify({
        name, phone: phone || null,
        client_type: 'buyer', roles: 'buyer',
        notes: t('contacts_import_note'),
      }) });
      if (phone) existingPhones.add(phone);
      added++;
    } catch (e) { failed++; }
  }
  toast(t('contacts_done', added, skipped, failed));
  loadClients();
}

function openClientModal(id = null) {
  _editingClientId = id || null;
  const editing = !!_editingClientId;
  const c = editing ? (state.clients.find(x => x.id === _editingClientId) || null) : null;

  const rolesCsv = c ? (c.roles || c.client_type || 'buyer') : 'buyer';
  _clientRoles = new Set(rolesCsv.split(',').map(s => s.trim()).filter(Boolean));
  if (!_clientRoles.size) _clientRoles.add('buyer');
  const setV = (elId, v) => { const el = document.getElementById(elId); if (el) el.value = v ?? ''; };
  setV('client-name',   c ? c.name : '');
  setV('client-phone',  c ? c.phone : '');
  setV('client-phones', c ? c.phones_extra : '');
  setV('client-email',  c ? c.email : '');
  setV('client-budget', c && c.budget_max ? c.budget_max : '');
  setV('client-rooms',  c && c.rooms_needed ? c.rooms_needed : '');
  setV('client-city',   c ? c.city_preference : '');
  setV('client-birth',  c ? c.birth_date : '');
  setV('client-notes',  c ? c.notes : '');
  _applyClientTypeButtons();

  openModal('modal-client');
  // Translate labels directly by id
  _setText('client-modal-title', editing ? t('client_edit_title') : t('client_modal_title'));
  _setText('client-btn-cancel',  t('btn_cancel'));
  _setText('client-btn-create',  editing ? t('sec_save') : t('btn_create_client'));
  const delBtn = document.getElementById('client-btn-delete');
  if (delBtn) delBtn.style.display = editing ? '' : 'none';
  _setText('lbl-client-agent', t('client_agent_lbl'));
  const agGroup = document.getElementById('client-agent-group');
  const agVal   = document.getElementById('client-agent-val');
  if (agGroup) agGroup.style.display = (editing && c && c.agent_name) ? 'flex' : 'none';
  if (agVal && c && c.agent_name) agVal.innerHTML = `<i class="ti ti-user"></i> ${esc(c.agent_name)}`;
  _setText('lbl-client-name',    t('client_name_lbl'));
  _setText('lbl-client-type',    t('client_type_lbl'));
  _setText('lbl-ctype-buyer',    t('type_buyer'));
  _setText('lbl-ctype-renter',   t('type_renter'));
  _setText('lbl-ctype-seller',   t('type_seller'));
  _setText('lbl-ctype-landlord', t('type_landlord'));
  _setText('lbl-ctype-realtor',  t('type_realtor'));
  _setText('lbl-client-phone',   t('client_phone_lbl'));
  _setText('lbl-client-email',   t('client_email_lbl'));
  _setText('lbl-client-budget',  t('client_budget_lbl'));
  _setText('lbl-client-rooms',   t('client_rooms_lbl'));
  _setText('lbl-client-city',    t('client_city_lbl'));
  _setText('lbl-client-birth',   t('client_birth_lbl'));
  _setText('lbl-client-notes',   t('client_notes_lbl'));
  _setAttr('client-name',  'placeholder', t('client_name_ph'));
  _setAttr('client-notes', 'placeholder', t('client_notes_ph'));
  const nameEl = document.getElementById('client-name');
  if (nameEl) nameEl.focus();

  // История/события и интересы по клиенту
  App._editingClientId = _editingClientId;
  _setText('lbl-client-history', t('client_history'));
  _setText('lbl-client-interests', t('client_interests'));
  _setText('lbl-client-objects', t('client_objects'));
  const histGroup = document.getElementById('client-history-group');
  if (editing && _editingClientId) {
    if (histGroup) { histGroup.style.display = ''; _loadClientHistory(_editingClientId); }
  } else if (histGroup) {
    histGroup.style.display = 'none';
  }
  _clientObjLoaded = false; _clientIntLoaded = false;
  updateClientRoleBlocks();
}

// Блоки «Объекты клиента» / «Интересы» зависят от ролей и обновляются сразу
// при переключении ролей, без сохранения. Данные грузим только при первом показе.
let _clientObjLoaded = false, _clientIntLoaded = false;
function updateClientRoleBlocks() {
  const intGroup = document.getElementById('client-interests-group');
  const objGroup = document.getElementById('client-objects-group');
  const editing = !!_editingClientId;
  if (!editing) {
    if (intGroup) intGroup.style.display = 'none';
    if (objGroup) objGroup.style.display = 'none';
    return;
  }
  const showObjects   = _clientRoles.has('seller') || _clientRoles.has('landlord');
  const showInterests = _clientRoles.has('buyer')  || _clientRoles.has('renter') || !showObjects;
  if (objGroup) {
    objGroup.style.display = showObjects ? '' : 'none';
    if (showObjects && !_clientObjLoaded) { _clientObjLoaded = true; _loadClientObjects(_editingClientId); }
  }
  if (intGroup) {
    intGroup.style.display = showInterests ? '' : 'none';
    if (showInterests && !_clientIntLoaded) { _clientIntLoaded = true; _initCintCombo(); _loadClientInterests(_editingClientId); }
  }
}

async function _loadClientObjects(clientId) {
  const box = document.getElementById('client-objects-list');
  if (!box) return;
  box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('loading') || '…'}</div>`;
  try {
    const list = await apiFetch('/properties/?owner_id=' + clientId);
    if (!list.length) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('client_objects_empty')}</div>`; return; }
    box.innerHTML = list.map(p => {
      const addr = (p['address_' + state.addrLang] || p.address || '—')
        + (p.city ? ', ' + (p['city_' + state.addrLang] || p.city) : '');
      const sub = [p.rooms ? p.rooms + ' ' + t('rooms') : null, p.price ? '₪' + fmtPrice(p.price) : null,
        p.deal_type === 'rent' ? t('badge_rent') : t('badge_sale')].filter(Boolean).join(' · ');
      return `<div style="display:flex;gap:8px;align-items:center;background:var(--gray-bg);border-radius:8px;padding:7px 9px;cursor:pointer"
                   onclick="App.openProperty('${p.id}')">
        <i class="ti ti-building" style="color:var(--navy)"></i>
        <div style="flex:1;min-width:0">
          <div style="font-size:13px;color:var(--navy);font-weight:500">${esc(addr)}</div>
          <div style="font-size:12px;color:var(--muted)">${esc(sub)}</div>
        </div>
      </div>`;
    }).join('');
  } catch(e) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${esc(e.message)}</div>`; }
}

async function _loadClientHistory(clientId) {
  const box = document.getElementById('client-history-list');
  if (!box) return;
  box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('loading') || '…'}</div>`;
  try {
    const tasks = await apiFetch('/tasks/?client_id=' + clientId);
    const real = (tasks || []).filter(x => !x.is_birthday);
    if (!real.length) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('client_history_empty')}</div>`; return; }
    box.innerHTML = real.map(x => {
      const when = x.due_date ? _leaseDate(x.due_date) : '';
      const icon = x.is_done ? 'ti-check' : 'ti-clock';
      const col  = x.is_done ? 'var(--muted)' : 'var(--navy)';
      return `<div style="display:flex;gap:8px;align-items:flex-start;background:var(--gray-bg);border-radius:8px;padding:7px 9px">
        <i class="ti ${icon}" style="color:${col};margin-top:2px"></i>
        <div style="flex:1;min-width:0">
          <div style="font-size:13px;color:var(--navy);font-weight:500">${esc(x.title)}</div>
          ${x.notes ? `<div style="font-size:12px;color:var(--muted);white-space:pre-wrap">${esc(x.notes)}</div>` : ''}
          ${when ? `<div style="font-size:11px;color:var(--hint)">${when}</div>` : ''}
        </div>
      </div>`;
    }).join('');
  } catch(e) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${esc(e.message)}</div>`; }
}

/* ── Интересы (человек ↔ объект) ─────────────────────────────────────────── */
const INT_STATUSES = ['interested','shown','refused','deal'];
function intStLbl(s){ return s ? t('int_st_'+s) : ''; }
function intStCls(s){ return { interested:'ss-pending', shown:'ss-confirmed', refused:'ss-cancelled', deal:'ss-done' }[s] || 'ss-pending'; }

function _initCintCombo() {
  const propToItem = p => ({
    id: p.id,
    main: getAddr(p, 'address') + ', ' + getAddr(p, 'city'),
    sub: [p.rooms ? p.rooms + ' ' + t('rooms') : null, p.price ? '₪' + fmtPrice(p.price) : null].filter(Boolean).join(' · '),
    tags: [p.city || '', p.address_he || '', p.address_ru || ''],
  });
  const remote = async (q) => {
    const list = await apiFetch('/properties/?limit=40&q=' + encodeURIComponent(q)).catch(() => []);
    return list.map(propToItem);
  };
  initCombo('cint-prop', [], { remoteSearch: remote });
  resetCombo('cint-prop');
  _setAttr('combo-cint-prop-input', 'placeholder', t('int_find_prop'));
}

async function _loadClientInterests(clientId) {
  const box = document.getElementById('client-interests-list');
  if (!box) return;
  box.innerHTML = `<div style="color:var(--muted);font-size:12px">…</div>`;
  try {
    const items = await apiFetch('/interests/?client_id=' + clientId);
    if (!items.length) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('int_empty_client')}</div>`; return; }
    box.innerHTML = items.map(it => `
      <div style="display:flex;gap:8px;align-items:center;background:var(--gray-bg);border-radius:8px;padding:6px 9px">
        <i class="ti ti-building" style="color:var(--navy)"></i>
        <div style="flex:1;min-width:0;font-size:13px">${esc(it.property_address || '—')}</div>
        <select class="form-control" style="width:auto;font-size:12px;padding:3px 6px" onchange="App.changeInterestStatus('${it.id}',this.value)">
          ${INT_STATUSES.map(s => `<option value="${s}" ${s===it.status?'selected':''}>${esc(intStLbl(s))}</option>`).join('')}
        </select>
        <button class="btn-icon" title="${esc(t('btn_delete'))}" onclick="App.removeInterest('${it.id}')"><i class="ti ti-trash"></i></button>
      </div>`).join('');
  } catch(e) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${esc(e.message)}</div>`; }
}

async function addClientInterest() {
  const propId = getComboValue('cint-prop');
  if (!App._editingClientId) return;
  if (!propId) { toast(t('int_pick_prop'), true); return; }
  const status = document.getElementById('cint-status').value;
  try {
    await apiFetch('/interests/', { method:'POST', body: JSON.stringify({
      client_id: App._editingClientId, property_id: propId, status }) });
    clearCombo('cint-prop');
    _loadClientInterests(App._editingClientId);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function changeInterestStatus(id, status) {
  try { await apiFetch('/interests/' + id, { method:'PATCH', body: JSON.stringify({ status }) }); }
  catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function removeInterest(id) {
  try {
    await apiFetch('/interests/' + id, { method:'DELETE' });
    if (App._editingClientId) _loadClientInterests(App._editingClientId);
    if (App._dpPropId) _loadPropInterests(App._dpPropId);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

function _initPintCombo() {
  const toItem = c => ({ id: c.id, main: c.name,
    sub: [c.phone || '', ({buyer:t('type_buyer'),renter:t('type_renter'),seller:t('type_seller')}[c.client_type]||'')].filter(Boolean).join(' · '),
    tags: [c.phone || ''] });
  const remote = async (q) => {
    const list = await apiFetch('/clients/?q=' + encodeURIComponent(q)).catch(() => []);
    return list.map(toItem);
  };
  initCombo('pint-cli', [], { remoteSearch: remote });
  resetCombo('pint-cli');
  _setAttr('combo-pint-cli-input', 'placeholder', t('int_find_client'));
}

async function _loadPropInterests(propId) {
  const box = document.getElementById('dp-int-list');
  if (!box) return;
  box.innerHTML = `<div style="color:var(--muted);font-size:12px">…</div>`;
  try {
    const items = await apiFetch('/interests/?property_id=' + propId);
    if (!items.length) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${t('int_empty_prop')}</div>`; return; }
    box.innerHTML = items.map(it => `
      <div style="display:flex;gap:8px;align-items:center;background:var(--gray-bg);border-radius:8px;padding:6px 9px">
        <i class="ti ti-user" style="color:var(--navy)"></i>
        <div style="flex:1;min-width:0;font-size:13px">${esc(it.client_name || '—')}${it.client_phone ? ' · ' + esc(it.client_phone) : ''}</div>
        <select class="form-control" style="width:auto;font-size:12px;padding:3px 6px" onchange="App.changeInterestStatus('${it.id}',this.value)">
          ${INT_STATUSES.map(s => `<option value="${s}" ${s===it.status?'selected':''}>${esc(intStLbl(s))}</option>`).join('')}
        </select>
        <button class="btn-icon" title="${esc(t('btn_delete'))}" onclick="App.removeInterest('${it.id}')"><i class="ti ti-trash"></i></button>
      </div>`).join('');
  } catch(e) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${esc(e.message)}</div>`; }
}

const HIST_KIND = { lease: ['ti-key', 'var(--navy)'], showing: ['ti-eye', 'var(--gold)'], interest: ['ti-heart', '#2E7D5B'] };
function _histLabel(e) {
  if (e.kind === 'lease')    return t('hist_lease') + (e.status === 'active' ? ' · ' + t('lease_status_active') : '');
  if (e.kind === 'showing')  return t('hist_showing') + (e.status ? ' · ' + (t('status_' + e.status) || e.status) : '');
  if (e.kind === 'interest') return t('hist_interest') + (e.status ? ' · ' + (t('int_st_' + e.status) || e.status) : '');
  return e.kind;
}
async function _loadPropHistory(propId) {
  const box = document.getElementById('dp-history-list');
  if (!box) return;
  box.innerHTML = `<div style="color:var(--muted);font-size:12px">…</div>`;
  try {
    const data = await apiFetch('/properties/' + propId + '/history');
    const events = data.events || [];
    const ownerLine = data.owner_name
      ? `<div style="display:flex;gap:8px;align-items:center;background:var(--navy-pale);border-radius:8px;padding:7px 9px">
           <i class="ti ti-user-star" style="color:var(--navy)"></i>
           <div style="font-size:13px"><b>${t('prop_owner_now')}:</b> ${esc(data.owner_name)}${data.owner_phone ? ' · ' + esc(data.owner_phone) : ''}</div>
         </div>` : '';
    if (!events.length) {
      box.innerHTML = ownerLine + `<div style="color:var(--muted);font-size:12px">${t('prop_history_empty')}</div>`;
      return;
    }
    box.innerHTML = ownerLine + events.map(e => {
      const [icon, col] = HIST_KIND[e.kind] || ['ti-point', 'var(--muted)'];
      const sub = [e.person, e.counterparty ? '↔ ' + e.counterparty : null, e.detail,
        e.rent_price ? '₪' + fmtPrice(e.rent_price) : null].filter(Boolean).map(esc).join(' · ');
      return `<div style="display:flex;gap:8px;align-items:flex-start;background:var(--gray-bg);border-radius:8px;padding:7px 9px">
        <i class="ti ${icon}" style="color:${col};margin-top:2px"></i>
        <div style="flex:1;min-width:0">
          <div style="font-size:13px;color:var(--navy);font-weight:500">${esc(_histLabel(e))}</div>
          ${sub ? `<div style="font-size:12px;color:var(--muted)">${sub}</div>` : ''}
          ${e.date ? `<div style="font-size:11px;color:var(--hint)">${_leaseDate(e.date)}</div>` : ''}
        </div>
      </div>`;
    }).join('');
  } catch(e) { box.innerHTML = `<div style="color:var(--muted);font-size:12px">${esc(e.message)}</div>`; }
}

async function addPropInterest() {
  const cliId = getComboValue('pint-cli');
  if (!App._dpPropId) return;
  if (!cliId) { toast(t('int_pick_client'), true); return; }
  const status = document.getElementById('pint-status').value;
  try {
    await apiFetch('/interests/', { method:'POST', body: JSON.stringify({
      client_id: cliId, property_id: App._dpPropId, status }) });
    clearCombo('pint-cli');
    _loadPropInterests(App._dpPropId);
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

function setClientType(type, el) {
  if (_clientRoles.has(type)) _clientRoles.delete(type);   // переключатель: вкл/выкл
  else _clientRoles.add(type);
  _applyClientTypeButtons();
  updateClientRoleBlocks();   // блоки объектов/интересов меняются сразу
}

function _clientBody() {
  const val = id => (document.getElementById(id).value || '').trim();
  const roles = [..._clientRoles];
  return {
    name:            val('client-name'),
    roles:           roles.join(','),
    client_type:     roles[0] || 'buyer',
    phone:           val('client-phone') || null,
    phones_extra:    val('client-phones') || null,
    email:           val('client-email') || null,
    budget_max:      val('client-budget') ? +val('client-budget') : null,
    rooms_needed:    val('client-rooms') ? +val('client-rooms') : null,
    city_preference: val('client-city') || null,
    birth_date:      document.getElementById('client-birth').value || null,
    notes:           val('client-notes') || null,
  };
}

function _refreshClientsAfterSave() {
  closeModal('modal-client');
  state.clients = [];   // invalidate cache so comboboxes refresh too
  if (document.getElementById('page-crm').classList.contains('active')) loadClients();
}

async function saveClient() {
  const body = _clientBody();
  if (!body.name) { toast(t('err_client_name'), true); document.getElementById('client-name').focus(); return; }
  if (!_clientRoles.size) { toast(t('err_client_role') || 'Выберите хотя бы одну роль', true); return; }
  try {
    if (_editingClientId) {
      await apiFetch('/clients/' + _editingClientId, { method: 'PATCH', body: JSON.stringify(body) });
      toast(t('toast_client_saved'));
    } else {
      await apiFetch('/clients/', { method: 'POST', body: JSON.stringify(body) });
      toast(t('toast_client_ok'));
      // сбрасываем фильтр/поиск, чтобы новый клиент точно был виден в списке
      state.clientTypeFilter = '';
      state.clientSearchText = '';
      const si = document.getElementById('client-search-input') || document.querySelector('#page-crm .search-wrap input');
      if (si) si.value = '';
      document.querySelectorAll('#client-chips .chip').forEach(ch => ch.classList.remove('active'));
      const allChip = document.querySelector('#client-chips .chip');
      if (allChip) allChip.classList.add('active');
    }
    _refreshClientsAfterSave();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function deleteClientFromModal() {
  if (!_editingClientId) return;
  if (!confirm(t('confirm_delete_client'))) return;
  try {
    await apiFetch('/clients/' + _editingClientId, { method: 'DELETE' });
    toast(t('toast_client_deleted'));
    _refreshClientsAfterSave();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── LEASE MODAL ──────────────────────────────────────────────────────────── */
async function openLeaseModal(leaseId = null) {
  App._editingLeaseId = leaseId || null;
  const editing = !!App._editingLeaseId;
  // Для подбора объекта используется серверный поиск по всей базе (ниже, remoteSearch).
  // Начальный список — небольшой, только для показа до ввода запроса.
  const [properties, clients] = await Promise.all([
    apiFetch('/properties/?limit=50').catch(() => []),
    apiFetch('/clients/?limit=1000').catch(() => apiFetch('/clients/').catch(() => [])),
  ]);

  ['lease-rent','lease-contract-date','lease-movein','lease-end','lease-reminder','lease-contract-url','lease-notes']
    .forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  document.getElementById('lease-status').value = 'active';

  const typeLabel = c => ({ buyer: t('type_buyer'), renter: t('type_renter'), seller: t('type_seller') }[c.client_type] || '');
  const propToItem = p => ({
    id: p.id,
    main: getAddr(p, 'address') + ', ' + getAddr(p, 'city'),
    sub: [p.rooms ? p.rooms + ' ' + t('rooms') : null, p.price ? '₪' + fmtPrice(p.price) : null].filter(Boolean).join(' · '),
    tags: [p.city || '', p.address_he || '', p.address_ru || ''],
  });
  const propItems = properties.map(propToItem);
  const clientItems = clients.map(c => ({
    id: c.id,
    main: c.name,
    sub: [c.phone || '', typeLabel(c)].filter(Boolean).join(' · '),
    tags: [c.phone || ''],
  }));

  // Поиск объекта — на сервере, по всей базе (адрес/город/район), не только по загруженным
  const propRemoteSearch = async (q) => {
    const list = await apiFetch('/properties/?limit=50&q=' + encodeURIComponent(q)).catch(() => []);
    return list.map(propToItem);
  };

  initCombo('lease-prop', propItems, { remoteSearch: propRemoteSearch }); resetCombo('lease-prop');
  initCombo('lease-tenant', clientItems);  resetCombo('lease-tenant');
  initCombo('lease-landlord', clientItems); resetCombo('lease-landlord');

  openModal('modal-lease');
  // Translate
  _setText('lease-modal-title',        t('lease_modal_title'));
  _setText('lbl-lease-prop',           t('lease_prop_lbl'));
  _setText('lbl-lease-tenant',         t('lease_tenant_lbl'));
  _setText('lbl-lease-landlord',       t('lease_landlord'));
  _setText('lbl-lease-rent',           t('lease_rent_lbl'));
  _setText('lbl-lease-status',         t('lease_status_lbl'));
  _setText('lbl-lease-contract-date',  t('lease_contract_date_lbl'));
  _setText('lbl-lease-movein',         t('lease_movein_lbl'));
  _setText('lbl-lease-end',            t('lease_end_lbl'));
  _setText('lbl-lease-reminder',       t('lease_reminder_lbl'));
  _setText('lbl-lease-url',            t('lease_url_lbl'));
  _setText('lbl-lease-notes',          t('lease_notes_lbl'));
  _setText('opt-lease-active',         t('lease_status_active'));
  _setText('opt-lease-expired',        t('lease_status_expired'));
  _setText('opt-lease-archived',       t('lease_status_archived'));
  _setText('lease-btn-cancel',         t('btn_cancel'));
  _setText('lease-modal-title',        editing ? t('lease_edit_title') : t('lease_modal_title'));
  _setText('lease-btn-create',         editing ? t('sec_save') : t('btn_create_lease'));
  _setAttr('combo-lease-prop-input',     'placeholder', t('ms_prop_ph'));
  _setAttr('combo-lease-tenant-input',   'placeholder', t('ms_client_ph2'));
  _setAttr('combo-lease-landlord-input', 'placeholder', t('ms_client_ph2'));

  const delBtn = document.getElementById('lease-btn-delete');
  if (delBtn) delBtn.style.display = editing ? '' : 'none';

  // Режим редактирования — подставляем данные договора
  if (editing) {
    const setV = (id, v) => { const e = document.getElementById(id); if (e) e.value = v ?? ''; };
    let l = (state.leases || []).find(x => x.id === App._editingLeaseId);
    if (!l) { try { l = await apiFetch('/leases/' + App._editingLeaseId); } catch(e) { l = null; } }
    if (l) {
      setV('lease-rent', l.rent_price ?? '');
      setV('lease-contract-date', l.contract_date || '');
      setV('lease-movein', l.move_in_date || '');
      setV('lease-end', l.end_date || '');
      setV('lease-reminder', l.reminder_date || '');
      setV('lease-contract-url', l.contract_url || '');
      setV('lease-notes', l.notes || '');
      document.getElementById('lease-status').value = l.status || 'active';
      if (l.property_id) selectComboItem('lease-prop', l.property_id, l.property_address || '—');
      if (l.tenant_id) selectComboItem('lease-tenant', l.tenant_id,
        (l.tenant_name || '') + (l.tenant_phone ? ' · ' + l.tenant_phone : ''));
      if (l.landlord_id) selectComboItem('lease-landlord', l.landlord_id,
        (l.landlord_name || '') + (l.landlord_phone ? ' · ' + l.landlord_phone : ''));
    }
  }
}

async function saveLease() {
  const propId     = getComboValue('lease-prop');
  const tenantId   = getComboValue('lease-tenant');
  const landlordId = getComboValue('lease-landlord');
  if (!propId)   { toast(t('err_no_property'), true); return; }
  if (!tenantId) { toast(t('toast_select_client'), true); return; }

  const val = id => (document.getElementById(id).value || '').trim();
  const body = {
    property_id:   propId,
    tenant_id:     tenantId,
    landlord_id:   landlordId || null,
    rent_price:    val('lease-rent') ? +val('lease-rent') : null,
    contract_date: val('lease-contract-date') || null,
    move_in_date:  val('lease-movein') || null,
    end_date:      val('lease-end') || null,
    reminder_date: val('lease-reminder') || null,
    contract_url:  val('lease-contract-url') || null,
    status:        document.getElementById('lease-status').value || 'active',
    notes:         val('lease-notes') || null,
  };

  try {
    if (App._editingLeaseId) {
      await apiFetch('/leases/' + App._editingLeaseId, { method: 'PATCH', body: JSON.stringify(body) });
      toast(t('toast_lease_saved'));
    } else {
      await apiFetch('/leases/', { method: 'POST', body: JSON.stringify(body) });
      toast(t('toast_lease_ok'));
    }
    closeModal('modal-lease');
    if (document.getElementById('page-leases').classList.contains('active')) loadLeases();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

async function deleteLease() {
  if (!App._editingLeaseId || !confirm(t('lease_del_confirm'))) return;
  try {
    await apiFetch('/leases/' + App._editingLeaseId, { method: 'DELETE' });
    toast(t('toast_lease_deleted'));
    closeModal('modal-lease');
    if (document.getElementById('page-leases').classList.contains('active')) loadLeases();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── SECURITY (смена пароля) ──────────────────────────────────────────────── */
function openSecurityModal() {
  ['sec-current','sec-new','sec-confirm'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  openModal('modal-security');
  _setText('sec-modal-title', t('sec_modal_title'));
  _setText('lbl-sec-current', t('sec_current_lbl'));
  _setText('lbl-sec-new',     t('sec_new_lbl'));
  _setText('lbl-sec-confirm', t('sec_confirm_lbl'));
  _setText('sec-btn-cancel',  t('btn_cancel'));
  _setText('sec-btn-save',    t('sec_save'));
  _setAttr('sec-new', 'placeholder', t('sec_min_ph'));
  const cur = document.getElementById('sec-current');
  if (cur) cur.focus();
}

async function saveNewPassword() {
  const cur = document.getElementById('sec-current').value;
  const nw  = document.getElementById('sec-new').value;
  const cf  = document.getElementById('sec-confirm').value;
  if (!cur || !nw)   { toast(t('sec_fill'), true); return; }
  if (nw.length < 8) { toast(t('sec_min_ph'), true); return; }
  if (nw !== cf)     { toast(t('sec_mismatch'), true); return; }
  try {
    await apiFetch('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: cur, new_password: nw }),
    });
    toast(t('sec_ok'));
    closeModal('modal-security');
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── CHANGE PHONE ─────────────────────────────────────────────────────────── */
function openPhoneModal() {
  openModal('modal-phone');
  _setText('phone-modal-title', t('phone_modal_title'));
  _setText('lbl-phone-new',     t('phone_new_lbl'));
  _setText('phone-btn-cancel',  t('btn_cancel'));
  _setText('phone-btn-save',    t('sec_save'));
  const el = document.getElementById('phone-new');
  if (el) { el.value = (state.agent && state.agent.phone) || ''; el.focus(); el.select(); }
}

async function savePhone() {
  const phone = document.getElementById('phone-new').value.trim();
  try {
    const updated = await apiFetch('/auth/me', {
      method: 'PATCH',
      body: JSON.stringify({ phone: phone || null }),
    });
    state.agent = updated;
    renderProfile();
    toast(t('phone_ok'));
    closeModal('modal-phone');
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── CHANGE EMAIL ─────────────────────────────────────────────────────────── */
function openEmailModal() {
  ['email-new','email-pass'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  openModal('modal-email');
  _setText('email-modal-title', t('email_modal_title'));
  _setText('lbl-email-new',     t('email_new_lbl'));
  _setText('lbl-email-pass',    t('email_pass_lbl'));
  _setText('email-btn-cancel',  t('btn_cancel'));
  _setText('email-btn-save',    t('sec_save'));
  const nw = document.getElementById('email-new');
  if (nw) { nw.value = (state.agent && state.agent.email) || ''; nw.focus(); nw.select(); }
}

async function saveEmail() {
  const email = document.getElementById('email-new').value.trim();
  const pass  = document.getElementById('email-pass').value;
  if (!email || !pass) { toast(t('email_fill'), true); return; }
  const emailRe = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  if (!emailRe.test(email)) { toast(t('email_invalid'), true); return; }
  try {
    const updated = await apiFetch('/auth/change-email', {
      method: 'POST',
      body: JSON.stringify({ new_email: email, current_password: pass }),
    });
    state.agent = updated;
    renderProfile();
    toast(t('email_ok'));
    closeModal('modal-email');
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── NOTIFICATIONS ────────────────────────────────────────────────────────── */
const NOTIF_KEYS = ['showings','tasks','leases','email'];

function _getNotifPrefs() {
  try { return JSON.parse(localStorage.getItem('bf_notif')) || {}; } catch(e) { return {}; }
}

function openNotifModal() {
  const prefs = _getNotifPrefs();
  NOTIF_KEYS.forEach(k => {
    const el = document.getElementById('notif-' + k);
    if (el) el.checked = prefs[k] !== false;   // default: включено
  });
  openModal('modal-notif');
  _setText('notif-modal-title',   t('prof_notif'));
  _setText('notif-showings-lbl',  t('notif_showings'));
  _setText('notif-showings-desc', t('notif_showings_d'));
  _setText('notif-tasks-lbl',     t('notif_tasks'));
  _setText('notif-tasks-desc',    t('notif_tasks_d'));
  _setText('notif-leases-lbl',    t('notif_leases'));
  _setText('notif-leases-desc',   t('notif_leases_d'));
  _setText('notif-email-lbl',     t('notif_email'));
  _setText('notif-email-desc',    t('notif_email_d'));
  _setText('notif-btn-cancel',    t('btn_cancel'));
  _setText('notif-btn-save',      t('sec_save'));
}

function saveNotif() {
  const prefs = {};
  NOTIF_KEYS.forEach(k => { const el = document.getElementById('notif-' + k); prefs[k] = !!(el && el.checked); });
  localStorage.setItem('bf_notif', JSON.stringify(prefs));
  toast(t('notif_saved'));
  closeModal('modal-notif');
}

/* ── SHOWING DETAIL & STATUS ─────────────────────────────────────────────── */

function openShowingDetail(showingId) {
  const s = state.showings.find(x => x.id === showingId);
  if (!s) return;

  const addr = s['property_address_' + state.addrLang] || s.property_address || '—';
  const city  = s['property_city_' + state.addrLang]    || s.property_city    || '';
  const statusMap = {
    confirmed: t('status_confirmed'),
    pending:   t('status_pending'),
    done:      t('status_done'),
    cancelled: t('status_cancelled'),
  };

  if (s.property_id) {
    setHtml('sd-address', `<a href="#" onclick="App.closeModal('modal-showing-detail');App.openProperty('${s.property_id}');return false" style="color:var(--navy);font-weight:600;text-decoration:underline">${esc(addr)}${city ? ', ' + esc(city) : ''}</a>`);
  } else if (s.is_partner_object || s.partner_object) {
    setHtml('sd-address', `<span class="type-badge type-renter">${t('partner_object')}</span> ${esc(s.partner_object || '—')}`);
  } else {
    setHtml('sd-address', esc(addr) + (city ? ', ' + esc(city) : ''));
  }
  if (s.client_id) {
    setHtml('sd-client', `<a href="#" onclick="App.closeModal('modal-showing-detail');App.openClientModal('${s.client_id}');return false" style="color:var(--navy);font-weight:600;text-decoration:underline">${esc(s.client_name || '—')}</a>`);
  } else {
    setHtml('sd-client', esc(s.client_name || '—'));
  }
  setHtml('sd-phone',    s.client_phone ? `<a href="tel:${esc(s.client_phone)}" style="color:var(--navy)">${esc(s.client_phone)}</a>` : '—');
  setHtml('sd-time',     fmtTime(s.scheduled_at) + ' · ' + fmtDate(s.scheduled_at));
  setHtml('sd-meta',     [
    s.property_rooms    ? s.property_rooms + ' ' + t('rooms') : null,
    s.property_area_sqm ? s.property_area_sqm + ' ' + t('dp_area') : null,
    s.property_price    ? '₪' + fmtPrice(s.property_price) : null,
  ].filter(Boolean).join(' · '));
  setHtml('sd-notes',    esc(s.notes || '—'));
  setHtml('sd-status-badge', `<span class="show-status ${statusClass(s.status)}">${statusMap[s.status] || s.status}</span>`);

  // Status buttons — highlight current
  document.querySelectorAll('.sd-status-btn').forEach(btn => {
    const isActive = btn.dataset.status === s.status;
    btn.style.opacity     = isActive ? '1'   : '0.5';
    btn.style.fontWeight  = isActive ? '600' : '400';
    btn.style.transform   = isActive ? 'scale(1.05)' : 'scale(1)';
  });

  document.getElementById('sd-showing-id').value = showingId;
  openModal('modal-showing-detail');
}

function statusClass(s) {
  return { confirmed:'ss-confirmed', pending:'ss-pending', done:'ss-done', cancelled:'ss-cancelled' }[s] || 'ss-pending';
}

async function changeShowingStatus(status) {
  const id = document.getElementById('sd-showing-id').value;
  if (!id) return;
  try {
    await apiFetch('/showings/' + id, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    });
    toast(t('toast_status_updated'));
    closeModal('modal-showing-detail');
    loadCalendar();
    // Also reload home if visible
    if (document.getElementById('page-home').classList.contains('active')) loadHome();
  } catch(e) { toast(t('err_prefix') + e.message, true); }
}

/* ── SHOWING MODAL ───────────────────────────────────────────────────────── */


/* ── COMBOBOX COMPONENT ──────────────────────────────────────────────────── */

const _combos = {};  // { id: { items, selectedId, selectedLabel, onSelect } }

function initCombo(id, items, opts = {}) {
  const input    = document.getElementById('combo-' + id + '-input');
  const dropdown = document.getElementById('combo-' + id + '-dropdown');
  const clearBtn = document.getElementById('combo-' + id + '-clear');
  if (!input || !dropdown) return;

  let curItems = items;
  const remote = opts.remoteSearch || null;   // async (q) => items[]  — поиск на сервере
  _combos[id] = { items, selectedId: null, selectedLabel: '', onSelect: opts.onSelect || null };

  function highlight(text, query) {
    if (!query) return esc(text);
    const idx = text.toLowerCase().indexOf(query.toLowerCase());
    if (idx === -1) return esc(text);
    return esc(text.slice(0, idx)) +
      '<mark class="combo-option-mark">' + esc(text.slice(idx, idx + query.length)) + '</mark>' +
      esc(text.slice(idx + query.length));
  }

  function paint(list, q) {
    if (!list.length) {
      dropdown.innerHTML = '<div class="combo-empty">Ничего не найдено</div>';
    } else {
      dropdown.innerHTML = list.slice(0, 40).map(item => `
        <div class="combo-option${item.id === _combos[id].selectedId ? ' selected' : ''}"
          data-id="${item.id}"
          onmousedown="selectComboItem('${id}', '${item.id}', \`${item.main.replace(/`/g,"'")}\`)">
          <div class="combo-option-main">${highlight(item.main, q)}</div>
          ${item.sub ? `<div class="combo-option-sub">${highlight(item.sub, q)}</div>` : ''}
        </div>`).join('');
    }
    dropdown.classList.add('open');
  }

  function renderLocal(query) {
    const q = (query || '').toLowerCase().trim();
    const filtered = q
      ? curItems.filter(item =>
          item.main.toLowerCase().includes(q) ||
          (item.sub  || '').toLowerCase().includes(q) ||
          (item.tags || []).some(t => t.toLowerCase().includes(q))
        )
      : curItems;
    paint(filtered, q);
  }

  async function renderRemote(query) {
    const q = (query || '').trim();
    if (!q) { curItems = items; paint(items, ''); return; }
    dropdown.innerHTML = '<div class="combo-empty">Поиск…</div>';
    dropdown.classList.add('open');
    try {
      const list = await remote(q);
      if (input.value.trim() !== q) return;   // ввод изменился — не перерисовываем
      curItems = list;
      paint(list, q.toLowerCase());
    } catch (e) { paint([], q); }
  }

  function renderDropdown(query) {
    if (!remote) { renderLocal(query); return; }
    clearTimeout(input._comboTimer);
    const q = (query || '').trim();
    if (!q) { curItems = items; paint(items, ''); return; }
    input._comboTimer = setTimeout(() => renderRemote(query), 250);
  }

  input.addEventListener('input', () => {
    const q = input.value.trim();
    clearBtn.classList.toggle('visible', q.length > 0);
    // Clear selection if user is typing something different
    if (q !== _combos[id].selectedLabel) {
      _combos[id].selectedId    = null;
      _combos[id].selectedLabel = '';
    }
    renderDropdown(q);
  });

  input.addEventListener('focus', () => {
    if (remote) { curItems = items; paint(items, ''); }
    else renderDropdown(input.value);
  });

  input.addEventListener('keydown', e => {
    const opts = dropdown.querySelectorAll('.combo-option');
    const focused = dropdown.querySelector('.combo-option.focused');
    let idx = [...opts].indexOf(focused);
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (focused) focused.classList.remove('focused');
      const next = opts[Math.min(idx + 1, opts.length - 1)];
      if (next) { next.classList.add('focused'); next.scrollIntoView({ block: 'nearest' }); }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (focused) focused.classList.remove('focused');
      const prev = opts[Math.max(idx - 1, 0)];
      if (prev) { prev.classList.add('focused'); prev.scrollIntoView({ block: 'nearest' }); }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = focused || opts[0];
      if (target) target.dispatchEvent(new MouseEvent('mousedown'));
    } else if (e.key === 'Escape') {
      dropdown.classList.remove('open');
    }
  });

  document.addEventListener('click', e => {
    if (!input.closest('.combo-wrap').contains(e.target)) {
      dropdown.classList.remove('open');
    }
  }, { capture: true });
}

function selectComboItem(id, itemId, label) {
  const combo = _combos[id];
  if (!combo) return;
  combo.selectedId    = itemId;
  combo.selectedLabel = label;
  const input    = document.getElementById('combo-' + id + '-input');
  const dropdown = document.getElementById('combo-' + id + '-dropdown');
  const clearBtn = document.getElementById('combo-' + id + '-clear');
  if (input)    { input.value = label; }
  if (dropdown) dropdown.classList.remove('open');
  if (clearBtn) clearBtn.classList.add('visible');
  if (combo.onSelect) combo.onSelect(itemId, label);
}

function clearCombo(id) {
  const combo = _combos[id];
  if (combo) { combo.selectedId = null; combo.selectedLabel = ''; }
  const input    = document.getElementById('combo-' + id + '-input');
  const dropdown = document.getElementById('combo-' + id + '-dropdown');
  const clearBtn = document.getElementById('combo-' + id + '-clear');
  if (input)    { input.value = ''; input.focus(); }
  if (dropdown) dropdown.classList.remove('open');
  if (clearBtn) clearBtn.classList.remove('visible');
}

function getComboValue(id) {
  return _combos[id]?.selectedId || null;
}

function resetCombo(id) {
  clearCombo(id);
}

// Open from calendar "+ Показ" — no preselected property
async function openNewShowingModal() {
  _currentPropertyId = null;

  // Show property combobox, hide summary
  const summary   = document.getElementById('ms-prop-summary');
  const comboWrap = document.getElementById('ms-prop-combo-wrap');
  if (summary)   summary.style.display   = 'none';
  if (comboWrap) comboWrap.style.display = 'block';

  await _loadShowingModalData();

  // Default date = selected calendar date or today
  document.getElementById('ms-date').value  = state.selectedDate || isoDate(new Date());
  document.getElementById('ms-time').value  = '11:00';
  document.getElementById('ms-notes').value = '';

  openModal('modal-showing');
  // Translate showing modal labels directly
  _setText('ms-modal-title', t('ms_title'));
  _setText('ms-prop-lbl',    t('ms_prop_lbl'));
  _setText('ms-client-lbl',  t('ms_client_lbl'));
  _setText('ms-date-lbl',    t('ms_date_lbl'));
  _setText('ms-time-lbl',    t('ms_time_lbl'));
  _setText('ms-notes-lbl',   t('ms_notes_lbl'));
  _setText('ms-btn-cancel',  t('btn_cancel'));
  const _msc = document.getElementById('ms-btn-create');
  if (_msc) { const sp = _msc.querySelector('span'); if (sp) sp.textContent = t('btn_create_show'); }
  _setAttr('ms-notes',           'placeholder', t('ms_notes_ph'));
  _setAttr('combo-prop-input',   'placeholder', t('ms_prop_ph'));
  _setAttr('combo-client-input', 'placeholder', t('ms_client_ph2'));
}

/* ── SHOWING MODAL ───────────────────────────────────────────────────────── */

// Holds the property currently open in detail panel
let _currentPropertyId = null;


// Shared: load and init combos for clients (and properties if needed)
async function _loadShowingModalData() {
  // Load clients
  if (!state.clients.length) {
    state.clients = await apiFetch('/clients/').catch(() => []);
  }
  // Load properties if needed for prop combobox
  if (!state.properties.length) {
    state.properties = await apiFetch('/properties/?limit=200').catch(() => []);
  }

  // Init client combobox
  const clientItems = state.clients.map(c => ({
    id:   c.id,
    main: c.name,
    sub:  c.phone || '',
    tags: [c.email || ''],
  }));
  initCombo('client', clientItems, {
    onSelect: (id) => { /* selectedId stored in _combos */ }
  });
  resetCombo('client');

  // Init property combobox (for calendar mode)
  const propToItem = p => ({
    id:   p.id,
    main: getAddr(p, 'address') + ', ' + getAddr(p, 'city'),
    sub:  [
      p.guid_1c  ? '#' + p.guid_1c.slice(0, 8) : null,
      p.rooms    ? p.rooms + ' ' + t('rooms') : null,
      p.area_sqm ? p.area_sqm + ' ' + t('dp_area') : null,
      p.price    ? '₪' + fmtPrice(p.price) : null,
    ].filter(Boolean).join(' · '),
    tags: [p.city || '', p.neighborhood || '', p.guid_1c || ''],
  });
  const propItems = state.properties.map(propToItem);
  // Поиск объекта — на сервере, по всей базе (адрес/город/район)
  const propRemoteSearch = async (q) => {
    const list = await apiFetch('/properties/?limit=50&q=' + encodeURIComponent(q)).catch(() => []);
    return list.map(propToItem);
  };
  initCombo('prop', propItems, {
    onSelect: (id) => { _currentPropertyId = id; },
    remoteSearch: propRemoteSearch,
  });
  resetCombo('prop');
}

async function openShowingModal() {
  if (!_currentPropertyId) return;

  // Show summary, hide property combobox
  const summary   = document.getElementById('ms-prop-summary');
  const comboWrap = document.getElementById('ms-prop-combo-wrap');
  if (summary)   summary.style.display   = 'flex';
  if (comboWrap) comboWrap.style.display = 'none';

  const prop = state.properties.find(p => p.id === _currentPropertyId)
    || await apiFetch('/properties/' + _currentPropertyId).catch(() => null);

  setHtml('ms-prop-title',
    prop ? esc(prop.title || getAddr(prop, 'address')) : '—');
  setHtml('ms-prop-addr',
    prop ? esc(getAddr(prop, 'address') + ', ' + getAddr(prop, 'city')) : '—');

  await _loadShowingModalData();

  document.getElementById('ms-date').value  = isoDate(new Date());
  document.getElementById('ms-time').value  = '11:00';
  document.getElementById('ms-notes').value = '';
  // сброс блока «объект партнёра»
  const pcb = document.getElementById('ms-partner-cb');
  if (pcb) pcb.checked = false;
  const pw = document.getElementById('ms-partner-wrap');
  if (pw) pw.style.display = 'none';
  const po = document.getElementById('ms-partner-obj');
  if (po) po.value = '';

  openModal('modal-showing');
  // Translate showing modal labels directly
  _setText('ms-modal-title', t('ms_title'));
  _setText('ms-prop-lbl',    t('ms_prop_lbl'));
  _setText('ms-client-lbl',  t('ms_client_lbl'));
  _setText('ms-date-lbl',    t('ms_date_lbl'));
  _setText('ms-time-lbl',    t('ms_time_lbl'));
  _setText('ms-notes-lbl',   t('ms_notes_lbl'));
  _setText('ms-btn-cancel',  t('btn_cancel'));
  const _msc = document.getElementById('ms-btn-create');
  if (_msc) { const sp = _msc.querySelector('span'); if (sp) sp.textContent = t('btn_create_show'); }
  _setAttr('ms-notes',           'placeholder', t('ms_notes_ph'));
  _setAttr('combo-prop-input',   'placeholder', t('ms_prop_ph'));
  _setAttr('combo-client-input', 'placeholder', t('ms_client_ph2'));
}

function onShowingPartnerToggle(checked) {
  const wrap = document.getElementById('ms-partner-wrap');
  if (wrap) wrap.style.display = checked ? 'block' : 'none';
  const summary   = document.getElementById('ms-prop-summary');
  const comboWrap = document.getElementById('ms-prop-combo-wrap');
  if (checked) {
    if (summary)   summary.style.display   = 'none';
    if (comboWrap) comboWrap.style.display = 'none';
  } else if (_currentPropertyId) {
    if (summary)   summary.style.display   = 'flex';
    if (comboWrap) comboWrap.style.display = 'none';
  } else {
    if (comboWrap) comboWrap.style.display = 'block';
  }
}

async function saveShowing() {
  // Get values from comboboxes
  const clientId = getComboValue('client');
  const date     = document.getElementById('ms-date').value;
  const time     = document.getElementById('ms-time').value;
  const notes    = document.getElementById('ms-notes').value.trim();
  const partner    = !!document.getElementById('ms-partner-cb')?.checked;
  const partnerObj = (document.getElementById('ms-partner-obj')?.value || '').trim();

  // Property: either from detail panel or from prop combobox
  if (!_currentPropertyId) _currentPropertyId = getComboValue('prop');

  if (!clientId)           { toast(t('toast_select_client'), true); return; }
  if (!date || !time)      { toast(t('toast_select_date'), true); return; }
  if (partner) {
    if (!partnerObj)       { toast(t('showing_partner_ph'), true); return; }
  } else if (!_currentPropertyId) {
    toast(t('err_no_property'), true); return;
  }

  const scheduledAt = date + 'T' + time + ':00';
  const propId = partner ? null : _currentPropertyId;

  try {
    // 1. Create showing
    const showing = await apiFetch('/showings/', {
      method: 'POST',
      body: JSON.stringify({
        property_id:  propId,
        client_id:    clientId,
        scheduled_at: scheduledAt,
        notes:        notes || null,
        is_partner_object: partner,
        partner_object:    partner ? partnerObj : null,
      }),
    });

    // 2. Create task linked to showing + property + client
    const clientName = state.clients.find(c => c.id === clientId)?.name || '';
    const propAddr   = partner ? partnerObj : (showing.property_address || '');
    await apiFetch('/tasks/', {
      method: 'POST',
      body: JSON.stringify({
        title:       `${t('task_showing_prefix')} — ${propAddr}${clientName ? ' · ' + clientName : ''}`,
        priority:    'normal',
        due_date:    scheduledAt,
        client_id:   clientId,
        property_id: propId,
        showing_id:  showing.id,
        notes:       notes || null,
      }),
    });

    closeModal('modal-showing');
    closeDetailPanelBtn();
    toast(t('toast_showing_ok'));

    // Refresh calendar and home if open
    if (document.getElementById('page-calendar').classList.contains('active')) {
      loadCalendar();
    }
    if (document.getElementById('page-home').classList.contains('active')) {
      loadHome();
    }

  } catch(e) {
    toast(t('err_prefix') + e.message, true);
  }
}

/* ── PUBLIC API (called from HTML) ──────────────────────────────────────── */
const App = {
  navTo,
  openProperty(id) {
    _currentPropertyId = id;
    loadPropertyDetail(id);
  },
  _currentPhotoIdx: 0,
  _showPhoto(idx) {
    const photos = App._currentPhotos || [];
    if (!photos.length) return;
    idx = (idx + photos.length) % photos.length;   // wrap around
    App._currentPhotoIdx = idx;
    const img = document.getElementById('dp-main-img');
    if (img) img.src = photos[idx];
    const ctr = document.getElementById('dp-ctr');
    if (ctr) ctr.textContent = (idx + 1) + ' / ' + photos.length;
    document.querySelectorAll('.dp-thumb').forEach((th, i) => th.classList.toggle('active', i === idx));
  },
  switchPhoto(idx) { App._showPhoto(idx); },
  prevPhoto() { App._showPhoto(App._currentPhotoIdx - 1); },
  nextPhoto() { App._showPhoto(App._currentPhotoIdx + 1); },
  async uploadPhotos(input) {
    const id = App._currentPropId;
    if (!id || !input.files.length) return;
    const fd = new FormData();
    [...input.files].forEach(f => fd.append('files', f));
    input.value = '';
    const upl = document.getElementById('dp-photo-upl');
    if (upl) upl.style.display = '';
    try {
      const res = await fetch(API + `/properties/${id}/photos`, {
        method: 'POST',
        headers: state.token ? { Authorization: 'Bearer ' + state.token } : {},
        body: fd,
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const p = await res.json();
      renderDetailPanel(p);   // перерисовать галерею с новыми фото
    } catch (e) {
      alert(t('photo_upload_err') || 'Не удалось загрузить фото');
    } finally {
      if (upl) upl.style.display = 'none';
    }
  },
  setPropDealFilter,
  onPropSearch,
  togglePropFilters,
  onPropCity,
  onPropType,
  onPropNum,
  onPropLeaseEnd,
  togglePropFeature,
  resetPropFilters,
  setClientTypeFilter,
  onClientSearch,
  setLeaseStatusFilter,
  onLeaseSearch,
  toggleLeaseFilters,
  onLeaseFilter,
  resetLeaseFilters,
  setLeadStatusFilter,
  onLeadSearch,
  openLeadCard,
  saveLeadCard,
  deleteLead,
  addLeadComment,
  _editingLeadId: null,
  closeDetailPanel,
  closeDetailPanelBtn,
  openModal,
  closeModal,
  logout,
  handleLogin,
  openShowingModal,
  openNewShowingModal,
  clearCombo,
  saveShowing,
  onShowingPartnerToggle,
  setAddrLang,
  openTaskModal,
  setTaskPrio,
  saveTask,
  openClientModal,
  setClientType,
  saveClient,
  deleteClientFromModal,
  openLeaseModal,
  saveLease,
  deleteLease,
  _editingLeaseId: null,
  addClientInterest,
  addPropInterest,
  changeInterestStatus,
  removeInterest,
  openEventForClient,
  refreshFromWhatsApp,
  _editingClientId: null,
  _dpPropId: null,
  _eventClientId: null,
  openSecurityModal,
  saveNewPassword,
  openPhoneModal,
  savePhone,
  openEmailModal,
  saveEmail,
  openForgotModal,
  sendForgotPassword,
  openResetModal,
  saveResetPassword,
  openNotifModal,
  saveNotif,
  openTaskDetail,
  toggleTaskDone,
  deleteTask,
  prevWeek,
  nextWeek,
  goToday,
  selectDay,
  calClientSearch,
  calClientClear,
  toggleSidebar,
  closeSidebar,
  forceUpdate,
  importFromContacts,
  openBroadcast,
  sendBroadcast,
  openLeadLinked,
  createClientFromLead,
  pickContactForLead,
  openShowingDetail,
  changeShowingStatus,
  _currentPhotos: [],
  _propSearchTimer: null,
  _clientSearchTimer: null,
};

/* ── LANG CHANGE RE-RENDER ───────────────────────────────────────────────── */
function onLangChange() {
  // Re-render the currently active page
  const active = document.querySelector('.page.active')?.id?.replace('page-','');
  if (active === 'home')     renderHome();
  if (active === 'objects')  renderProperties();
  if (active === 'crm')      renderClients();
  if (active === 'leads')    renderLeadsAgent();
  if (active === 'leases')   renderLeases();
  if (active === 'calendar') renderCalendar();
  if (active === 'profile')  renderProfile();

  // Сохраняем язык интерфейса в профиль (для локализации писем/уведомлений)
  if (state.token) {
    const lang = localStorage.getItem('bf_lang') || 'ru';
    if (state.agent) state.agent.preferred_lang = lang;
    apiFetch('/auth/me', { method: 'PATCH', body: JSON.stringify({ preferred_lang: lang }) }).catch(() => {});
  }
}

window._onLangChange = null;
/* ── INIT ────────────────────────────────────────────────────────────────── */
// Отключаем автоподстановку браузера (контакты/адреса) на текстовых полях.
// Chrome игнорирует autocomplete="off" для «контактных» полей, поэтому ставим
// new-password — его он уважает и не показывает подсказки контактов/адресов.
function killBrowserAutofill() {
  const skip = new Set(['password','checkbox','radio','date','file','hidden','range','color','number','submit','button','datetime-local','time']);
  document.querySelectorAll('input, textarea').forEach(el => {
    const ty = (el.getAttribute('type') || 'text').toLowerCase();
    if (skip.has(ty)) return;
    el.setAttribute('autocomplete', 'new-password');
    el.setAttribute('autocorrect', 'off');
    el.setAttribute('autocapitalize', 'off');
    el.setAttribute('spellcheck', 'false');
  });
}

document.addEventListener('DOMContentLoaded', () => {
  // Topbar date
  const d = new Date();
  const datEl = document.getElementById('topbar-date');
  if (datEl) datEl.textContent = t('days')[d.getDay()] + ', ' + d.getDate() + ' ' + t('months')[d.getMonth()];

  // Build week strip dates
  const strip = document.querySelectorAll('.week-day[data-offset]');
  strip.forEach(el => {
    const offset = parseInt(el.dataset.offset);
    const day = new Date(state.currentWeekStart);
    day.setDate(day.getDate() + offset);
    el.dataset.date = isoDate(day);
    el.querySelector('.wd-num').textContent = day.getDate();
    if (isoDate(day) === isoDate(new Date())) el.classList.add('today');
    else el.classList.remove('today');
  });

  applyLang();
  killBrowserAutofill();

  // Кнопка «Из контактов» — только при поддержке Contact Picker API (Chrome/Android)
  if (_contactsSupported()) {
    const btn = document.getElementById('btn-import-contacts');
    if (btn) btn.style.display = '';
  }

  // Ссылка восстановления пароля из письма: /app/agent/?reset=<token>
  const resetToken = new URLSearchParams(window.location.search).get('reset');
  if (resetToken) {
    openResetModal(resetToken);
    return;
  }

  if (state.token) {
    showApp();
    bootstrapApp();
  } else {
    showLogin();
  }
});
