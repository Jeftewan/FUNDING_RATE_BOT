let currentTab = 'opportunities';
let currentSubTab = 'cex';
let refreshTimer = null;
const calcCache = {};  // oppId -> { html, capVal, levVal }

// ── Auto-execution state ──────────────────────────────────────
const CEX_EXCHANGES = ['binance', 'bybit', 'okx', 'bitget'];
let _oppMeta = {};            // oppId -> {symbol, mode, exchange, long_exchange, short_exchange, has_spot}
let _cexKeys = new Set();     // lowercased exchange names the user has keys for
let _cexKeysLoaded = false;
let _execContinue = null;     // continuation set by a dry-run result modal

async function loadUserKeys() {
  try {
    const res = await fetch('/api/account');
    if (res.status === 401) return;
    const data = await res.json();
    if (!data.ok) return;
    _cexKeys = new Set((data.exchange_keys || [])
      .filter(k => k.has_key).map(k => (k.exchange || '').toLowerCase()));
    _cexKeysLoaded = true;
  } catch (e) { /* non-fatal */ }
}

// ── Toast notification system ────────────────────────────────
function showToast(msg, type = 'info', duration = 4000) {
  const container = document.getElementById('toast-container');
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  const icons = { success: '\u2713', error: '\u2717', warning: '\u26A0', info: '\u2139' };
  toast.innerHTML = `<span class="toast-icon">${icons[type] || icons.info}</span><span class="toast-msg">${msg}</span>`;
  toast.onclick = () => dismissToast(toast);
  container.appendChild(toast);
  setTimeout(() => dismissToast(toast), duration);
  return toast;
}

function dismissToast(toast) {
  if (toast.classList.contains('hiding')) return;
  toast.classList.add('hiding');
  toast.addEventListener('animationend', () => toast.remove());
}

function showConfirm(msg) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'confirm-overlay';
    overlay.innerHTML = `
      <div class="confirm-box">
        <div class="confirm-msg">${msg}</div>
        <div class="confirm-actions">
          <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
          <button class="btn btn-primary" data-action="ok">Confirmar</button>
        </div>
      </div>`;
    const close = (val) => { overlay.remove(); resolve(val); };
    overlay.querySelector('[data-action="ok"]').onclick = () => close(true);
    overlay.querySelector('[data-action="cancel"]').onclick = () => close(false);
    overlay.onclick = (e) => { if (e.target === overlay) close(false); };
    const onEsc = (e) => { if (e.key === 'Escape') { document.removeEventListener('keydown', onEsc); close(false); } };
    document.addEventListener('keydown', onEsc);
    document.body.appendChild(overlay);
    overlay.querySelector('[data-action="ok"]').focus();
  });
}

// ── Loading skeletons ─────────────────────────────────────────
function showSkeletons(el, count = 3) {
  el.innerHTML = Array.from({length: count}, () => `
    <div class="skeleton-card">
      <div class="skeleton skeleton-line w60"></div>
      <div class="skeleton-grid">
        <div class="skeleton skeleton-line w80"></div>
        <div class="skeleton skeleton-line w40"></div>
        <div class="skeleton skeleton-line w60"></div>
        <div class="skeleton skeleton-line w30"></div>
      </div>
      <div class="skeleton skeleton-line w40" style="margin-top:12px"></div>
    </div>`).join('');
}

// ── Sort & filter state ──────────────────────────────────────
let sortState = { field: 'netapr', dir: 'desc' };
let _lastCexData = null;
let _lastDefiData = null;

function setSort(field) {
  if (sortState.field === field) {
    sortState.dir = sortState.dir === 'desc' ? 'asc' : 'desc';
  } else {
    sortState.field = field;
    sortState.dir = field === 'be' ? 'asc' : 'desc';
  }
  document.querySelectorAll('.sort-btn').forEach(b => {
    const isActive = b.dataset.sort === field;
    b.classList.toggle('active', isActive);
    if (isActive) {
      const arrow = sortState.dir === 'desc' ? ' \u25BC' : ' \u25B2';
      b.textContent = b.textContent.replace(/ [\u25BC\u25B2]/, '') + arrow;
    } else {
      b.textContent = b.textContent.replace(/ [\u25BC\u25B2]/, '');
    }
  });
  applyFilters();
}

function applyFilters() {
  // Invalidate hash so render always happens on user-triggered filter
  _lastCexHash = ''; _lastDefiHash = '';
  if (currentSubTab === 'cex' && _lastCexData) renderOpps(_lastCexData);
  else if (currentSubTab === 'defi' && _lastDefiData) renderDefiOpps(_lastDefiData);
}

// ── Unified opportunity filters (Filtros panel) ──────────────
// Foco Binance (backend ENABLED_EXCHANGES=binance): un filtro guardado con otros
// exchanges no tiene chip → no filtra nada en vez de ocultarlo todo.
const ALL_EXCHANGES = ['Binance'];
let _saveFiltersTimer = null;

function getFilterState() {
  const num = (id) => {
    const v = parseFloat(document.getElementById(id)?.value);
    return isNaN(v) ? null : v;
  };
  const exchanges = Array.from(
    document.querySelectorAll('#f-exchanges input:checked')
  ).map(c => c.value);
  const hn = document.getElementById('f-hideneg');
  return { apr: num('f-apr'), napr: num('f-napr'), hideNeg: hn ? hn.checked : true,
           conf: num('f-conf'), days: num('f-days'), vol: num('f-vol'), exchanges };
}

function matchesFilters(o, f) {
  const pred = o.model_prediction;
  // Predicción ≤ 0 = el modelo espera perder dinero tras fees → oculta por defecto.
  if (f.hideNeg && pred != null && pred <= 0) return false;
  if (f.napr != null && pred != null && pred < f.napr) return false;
  // Confianza mínima: solo filtra las que tienen confianza calculada.
  if (f.conf != null && f.conf > 0 && o.confidence != null && o.confidence * 100 < f.conf) return false;
  if (f.apr != null && (o.apr || 0) < f.apr) return false;
  if (f.days != null && (o.estimated_hold_days || 0) < f.days) return false;
  if (f.vol != null && f.vol > 0) {
    const v = o.volume_24h || 0;
    // volume 0/unknown (DeFi) passes; only hide known-but-too-small volume.
    if (v > 0 && v < f.vol) return false;
  }
  if (f.exchanges.length) {
    const exs = [o.exchange, o.long_exchange, o.short_exchange].filter(Boolean);
    if (!exs.some(e => f.exchanges.includes(e))) return false;
  }
  return true;
}

function renderExchangeChips(selected) {
  const cont = document.getElementById('f-exchanges');
  if (!cont) return;
  const sel = new Set(selected || []);
  cont.innerHTML = ALL_EXCHANGES.map(ex =>
    `<label class="ex-chip"><input type="checkbox" value="${ex}" ${sel.has(ex) ? 'checked' : ''} onchange="onFilterChange()">${ex}</label>`
  ).join('');
}

function toggleFilters() {
  const p = document.getElementById('filter-panel');
  if (!p) return;
  const show = p.style.display === 'none';
  p.style.display = show ? '' : 'none';
  document.getElementById('btn-filtros')?.classList.toggle('active', show);
}

function resetFilters() {
  ['f-apr','f-napr','f-conf','f-days','f-vol'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  const hn = document.getElementById('f-hideneg');
  if (hn) hn.checked = true;
  renderExchangeChips([]);
  onFilterChange();
}

function onFilterChange() {
  applyFilters();
  if (_saveFiltersTimer) clearTimeout(_saveFiltersTimer);
  _saveFiltersTimer = setTimeout(saveFilters, 800);
}

async function saveFilters() {
  const f = getFilterState();
  const data = {
    min_apr: f.apr != null ? f.apr : 0,
    min_net_apr: f.napr != null ? f.napr : 0,
    hide_negative: f.hideNeg,
    min_confidence: f.conf != null ? f.conf : 0,
    min_stability_days: f.days != null ? f.days : 0,
    min_volume: f.vol != null ? f.vol : 0,
    allowed_exchanges: f.exchanges.join(','),
  };
  try {
    await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
  } catch (e) { console.error('saveFilters error:', e); }
}

async function loadFilters() {
  try {
    const res = await fetch('/api/config');
    const cfg = await res.json();
    const set = (id, val) => {
      const el = document.getElementById(id);
      if (el && val != null) el.value = val;
    };
    set('f-apr', cfg.min_apr);
    set('f-napr', cfg.min_net_apr);
    if (cfg.min_confidence) set('f-conf', cfg.min_confidence);
    const hn = document.getElementById('f-hideneg');
    if (hn) hn.checked = cfg.hide_negative !== false;
    set('f-days', cfg.min_stability_days);
    set('f-vol', cfg.min_volume);
    const allowed = (cfg.allowed_exchanges || '')
      .split(',').map(s => s.trim()).filter(Boolean);
    renderExchangeChips(allowed);
    applyFilters();
  } catch (e) { console.error('loadFilters error:', e); }
}

function sortAndFilter(opps) {
  const query = (document.getElementById('search-symbol')?.value || '').toLowerCase();
  const f = getFilterState();
  let filtered = opps.filter(o =>
    (!query || o.symbol.toLowerCase().includes(query)) && matchesFilters(o, f)
  );

  const fieldMap = {
    // Ordena por Net APR predicho (número principal mostrado); fallback al score
    // calibrado solo cuando no hay predicción del modelo.
    // Con riesgo de desplome medido, el descontado.
    netapr: o => (o.net_apr_risk != null ? o.net_apr_risk : o.model_prediction != null ? o.model_prediction : (o.score || 0)),
    // Consenso del panel de analistas (1–10); sin consenso → confianza del tier.
    conf: o => (o.consensus != null ? o.consensus * 100 : o.confidence != null ? o.confidence * 100 - (o.rel_width || 0) / 1000 - 1000 : -2000),
    apr: o => o.apr || 0,
    fr: o => o.funding_rate || o.rate_differential || 0,
    net3d: o => o.net_3d_revenue_per_1000 || 0,
    volume: o => o.volume_24h || 0,
    be: o => o.break_even_hours || 999,
  };
  const getter = fieldMap[sortState.field] || fieldMap.netapr;
  const mult = sortState.dir === 'desc' ? -1 : 1;
  filtered.sort((a, b) => mult * (getter(a) - getter(b)));
  return filtered;
}

// ── Data hash for anti-flicker ───────────────────────────────
let _lastCexHash = '';
let _lastDefiHash = '';
let _lastPosHash = '';
let _isFirstRender = true;

function oppHash(data) {
  // Hash based on opportunity IDs + scores + scan_count (ignoring mins_to_next which changes every tick)
  const opps = data.opportunities || [];
  const key = opps.map(o => o._id + ':' + (o.model_prediction != null ? o.model_prediction.toFixed(1) : (o.score||0)) + ':' + (o.net_apr_risk != null ? o.net_apr_risk.toFixed(0) : '') + ':' + (o.apr||0).toFixed(1)).join('|');
  return key + '#' + (data.scan_count || 0) + '#' + opps.length;
}

function posHash(data) {
  const pos = data.positions || [];
  const key = pos.map(p => p.symbol + ':' + (p.net_earned||0).toFixed(2) + ':' + (p.payment_count||0)).join('|');
  return key + '#' + pos.length;
}

// Smooth DOM update: fade out briefly, swap, fade in
function smoothUpdate(el, newHTML) {
  if (_isFirstRender) {
    el.innerHTML = newHTML;
    return;
  }
  el.style.opacity = '0.6';
  el.style.transition = 'opacity 0.15s';
  setTimeout(() => {
    el.innerHTML = newHTML;
    el.style.opacity = '1';
    setTimeout(() => { el.style.transition = ''; }, 150);
  }, 80);
}

// ── Earnings chart ───────────────────────────────────────────
let _earningsChart = null;
let _chartMode = 'cumulative';  // 'cumulative' | 'daily'
let _lastDailyEarnings = null;
let _lastPositionsForChart = [];
const CHART_COLORS = ['#22c55e','#3b82f6','#f59e0b','#ef4444','#8b5cf6','#06b6d4','#ec4899'];

function setChartMode(mode) {
  _chartMode = (mode === 'daily') ? 'daily' : 'cumulative';
  document.querySelectorAll('.earnings-chart-toggle .chart-tab').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === _chartMode);
  });
  _drawEarningsChart();
}

function renderEarningsChart(positions) {
  _lastPositionsForChart = positions || [];
  _drawEarningsChart();
}

function _drawEarningsChart() {
  const container = document.getElementById('earnings-chart-container');
  const canvas = document.getElementById('earnings-chart');
  if (!container || !canvas || typeof Chart === 'undefined') return;

  if (_earningsChart) { _earningsChart.destroy(); _earningsChart = null; }

  if (_chartMode === 'daily') {
    const series = _lastDailyEarnings?.series || [];
    const hasData = series.some(s => s.earned !== 0);
    if (!hasData) { container.style.display = 'none'; return; }
    container.style.display = '';

    const labels = series.map(s => s.date);
    const data = series.map(s => s.net);
    const colors = data.map(v => v >= 0 ? '#22c55e' : '#ef4444');

    _earningsChart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [{
          label: 'Ganancia neta diaria',
          data,
          backgroundColor: colors,
          borderWidth: 0,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: ctx => '$' + ctx.parsed.y.toFixed(4) } },
        },
        scales: {
          x: {
            ticks: {
              color: '#555', font: { size: 9 }, maxRotation: 0, autoSkip: true,
              callback: function(v) {
                const lbl = this.getLabelForValue(v);
                const parts = lbl.split('-');
                return parts.length === 3 ? `${parts[2]}/${parts[1]}` : lbl;
              },
            },
            grid: { color: '#1a1d2344' },
          },
          y: {
            ticks: { color: '#555', font: { size: 9 }, callback: v => '$' + v.toFixed(2) },
            grid: { color: '#1a1d2344' },
          },
        },
        animation: { duration: 200 },
      },
    });
    return;
  }

  // Cumulative mode (active positions)
  const withPayments = _lastPositionsForChart.filter(p => p.payments?.length >= 2);
  if (!withPayments.length) { container.style.display = 'none'; return; }
  container.style.display = '';

  const datasets = withPayments.map((p, i) => ({
    label: `${p.symbol} (${p.exchange || p.long_exchange + '/' + p.short_exchange})`,
    data: p.payments
      .filter(pay => !pay.kind)
      .map(pay => ({ x: pay.ts * 1000, y: pay.cumulative })),
    borderColor: CHART_COLORS[i % CHART_COLORS.length],
    backgroundColor: CHART_COLORS[i % CHART_COLORS.length] + '22',
    fill: false,
    borderWidth: 2,
    pointRadius: 2,
    tension: 0.3,
  }));

  _earningsChart = new Chart(canvas, {
    type: 'line',
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { position: 'top', labels: { color: '#888', font: { size: 10, family: 'JetBrains Mono' }, boxWidth: 12 } },
        tooltip: { mode: 'index', intersect: false },
      },
      scales: {
        x: {
          type: 'linear',
          ticks: { color: '#555', font: { size: 9 }, callback: v => new Date(v).toLocaleDateString('es', { day: '2-digit', month: 'short' }) },
          grid: { color: '#1a1d2344' },
        },
        y: {
          ticks: { color: '#555', font: { size: 9 }, callback: v => '$' + v.toFixed(2) },
          grid: { color: '#1a1d2344' },
        },
      },
      animation: { duration: 300 },
    },
  });
}

function renderEarningsKpis(daily) {
  const el = document.getElementById('earnings-kpis');
  if (!el) return;
  if (!daily) { el.innerHTML = ''; return; }

  const today = daily.today?.net || 0;
  const yest = daily.yesterday?.net || 0;
  const last7 = daily.last_7d?.net || 0;
  const last30 = daily.last_30d?.net || 0;
  const total = daily.all_time?.net || 0;
  const apr = daily.realized_apr_7d || 0;

  let deltaPct = 0;
  let deltaTxt = '';
  if (yest !== 0) {
    deltaPct = ((today - yest) / Math.abs(yest)) * 100;
    deltaTxt = `${deltaPct >= 0 ? '+' : ''}${deltaPct.toFixed(0)}% vs ayer`;
  } else if (today !== 0) {
    deltaTxt = 'sin dato ayer';
  }
  const cls = (v) => v > 0 ? 'kpi-positive' : (v < 0 ? 'kpi-negative' : '');
  const fmt = (v) => `${v >= 0 ? '' : '-'}$${Math.abs(v).toFixed(2)}`;

  el.innerHTML = `
    <div class="kpi-card ${cls(today)}">
      <div class="kpi-label">Hoy</div>
      <div class="kpi-value">${fmt(today)}</div>
      <div class="kpi-sub">${deltaTxt || '&nbsp;'}</div>
    </div>
    <div class="kpi-card ${cls(last7)}">
      <div class="kpi-label">7 dias</div>
      <div class="kpi-value">${fmt(last7)}</div>
      <div class="kpi-sub">APR realizado ${apr.toFixed(1)}%</div>
    </div>
    <div class="kpi-card ${cls(last30)}">
      <div class="kpi-label">30 dias</div>
      <div class="kpi-value">${fmt(last30)}</div>
      <div class="kpi-sub">&nbsp;</div>
    </div>
    <div class="kpi-card ${cls(total)}">
      <div class="kpi-label">Total</div>
      <div class="kpi-value">${fmt(total)}</div>
      <div class="kpi-sub">activas + cerradas</div>
    </div>`;
}

async function loadDailyEarnings() {
  try {
    const res = await fetch('/api/earnings/daily?days=30');
    const data = await res.json();
    if (data.ok) {
      _lastDailyEarnings = data;
      renderEarningsKpis(data);
      if (_chartMode === 'daily') _drawEarningsChart();
    }
  } catch (e) {
    console.error('loadDailyEarnings error:', e);
  }
}

// ── Exchange status ──────────────────────────────────────────
let _exchangeStatusTimer = 0;
async function loadExchangeStatus() {
  try {
    const res = await fetch('/api/exchanges/status');
    const data = await res.json();
    const el = document.getElementById('st-exchanges');
    if (!el || !data.exchanges) return;
    el.innerHTML = Object.entries(data.exchanges).map(([name, info]) => {
      const ok = info.status === 'ok' || info.connected;
      return `<span><i class="exchange-dot ${ok ? 'ok' : 'err'}"></i>${name}</span>`;
    }).join('');
  } catch (e) {}
}

// ── Tab switching ─────────────────────────────────────────────
function switchTab(tab) {
  currentTab = tab;
  // Update pages
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.getElementById('page-' + tab).classList.add('active');
  // Update top tabs (desktop)
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  const topTab = document.getElementById('tab-' + tab);
  if (topTab) topTab.classList.add('active');
  // Update bottom nav (mobile)
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  const botNav = document.getElementById('bnav-' + tab);
  if (botNav) botNav.classList.add('active');
  // Force fresh render on tab switch
  if (tab === 'opportunities') { _lastCexHash = ''; _lastDefiHash = ''; }
  else if (tab === 'positions') { _lastPosHash = ''; }
  refresh();
}

function switchSubTab(sub) {
  currentSubTab = sub;
  document.querySelectorAll('.sub-tab').forEach(t => t.classList.remove('active'));
  document.getElementById('subtab-' + sub).classList.add('active');
  document.getElementById('opp-list-cex').style.display = sub === 'cex' ? '' : 'none';
  document.getElementById('opp-list-defi').style.display = sub === 'defi' ? '' : 'none';
  loadCurrentOpps();
}

function loadCurrentOpps() {
  if (currentSubTab === 'cex') loadOpps();
  else loadDefiOpps();
}

function refresh() {
  if (currentTab === 'opportunities') loadCurrentOpps();
  else if (currentTab === 'positions') loadPositions();
  else if (currentTab === 'reports') loadReportMonths();
  else if (currentTab === 'config') loadConfig();
  else if (currentTab === 'account') loadAccount();
}

// ── Auto refresh ──────────────────────────────────────────────
function startRefresh() {
  if (refreshTimer) clearInterval(refreshTimer);
  refreshTimer = setInterval(refresh, 30000);
}

// ── Live counter update (no DOM rebuild) ─────────────────────
function updateLiveCounters(data) {
  // Only update status bar on auto-refresh (no card rebuild)
  updateStatus(data);
  setScanUI(!!data.scanning);
}

// ── Opportunities ─────────────────────────────────────────────
async function loadOpps() {
  const el = document.getElementById('opp-list-cex');
  if (!el.children.length || el.querySelector('.skeleton-card')) showSkeletons(el);
  try {
    const res = await fetch('/api/opportunities');
    const data = await res.json();
    _lastCexData = data;
    // Anti-flicker: skip re-render if opportunities unchanged
    const h = oppHash(data);
    if (h !== _lastCexHash || el.querySelector('.skeleton-card')) {
      _lastCexHash = h;
      renderOpps(data);
    } else {
      // Just update live counters (mins_to_next) without full re-render
      updateLiveCounters(data);
    }
    updateStatus(data);
    setScanUI(!!data.scanning);
  } catch (e) {
    console.error('loadOpps error:', e);
  }
}

// ── Análisis IA bajo demanda por oportunidad ─────────────────
// Veredicto determinista del modelo (backend) + explicación de Gemini.
let _oppAiData = {};
const AI_ICON = '<svg class="ai-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a4 4 0 014 4v1a4 4 0 01-8 0V6a4 4 0 014-4z"/><path d="M8 14s-4 2-4 6h16c0-4-4-6-4-6"/></svg>';

function oppAiHtml(oppId, i) {
  const a = _oppAiData[oppId];
  if (!a) {
    return `<button class="btn-ai-toggle" onclick="analyzeOppAI('${oppId}',${i})">${AI_ICON}<span class="ai-label">Analizar con IA</span></button>`;
  }
  const cls = a.signal === 'ENTRAR' ? 'ai-buy' : a.signal === 'NO ENTRAR' ? 'ai-avoid' : 'ai-hold';
  const lev = (a.facts && a.facts.lev || []).map(l =>
    `<tr${l.x === a.facts.lev_rec ? ' class="ai-lev-rec" title="Recomendado (backtest con seguros)"' : ''}><td>${l.x}x</td><td>${l.roc == null ? '—' : l.roc.toFixed(1) + '%'}</td><td>${l.usd_d == null ? '—' : '$' + l.usd_d.toFixed(2)}</td><td>${l.liq}%</td></tr>`).join('');
  const risks = (a.risks || []).map(r => `<li>${escapeHtml(r)}</li>`).join('');
  return `
    <button class="btn-ai-toggle" onclick="this.parentElement.classList.toggle('open')">
      ${AI_ICON}<span class="ai-label">Analisis IA</span>
      <span class="ai-badge ${cls}">${a.signal}</span>
      <svg class="ai-arrow" width="10" height="10" viewBox="0 0 10 10"><path d="M2 4l3 3 3-3" stroke="currentColor" fill="none" stroke-width="1.5"/></svg>
    </button>
    <div class="ai-body">
      <div class="ai-analysis">${escapeHtml(a.analysis || a.reason || '')}</div>
      ${lev ? `<table class="ai-lev"><tr><th>Apal.</th><th>APR s/capital</th><th>USD/día ($${a.facts.capital})</th><th>Liq. a +</th></tr>${lev}</table>` : ''}
      ${a.leverage ? `<div class="ai-action-plan"><span class="ai-action-label">Apalancamiento:</span> ${escapeHtml(a.leverage)}</div>` : ''}
      ${risks ? `<ul class="ai-risks">${risks}</ul>` : ''}
      ${a.watch ? `<div class="ai-action-plan"><span class="ai-action-label">Vigilar:</span> ${escapeHtml(a.watch)}</div>` : ''}
    </div>`;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

async function analyzeOppAI(oppId, i) {
  const box = document.getElementById('ai-' + i);
  if (box) box.innerHTML = `<button class="btn-ai-toggle" disabled>${AI_ICON}<span class="ai-label">Analizando...</span></button>`;
  const cap = parseFloat(document.getElementById('cap-' + i)?.value) || 1000;
  try {
    const res = await fetch(`/api/opportunities/${encodeURIComponent(oppId)}/ai`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ capital: cap }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.msg || 'sin resultado');
    _oppAiData[oppId] = data.analysis;
  } catch (e) {
    showToast('Error en el análisis IA: ' + e.message, 'error');
  }
  if (box) { box.innerHTML = oppAiHtml(oppId, i); if (_oppAiData[oppId]) box.classList.add('open'); }
}

// ── Modal "Análisis" por oportunidad ─────────────────────────
// Gráficas tipo Coinglass (funding liquidado, precio spot vs perp + basis, OI y top
// traders) + panel de analistas con consenso 1–10 y frecuencias REALES de casos
// parecidos (backend: analysis/opportunity_analysis.py, models/analyst_table.json).
let _anCharts = [];
let _anData = null;
let _anLastFocus = null;
const AN_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/></svg>';
const VOTE_TXT = { '1': ['▲', 'Favorable', 'v-pos'], '0': ['●', 'Neutral', 'v-neu'], '-1': ['▼', 'Desfavorable', 'v-neg'] };

function consClass(c) { return c == null ? '' : c >= 6 ? 'cons-pos' : c > 5 ? 'cons-neu' : 'cons-neg'; }
function pct0(x) { return x == null ? '—' : Math.round(x * 100) + '%'; }
function fmtDate(ms) { const d = new Date(ms); return d.toLocaleDateString('es-CO', { day: '2-digit', month: 'short' }); }
function fmtNum(v, d = 2) { return v == null || isNaN(v) ? '—' : Number(v).toFixed(d); }
function fmtUsdShort(v) { if (v == null) return '—'; const a = Math.abs(v); return a >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : a >= 1e3 ? (v / 1e3).toFixed(0) + 'K' : v.toFixed(0); }

const AN_FMT = {   // cómo mostrar el valor de cada variable de analista
  p_prod: v => v.toFixed(1) + '% APR', streak: v => v.toFixed(0) + ' pagos', pct: v => v.toFixed(0) + '%',
  ep_med_days: v => v.toFixed(1) + ' d', ep_age_days: v => v.toFixed(1) + ' d', relw: v => v.toFixed(2),
  regime_median_daily: v => (v * 365 * 100).toFixed(1) + '% APR', basis_24h: v => v.toFixed(3) + '%',
  basis_chg_24h: v => (v >= 0 ? '+' : '') + v.toFixed(3) + ' pp', log_oi_usd: v => '$' + fmtUsdShort(Math.pow(10, v)),
  oi_chg_24h_pct: v => (v >= 0 ? '+' : '') + v.toFixed(1) + '%', top_ls_24h: v => v.toFixed(2),
  volatility_7d: v => (v * 100).toFixed(1) + '%/día',
};

function openAnalysis(oppId, i) {
  const meta = _oppMeta[oppId] || {};
  const cap = parseFloat(document.getElementById('cap-' + i)?.value) || 1000;
  _anLastFocus = document.activeElement;
  closeAnalysis();
  const ov = document.createElement('div');
  ov.className = 'an-overlay';
  ov.id = 'an-overlay';
  ov.innerHTML = `
    <div class="an-modal" role="dialog" aria-modal="true" aria-labelledby="an-title">
      <div class="an-head">
        <div><h2 id="an-title">${escapeHtml(meta.symbol || oppId)} <span class="an-sub">${meta.spot_venue === 'bsc' ? 'Alpha on-chain' : 'Spot CEX'} · análisis</span></h2></div>
        <button class="an-close" onclick="closeAnalysis()" aria-label="Cerrar análisis">✕</button>
      </div>
      <div class="an-tabs" role="tablist">
        <button role="tab" class="an-tab active" aria-selected="true" data-tab="sum" onclick="anTab('sum')">Resumen</button>
        <button role="tab" class="an-tab" aria-selected="false" data-tab="charts" onclick="anTab('charts')">Gráficas</button>
        <button role="tab" class="an-tab" aria-selected="false" data-tab="eps" onclick="anTab('eps')">Picos anteriores</button>
      </div>
      <div class="an-body" id="an-body"><div class="an-skel"></div><div class="an-skel"></div><div class="an-skel short"></div></div>
    </div>`;
  ov.addEventListener('click', e => { if (e.target === ov) closeAnalysis(); });
  document.body.appendChild(ov);
  document.body.classList.add('no-scroll');
  ov.querySelector('.an-close').focus();
  loadAnalysis(oppId, cap);
}

function closeAnalysis() {
  _anCharts.forEach(c => c.destroy());
  _anCharts = [];
  const ov = document.getElementById('an-overlay');
  if (ov) {
    ov.remove();
    document.body.classList.remove('no-scroll');
    if (_anLastFocus && _anLastFocus.focus) _anLastFocus.focus();
  }
}

document.addEventListener('keydown', e => { if (e.key === 'Escape' && document.getElementById('an-overlay')) closeAnalysis(); });

async function loadAnalysis(oppId, cap) {
  const body = document.getElementById('an-body');
  try {
    const res = await fetch(`/api/opportunities/${encodeURIComponent(oppId)}/analysis?capital=${cap}`);
    const data = await res.json();
    if (!data.ok) throw new Error(data.msg || 'sin resultado');
    _anData = data.analysis;
    anTab('sum');
  } catch (e) {
    if (body) body.innerHTML = `<div class="an-error" role="alert">No se pudo cargar el análisis: ${escapeHtml(e.message)}
      <button class="btn" onclick="loadAnalysis('${oppId}', ${cap})">Reintentar</button></div>`;
  }
}

function anTab(tab) {
  document.querySelectorAll('.an-tab').forEach(b => {
    const on = b.dataset.tab === tab;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  const body = document.getElementById('an-body');
  if (!body || !_anData) return;
  _anCharts.forEach(c => c.destroy());
  _anCharts = [];
  body.innerHTML = tab === 'charts' ? anChartsHtml(_anData) : tab === 'eps' ? anEpisodesHtml(_anData) : anSummaryHtml(_anData);
  if (tab === 'charts') drawAnalysisCharts(_anData);
}

function outcomeLine(o, what) {
  if (!o) return '';
  return `<div class="an-outcome">
    <div class="an-out-title">${what} <span class="an-n">(${o.n.toLocaleString('es-CO')} casos)</span></div>
    <div class="an-out-grid">
      <div><span class="label">Cumplió (APR ≥ 5 %)</span><span class="value">${pct0(o.reach5)}</span></div>
      <div><span class="label">Terminó con ganancia</span><span class="value">${pct0(o.win)}</span></div>
      <div><span class="label">APR neto mediano</span><span class="value ${o.med >= 0 ? 'green' : 'red'}">${fmtNum(o.med, 1)}%</span></div>
      <div><span class="label">Rango típico (p25–p75)</span><span class="value">${fmtNum(o.p25, 0)}…${fmtNum(o.p75, 0)}%</span></div>
      <div><span class="label">Duración mediana</span><span class="value">${fmtNum(o.hold_med, 1)} d</span></div>
    </div></div>`;
}

function anSummaryHtml(a) {
  const p = a.panel;
  const m = a.model || {};
  let gauge = '<div class="an-note">Sin tabla de analistas cargada: solo hay gráficas y rachas.</div>';
  if (p && p.consensus != null) {
    const pos = Math.max(0, Math.min(100, (p.consensus - 1) / 9 * 100));
    gauge = `<div class="an-gauge ${consClass(p.consensus)}">
      <div class="an-gauge-top"><span class="an-cons">${p.consensus.toFixed(1)}<small>/10</small></span><span class="an-cons-label">${escapeHtml(p.label || '')}</span></div>
      <div class="an-gauge-bar" role="img" aria-label="Consenso ${p.consensus.toFixed(1)} de 10"><span style="left:${pos}%"></span></div>
      <div class="an-gauge-scale"><span>1 Muy desfavorable</span><span>5.5 Neutral</span><span>10 Muy favorable</span></div>
    </div>`;
  }
  // Los que votan primero; los informativos no muestran voto (no separaron fuera de muestra).
  const rows = (p && p.analysts || []).slice().sort((a, b) => (b.votes - a.votes) || ((b.weight || 0) - (a.weight || 0))).map(x => {
    const vt = !x.votes ? ['', 'No vota', 'v-na'] : x.vote == null ? ['–', 'Sin dato', 'v-na'] : VOTE_TXT[String(x.vote)];
    const fmt = AN_FMT[x.feature];
    const val = x.value == null ? '—' : (fmt ? fmt(x.value) : fmtNum(x.value, 3));
    return `<tr class="${x.votes ? '' : 'an-info-row'}">
      <td><div class="an-a-name">${escapeHtml(x.label)}${x.votes ? '' : ' <span class="an-tag">informativo</span>'}</div><div class="an-a-why">${escapeHtml(x.why || '')}</div></td>
      <td class="num">${val}</td>
      <td><span class="an-vote ${vt[2]}"><span aria-hidden="true">${vt[0]}</span> ${vt[1]}</span></td></tr>`;
  }).join('');
  const range = m.p10 != null ? `${fmtNum(m.p10, 0)}…${fmtNum(m.p90, 0)}%` : '—';
  return `
    ${gauge}
    <div class="an-kpis">
      <div><span class="label">APR neto predicho</span><span class="value">${fmtNum(m.pred, 1)}%</span></div>
      <div><span class="label">Rango p10–p90</span><span class="value">${range}</span></div>
      <div><span class="label">Capital sugerido</span><span class="value">${a.capital_sugerido != null ? '$' + a.capital_sugerido + ' (×' + a.size_mult + ')' : '—'}</span></div>
    </div>
    ${p && p.calib ? outcomeLine(p.calib, `Con consenso ${p.calib.lo}–${Math.min(p.calib.hi, 10)} en el último año`) : ''}
    ${a.analog ? outcomeLine(a.analog, 'Casos parecidos (predicción y venue similares)') : ''}
    ${rows ? `<h3 class="an-h3">Panel de analistas</h3>
    <table class="an-table"><thead><tr><th>Analista</th><th>Valor</th><th>Voto</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="an-note">Solo votan los analistas que, fuera de muestra, separaron el APR realizado de forma consistente; los "informativos" se muestran como contexto. Las frecuencias son históricas, no garantía. El orden de la lista sigue siendo el del modelo.</div>` : ''}`;
}

function anChartsHtml(a) {
  const box = (id, title, note) => `<section class="an-chart"><h3 class="an-h3">${title}</h3><div class="an-chart-wrap"><canvas id="${id}" aria-label="${title}" role="img"></canvas></div>${note ? `<div class="an-note">${note}</div>` : ''}</section>`;
  const v = a.values || {};
  let out = '';
  out += a.funding ? box('anc-fr', 'Funding liquidado (APR por pago)', `Línea punteada = tasa base ${a.funding.base_apr}% APR. Pagos cada ${a.funding.interval_hours} h. Eje recortado a los valores típicos: los pagos extremos se ven completos en el tooltip.`) : '<div class="an-note">Sin historial de funding.</div>';
  out += a.price ? box('anc-px', `Precio perp vs spot ${a.price.spot_source === 'alpha' ? '(on-chain)' : ''} y basis`, `Basis media 24 h: ${v.basis_24h == null ? '—' : v.basis_24h.toFixed(3) + '%'} · Positivo = el perp cotiza con prima sobre el spot.`) : '';
  out += a.market ? box('anc-oi', 'Interés abierto y top traders long/short', `OI: ${v.log_oi_usd == null ? '—' : '$' + fmtUsdShort(Math.pow(10, v.log_oi_usd))} · cambio 24 h ${v.oi_chg_24h_pct == null ? '—' : v.oi_chg_24h_pct.toFixed(1) + '%'} · top L/S ${v.top_ls_24h == null ? '—' : v.top_ls_24h.toFixed(2)}`) : '';
  out += a.model_history && a.model_history.some(h => h.pred != null) ? box('anc-mh', 'APR predicho por el modelo en los últimos scans', '') : '';
  return out;
}

function anChartBase(extraScales) {
  return {
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: 'index', intersect: false },
    plugins: { legend: { labels: { color: '#aaa', font: { size: 10 }, boxWidth: 10 } },
      tooltip: { callbacks: { title: items => items.length ? new Date(items[0].parsed.x).toLocaleString('es-CO') : '' } } },
    scales: {
      x: { type: 'linear', ticks: { color: '#888', font: { size: 9 }, maxTicksLimit: 6, callback: v => fmtDate(v) }, grid: { color: '#1a1d2344' } },
      y: { ticks: { color: '#888', font: { size: 9 } }, grid: { color: '#1a1d2344' } },
      ...(extraScales || {}),
    },
  };
}

function drawAnalysisCharts(a) {
  if (typeof Chart === 'undefined') return;
  const pts = (xs, ys) => xs.map((x, k) => ({ x, y: ys[k] })).filter(p => p.y != null);
  if (a.funding && document.getElementById('anc-fr')) {
    const f = a.funding;
    const data = pts(f.ts, f.apr);
    // Eje recortado a p2–p98: un pago extremo aplastaba el resto (el tooltip muestra el valor real).
    const sv = data.map(p => p.y).sort((x, y) => x - y);
    const q = k => sv.length ? sv[Math.min(sv.length - 1, Math.max(0, Math.floor(k * (sv.length - 1))))] : 0;
    const yMin = Math.min(q(0.02), 0) * 1.2 - 1, yMax = Math.max(q(0.98), f.base_apr) * 1.2 + 1;
    _anCharts.push(new Chart(document.getElementById('anc-fr'), {
      type: 'bar',
      data: { datasets: [
        { label: 'APR del pago', data, backgroundColor: data.map(p => p.y >= 0 ? '#22c55eaa' : '#ef4444aa'), barThickness: 'flex', maxBarThickness: 4 },
        { type: 'line', label: 'Base', data: [{ x: f.ts[0], y: f.base_apr }, { x: f.ts[f.ts.length - 1], y: f.base_apr }], borderColor: '#888', borderDash: [4, 4], pointRadius: 0, borderWidth: 1 },
      ] },
      options: anChartBase({ y: { min: yMin, max: yMax, ticks: { color: '#888', font: { size: 9 }, callback: v => Math.round(v) + '%' }, grid: { color: '#1a1d2344' } } }),
    }));
  }
  if (a.price && document.getElementById('anc-px')) {
    const p = a.price;
    _anCharts.push(new Chart(document.getElementById('anc-px'), {
      type: 'line',
      data: { datasets: [
        { label: 'Perp', data: pts(p.ts, p.perp), borderColor: '#3b82f6', pointRadius: 0, borderWidth: 1.2, yAxisID: 'y' },
        { label: 'Spot', data: pts(p.ts, p.spot), borderColor: '#f59e0b', pointRadius: 0, borderWidth: 1.6, borderDash: [4, 3], yAxisID: 'y', order: 0 },
        { label: 'Basis %', data: pts(p.ts, p.basis), borderColor: '#a855f7', backgroundColor: '#a855f722', fill: 'origin', pointRadius: 0, borderWidth: 1, yAxisID: 'y2' },
      ] },
      options: anChartBase({ y2: { position: 'right', ticks: { color: '#a855f7', font: { size: 9 }, callback: v => v + '%' }, grid: { display: false } } }),
    }));
  }
  if (a.market && document.getElementById('anc-oi')) {
    const m = a.market;
    _anCharts.push(new Chart(document.getElementById('anc-oi'), {
      type: 'line',
      data: { datasets: [
        { label: 'OI USD', data: pts(m.ts, m.oi_usd), borderColor: '#06b6d4', backgroundColor: '#06b6d422', fill: 'origin', pointRadius: 0, borderWidth: 1.2, yAxisID: 'y' },
        { label: 'Top L/S', data: pts(m.ts, m.top_ls), borderColor: '#f59e0b', pointRadius: 0, borderWidth: 1.2, yAxisID: 'y2' },
      ] },
      options: anChartBase({
        y: { ticks: { color: '#888', font: { size: 9 }, callback: v => '$' + fmtUsdShort(v) }, grid: { color: '#1a1d2344' } },
        y2: { position: 'right', ticks: { color: '#f59e0b', font: { size: 9 } }, grid: { display: false } },
      }),
    }));
  }
  if (a.model_history && document.getElementById('anc-mh')) {
    const h = a.model_history.filter(x => x.pred != null);
    _anCharts.push(new Chart(document.getElementById('anc-mh'), {
      type: 'line',
      data: { datasets: [{ label: 'APR neto predicho', data: h.map(x => ({ x: x.ts, y: x.pred })), borderColor: '#22c55e', pointRadius: 2, borderWidth: 1.2 }] },
      options: anChartBase({ y: { ticks: { color: '#888', font: { size: 9 }, callback: v => v + '%' }, grid: { color: '#1a1d2344' } } }),
    }));
  }
}

function anEpisodesHtml(a) {
  const e = a.episodes || {};
  const list = (e.list || []).slice().reverse();
  const rows = list.map(x => `<tr><td>${fmtDate(x.start_ts)}</td><td class="num">${x.days.toFixed(1)} d</td>
    <td class="num ${x.apr >= 0 ? 'green' : 'red'}">${x.apr.toFixed(1)}%</td><td>${x.ended ? 'Terminó (2 pagos ≤ 0)' : 'En curso'}</td></tr>`).join('');
  return `
    <div class="an-kpis">
      <div><span class="label">Duración mediana (120 d)</span><span class="value">${e.ep_med_days == null ? '—' : e.ep_med_days.toFixed(1) + ' d'}</span></div>
      <div><span class="label">Rachas terminadas (120 d)</span><span class="value">${e.ep_count ?? '—'}</span></div>
      <div><span class="label">Edad de la racha actual</span><span class="value">${e.ep_age_days == null ? '—' : e.ep_age_days.toFixed(1) + ' d'}</span></div>
      <div><span class="label">APR mediano por racha</span><span class="value">${e.apr_med == null ? '—' : e.apr_med.toFixed(1) + '%'}</span></div>
    </div>
    <div class="an-note">Racha = desde que la tasa supera la base hasta dos pagos seguidos ≤ 0 (la salida que usa el modelo; basyo sugiere cerrar al tercer settlement sin cobrar). Si la racha actual ya supera la duración típica, el riesgo de que se apague pronto es mayor.</div>
    ${rows ? `<table class="an-table"><thead><tr><th>Inicio</th><th>Duración</th><th>APR medio</th><th>Estado</th></tr></thead><tbody>${rows}</tbody></table>` : '<div class="an-note">Sin rachas en el último año.</div>'}`;
}

function renderOpps(data) {
  const rawOpps = data.opportunities || [];
  const opps = sortAndFilter(rawOpps);
  const el = document.getElementById('opp-list-cex');
  document.getElementById('opp-count').textContent =
    `${opps.length} / ${data.total_unfiltered || 0}`;

  if (!opps.length) {
    el.innerHTML = `<div class="empty-state">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M3 3v18h18"/><path d="M7 16l4-4 3 3 4-5"/></svg>
      <div class="empty-title">Sin oportunidades</div>
      <div class="empty-sub">Esperando escaneo de exchanges...</div>
    </div>`;
    return;
  }

  el.innerHTML = opps.map((o, i) => {
    const mode = o.mode === 'spot_perp' ? 'Spot-Perp' : 'Cross-Ex';
    const isCross = o.mode === 'cross_exchange';
    const exchange = !isCross ? o.exchange :
      `${o.long_exchange}/${o.short_exchange}`;
    const grade = o.stability_grade || gradeFromNetApr(o.model_prediction != null ? o.model_prediction : o.apr);
    const fr = !isCross ? o.funding_rate : o.rate_differential;
    const frPct = (fr * 100).toFixed(4);
    const days = o.estimated_hold_days || '?';
    // Net APR predicho por el modelo ML — número principal y discriminante.
    // Fallback al APR estimado si el modelo no predijo (model_prediction null).
    const netApr = o.model_prediction != null ? o.model_prediction : o.apr;
    // Ganancia neta esperada en 14 d por cada $1.000 de CAPITAL al leverage
    // recomendado. El APR del modelo es sobre el nocional perp; con leverage L el
    // nocional es C·L/(L+1). Recomendado por backtest con seguros
    // (reports/leverage_study_20261025_*.md): Alpha 2x, spot CEX 3x.
    const levRec = o.spot_venue === 'bsc' ? 1 : 3;
    const gain14 = o.model_prediction != null ? (o.model_prediction / 100) * 1000 * levRec / (levRec + 1) * 14 / 365 : null;
    // Confianza (analysis/ml_confidence): P(APR neto realizado ≥ 5 %) del tier y rango p10–p90.
    const g14 = apr => (apr / 100) * 1000 * levRec / (levRec + 1) * 14 / 365;
    const hasConf = o.confidence != null;
    const consChip = o.consensus != null
      ? `<span class="conf-chip ${o.consensus >= 6 ? 'conf-high' : o.consensus > 5 ? 'conf-mid' : 'conf-neg'}" title="Consenso del panel de analistas: ${o.consensus_label} (${o.consensus_votes} votos favorables). En el último año, los casos con este consenso tuvieron un APR neto mediano de ${o.consensus_med_apr}%. Detalle en Análisis.">Consenso ${o.consensus.toFixed(1)}</span>`
      : '';
    const confChip = consChip || (hasConf
      ? `<span class="conf-chip ${o.confidence_tier === 'alta' ? 'conf-high' : 'conf-low'}" title="Confianza ${o.confidence_tier}: en el backtest, ${Math.round(o.confidence * 100)} % de las entradas de este tier rindieron ≥ 5 % APR neto. Capital sugerido ×${o.size_mult}">Conf. ${o.confidence_tier} · ${Math.round(o.confidence * 100)}%</span>`
      : '');
    // Riesgo de desplome (analysis/tail_risk): solo Alpha; ordena por el APR ya descontado.
    const riskChip = o.net_apr_risk != null
      ? `<span class="conf-chip ${o.net_apr_risk > 0 ? 'conf-high' : 'conf-neg'}" title="Probabilidad de una caída ≥ 30 % en 4 h durante los próximos 7 días: ${(o.crash_prob * 100).toFixed(1)} %. Si pasa, Binance puede cerrar el short y dejar el spot sin cobertura. APR neto tras descontar esa pérdida esperada: ${o.net_apr_risk.toFixed(1)} %. El orden usa este valor.">Desplome ${(o.crash_prob * 100).toFixed(0)}% · ${o.net_apr_risk.toFixed(0)}% neto</span>`
      : o.risk_missing ? '<span class="conf-chip conf-low" title="No se pudieron leer las velas para medir el riesgo de desplome: el APR no está descontado.">Riesgo sin medir</span>' : '';
    const rangeTip = 'Rango probable (p10–p90) del APR neto realizado. La tasa suele caer a la mitad tras entrar.';

    const isExc = o.is_exceptional;
    const excReasons = (o.exceptional_reasons || []).join(' · ');
    const excBadge = isExc ? `<span class="ind-badge ind-exceptional" title="${excReasons}">⭐ EXCEPCIONAL</span>` : '';

    return `
    <div class="opp-card${grade === 'A' ? ' grade-a' : ''}${isExc ? ' exceptional' : ''}">
      <div class="opp-header">
        <div class="opp-header-left">
          <span class="opp-symbol">${o.symbol}</span>
          <span class="opp-mode">${mode}</span>
          <span class="opp-exchange">${exchange}</span>
          ${excBadge}
        </div>
        <div class="opp-header-right">
          <span class="opp-badge ${grade}">${grade}</span>
          <span class="opp-score" title="${o.model_prediction != null ? 'APR neto esperado (modelo ML, descuenta fees)' : 'APR bruto (el modelo no predijo)'}">${netApr.toFixed(1)}%</span>
          ${confChip}
          ${riskChip}
        </div>
      </div>

      <div class="opp-stats">
        <div class="opp-stat" title="Ganancia neta esperada en 14 días por $1.000 de capital a ${levRec}x (modelo, descuenta fees)${hasConf ? '. Rango p10–p90: $' + g14(o.apr_p10).toFixed(2) + ' … $' + g14(o.apr_p90).toFixed(2) : ''}"><span class="label">Neto 14d 1K ${levRec}x</span><span class="value ${gain14 == null ? '' : (gain14 >= 0 ? 'green' : 'red')}">${gain14 == null ? '—' : '$' + gain14.toFixed(2)}</span></div>
        ${hasConf ? `<div class="opp-stat" title="${rangeTip}"><span class="label">Rango APR</span><span class="value">${o.apr_p10.toFixed(0)}…${o.apr_p90.toFixed(0)}%</span></div>` : ''}
        <div class="opp-stat"><span class="label">FR</span><span class="value green">${frPct}%</span></div>
        <div class="opp-stat" title="APR bruto de la tasa vigente. No es lo esperado: la tasa suele caer a la mitad tras entrar."><span class="label">APR</span><span class="value green${o.apr > 50 ? ' glow-green' : ''}">${o.apr?.toFixed(1)}%</span></div>
        <div class="opp-stat"><span class="label">3d Acum</span><span class="value">${o.accumulated_3d_pct?.toFixed(3)}%</span></div>
        <div class="opp-stat"><span class="label">$/dia 1K</span><span class="value blue">$${o.daily_income_per_1000?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Neto 3d</span><span class="value blue">$${o.net_3d_revenue_per_1000?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Fees</span><span class="value">$${o.fees_total?.toFixed(2) || o.total_fees?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Break-even</span><span class="value">${o.break_even_hours?.toFixed(1)}h</span></div>
        <div class="opp-stat"><span class="label">Hold</span><span class="value">${days}d</span></div>
      </div>

      <div class="opp-meta">
        Vol $${fmtVol(o.volume_24h)}
        ${isCross
          ? ` · L:${o.long_rate ? (o.long_rate*100).toFixed(4)+'%' : '?'} (${o.long_interval_hours||'?'}h) · S:${o.short_rate ? (o.short_rate*100).toFixed(4)+'%' : '?'} (${o.short_interval_hours||'?'}h)`
          : ` · ${o.interval_hours || '?'}h`}
        ${o.mins_to_next > 0 ? ` · ${Math.round(o.mins_to_next)}min` : ''}
      </div>

      <div class="opp-actions">
        <label class="inp-label">Capital<input type="number" id="cap-${i}" placeholder="USD" class="inp-sm" style="width:70px"></label>
        <label class="inp-label">Apal.<input type="number" id="lev-${i}" placeholder="1x" value="${levRec}" min="1" max="3" class="inp-sm" style="width:40px" title="Recomendado ${levRec}x (backtest con seguros); máximo 3x"></label>
        <button class="btn btn-calc" onclick="calcEst('${o._id}',${i})">Calc</button>
        <button class="btn btn-enter" onclick="enterPosition('${o._id}',${i})">Entrar</button>
        ${execButton(o, i)}
      </div>
      <div class="opp-est" id="est-${i}"></div>
      ${!isCross && String(o.exchange).toLowerCase() === 'binance' ? `<button class="btn-analysis" onclick="openAnalysis('${o._id}',${i})">${AN_ICON}<span>Análisis: gráficas y analistas</span></button>` : ''}
      <div class="opp-ai${_oppAiData[o._id] ? ' open' : ''}" id="ai-${i}">${oppAiHtml(o._id, i)}</div>
    </div>`;
  }).join('');

  // Cache opp metadata for the auto-execution confirm modal.
  opps.forEach(o => {
    _oppMeta[o._id] = {
      symbol: o.symbol, mode: o.mode, exchange: o.exchange,
      long_exchange: o.long_exchange, short_exchange: o.short_exchange,
      has_spot: o.has_spot, spot_venue: o.spot_venue,
      confidence: o.confidence, confidence_tier: o.confidence_tier, size_mult: o.size_mult,
      crash_prob: o.crash_prob, net_apr_risk: o.net_apr_risk, risk_missing: o.risk_missing,
      consensus: o.consensus, consensus_label: o.consensus_label,
    };
  });

  // Restore cached calculation results and input values
  opps.forEach((o, i) => {
    const cached = calcCache[o._id];
    if (cached) {
      const estEl = document.getElementById('est-' + i);
      if (estEl) estEl.innerHTML = cached.html;
      const capEl = document.getElementById('cap-' + i);
      if (capEl) capEl.value = cached.capVal;
      const levEl = document.getElementById('lev-' + i);
      if (levEl && cached.levVal) levEl.value = cached.levVal;
    }
  });
}

// ── DeFi Opportunities ────────────────────────────────────────
async function loadDefiOpps() {
  const el = document.getElementById('opp-list-defi');
  if (!el.children.length || el.querySelector('.skeleton-card')) showSkeletons(el);
  try {
    const res = await fetch('/api/defi_opportunities');
    const data = await res.json();
    _lastDefiData = data;
    const h = oppHash(data);
    if (h !== _lastDefiHash || el.querySelector('.skeleton-card')) {
      _lastDefiHash = h;
      renderDefiOpps(data);
    }
    updateStatus(data);
    setScanUI(!!data.scanning);
  } catch (e) {
    console.error('loadDefiOpps error:', e);
  }
}

function renderDefiOpps(data) {
  const rawOpps = data.opportunities || [];
  const opps = sortAndFilter(rawOpps);
  const el = document.getElementById('opp-list-defi');
  document.getElementById('opp-count').textContent =
    `${opps.length} DeFi / ${data.total_unfiltered || 0}`;

  if (!opps.length) {
    el.innerHTML = `<div class="empty-state">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M3 3v18h18"/><path d="M7 16l4-4 3 3 4-5"/></svg>
      <div class="empty-title">Sin oportunidades DeFi</div>
      <div class="empty-sub">Esperando escaneo de protocolos...</div>
    </div>`;
    return;
  }

  const base = 1000;
  el.innerHTML = opps.map((o, i) => {
    const idx = base + i;
    const grade = o.stability_grade || gradeFromNetApr(o.model_prediction != null ? o.model_prediction : o.apr);
    const fr = o.rate_differential || 0;
    const frPct = (fr * 100).toFixed(4);

    const defiExs = ['Hyperliquid','GMX','Aster','Lighter','Extended'];
    const le = o.long_exchange || '';
    const se = o.short_exchange || '';
    const isMixed = (defiExs.includes(le)) !== (defiExs.includes(se));
    const modeLabel = isMixed ? 'CEX+DeFi' : 'DeFi';
    const borderColor = isMixed ? 'var(--orange)' : 'var(--purple)';

    const netApr = o.model_prediction != null ? o.model_prediction : o.apr;

    return `
    <div class="opp-card" style="border-left:3px solid ${borderColor}">
      <div class="opp-header">
        <div class="opp-header-left">
          <span class="opp-symbol">${o.symbol}</span>
          <span class="opp-mode">${modeLabel}</span>
          <span class="opp-exchange">${le}/${se}</span>
        </div>
        <div class="opp-header-right">
          <span class="opp-badge ${grade}">${grade}</span>
          <span class="opp-score" title="Net APR predicho (modelo ML)">${netApr.toFixed(1)}%</span>
        </div>
      </div>

      <div class="opp-stats">
        <div class="opp-stat"><span class="label">Diff</span><span class="value green">${frPct}%</span></div>
        <div class="opp-stat"><span class="label">APR</span><span class="value green">${o.apr?.toFixed(1)}%</span></div>
        <div class="opp-stat"><span class="label">3d Acum</span><span class="value">${o.accumulated_3d_pct?.toFixed(3)}%</span></div>
        <div class="opp-stat"><span class="label">$/dia 1K</span><span class="value blue">$${o.daily_income_per_1000?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Neto 3d</span><span class="value blue">$${o.net_3d_revenue_per_1000?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Fees</span><span class="value">$${(o.fees_total || o.total_fees)?.toFixed(2)}</span></div>
        <div class="opp-stat"><span class="label">Break-even</span><span class="value">${o.break_even_hours?.toFixed(1)}h</span></div>
      </div>

      <div class="opp-meta">
        L:${le} ${o.long_rate ? (o.long_rate*100).toFixed(4)+'%' : '?'} (${o.long_interval_hours||'?'}h) ·
        S:${se} ${o.short_rate ? (o.short_rate*100).toFixed(4)+'%' : '?'} (${o.short_interval_hours||'?'}h)
        ${o.mins_to_next > 0 ? ` · ${Math.round(o.mins_to_next)}min` : ''}
      </div>

      <div class="opp-actions">
        <label class="inp-label">Capital<input type="number" id="cap-${idx}" placeholder="USD" class="inp-sm" style="width:70px"></label>
        <label class="inp-label">Apal.<input type="number" id="lev-${idx}" placeholder="1x" value="1" min="1" max="50" class="inp-sm" style="width:40px"></label>
        <button class="btn btn-calc" onclick="calcEst('${o._id}',${idx})">Calc</button>
        <button class="btn btn-enter" onclick="enterPosition('${o._id}',${idx})">Entrar</button>
      </div>
      <div class="opp-est" id="est-${idx}"></div>
    </div>`;
  }).join('');

  opps.forEach((o, i) => {
    const idx = base + i;
    const cached = calcCache[o._id];
    if (cached) {
      const estEl = document.getElementById('est-' + idx);
      if (estEl) estEl.innerHTML = cached.html;
      const capEl = document.getElementById('cap-' + idx);
      if (capEl) capEl.value = cached.capVal;
      const levEl = document.getElementById('lev-' + idx);
      if (levEl && cached.levVal > 1) levEl.value = cached.levVal;
    }
  });
}

// Fallback de grade cuando el backend no envía stability_grade (datos viejos).
// Mismos umbrales de Net APR que analysis/scoring.grade_from_net_apr (40/20/8).
function gradeFromNetApr(v) {
  if (v == null) return 'D';
  if (v >= 40) return 'A';
  if (v >= 20) return 'B';
  if (v >= 8) return 'C';
  return 'D';
}

function fmtVol(v) {
  if (!v) return '?';
  if (v >= 1e9) return (v / 1e9).toFixed(1) + 'B';
  if (v >= 1e6) return (v / 1e6).toFixed(1) + 'M';
  if (v >= 1e3) return (v / 1e3).toFixed(0) + 'K';
  return v.toFixed(0);
}

function renderEntryStrategy(es) {
  if (!es) return '';
  const slipColor = es.slippage_pct > 0.3 ? '#ef4444' : es.slippage_pct > 0.15 ? '#f59e0b' : '#22c55e';
  const srcBadge = es.slippage_source === 'orderbook'
    ? '<span class="es-badge es-live">LIVE</span>'
    : '<span class="es-badge es-est">EST</span>';
  const impactColor = es.book_impact_level === 'high' ? '#ef4444' : es.book_impact_level === 'medium' ? '#f59e0b' : '#22c55e';
  const impactLabel = es.book_impact_level === 'high' ? 'ALTO' : es.book_impact_level === 'medium' ? 'MED' : 'BAJO';
  const winColor = es.window_status === 'green' ? '#22c55e' : es.window_status === 'yellow' ? '#f59e0b' : '#ef4444';
  const winLabel = es.window_status === 'green' ? 'OK' : es.window_status === 'yellow' ? 'PRONTO' : 'URGENTE';
  const winTime = es.mins_to_next > 90 ? `${Math.round(es.mins_to_next / 60)}h` : `${Math.round(es.mins_to_next)}m`;
  let basisTile = '';
  if (es.basis_pct !== null && es.basis_pct !== undefined) {
    const sign = es.basis_pct >= 0 ? '+' : '';
    const basisColor = Math.abs(es.basis_pct) > 0.3 ? '#f59e0b' : '#888';
    basisTile = `<div class="es-tile"><span class="es-label">Basis</span><span class="es-val" style="color:${basisColor}">${sign}${es.basis_pct.toFixed(3)}%</span></div>`;
  }
  return `<div class="entry-strategy">
    <div class="es-grid">
      <div class="es-tile"><span class="es-label">Slippage</span><span class="es-val" style="color:${slipColor}">${es.slippage_pct.toFixed(3)}% ${srcBadge}</span></div>
      <div class="es-tile"><span class="es-label">Impacto libro</span><span class="es-val"><span style="color:${impactColor}">${impactLabel}</span>&nbsp;${es.book_impact_pct.toFixed(3)}%</span></div>
      <div class="es-tile"><span class="es-label">Ventana</span><span class="es-val"><span style="color:${winColor}">${winLabel}</span>&nbsp;${winTime}</span></div>
      ${basisTile}
    </div>
    <div class="es-reco">${es.recommendation}</div>
  </div>`;
}

async function calcEst(oppId, idx) {
  const cap = parseFloat(document.getElementById('cap-' + idx).value);
  const lev = parseInt(document.getElementById('lev-' + idx).value) || 1;
  if (!cap || cap <= 0) { showToast('Ingresa capital', 'warning'); return; }

  const el = document.getElementById('est-' + idx);
  el.textContent = 'Calculando...';

  try {
    const res = await fetch('/api/calculate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ opportunity_id: oppId, capital: cap, leverage: lev }),
    });
    const data = await res.json();
    if (data.ok) {
      const e = data.estimate;
      let sizingHtml = '';
      if (e.mode === 'spot_perp' && lev > 1) {
        sizingHtml = `<div style="margin:4px 0;padding:5px 8px;background:var(--line);border-radius:6px;font-size:12px;color:var(--ink-2)">
          Spot: <b style="color:var(--blue)">$${e.spot_size?.toFixed(2)}</b> · Margen futures: <b style="color:var(--orange)">$${e.fut_margin?.toFixed(2)}</b> · Exposicion: <b style="color:var(--ink)">$${e.exposure?.toFixed(2)}</b> (${lev}x)
        </div>`;
      } else if (e.mode === 'spot_perp') {
        sizingHtml = `<div style="margin:4px 0;padding:5px 8px;background:var(--line);border-radius:6px;font-size:12px;color:var(--ink-2)">
          Spot: <b style="color:var(--blue)">$${e.spot_size?.toFixed(2)}</b> · Short futures: <b style="color:var(--orange)">$${e.fut_margin?.toFixed(2)}</b>
        </div>`;
      } else if (e.mode === 'cross_exchange') {
        sizingHtml = `<div style="margin:4px 0;padding:5px 8px;background:var(--line);border-radius:6px;font-size:12px;color:var(--ink-2)">
          Margen/lado: <b style="color:var(--orange)">$${e.margin_per_side?.toFixed(2)}</b> · Exposicion/lado: <b style="color:var(--ink)">$${e.exposure_per_side?.toFixed(2)}</b>${lev > 1 ? ` (${lev}x)` : ''}
        </div>`;
      }

      let html = `
        ${sizingHtml}
        <div style="margin:4px 0">
          <span style="color:var(--green)">$${e.daily_income.toFixed(2)}/dia</span> |
          <span style="color:var(--green)">$${e.income_3day.toFixed(2)}/3d</span> |
          Neto: <span style="color:var(--ink)">$${e.net_3day.toFixed(2)}</span> |
          Fees: $${e.fees_total.toFixed(2)} |
          BE: ${e.break_even_hours.toFixed(1)}h
        </div>`;

      html += renderEntryStrategy(e.entry_strategy);

      if (e.sl_tp) {
        const s = e.sl_tp;
        const p = (v) => v != null ? v.toFixed(4) : '?';
        if (s.mode === 'spot_perp') {
          // Spot-perp: cuando precio sube al SL del short, cierras ambos
          // SL en Perp (pierdes en short) + TP en Spot (vendes con ganancia)
          // Ambos al MISMO precio (arriba de entrada)
          html += `
          <div style="margin-top:6px;padding:6px 8px;background:var(--line);border-radius:6px;font-size:12px">
            <div style="color:var(--ink-2);margin-bottom:4px">Hedge Spot+Perp (entrada: $${p(s.entry_price)})</div>
            <div style="margin-bottom:2px">
              <span style="color:var(--red)">SL Perp (short): $${p(s.perp_sl_price)} (+${s.perp_sl_pct}%)</span>
            </div>
            <div style="margin-bottom:2px">
              <span style="color:var(--green)">TP Spot (vender): $${p(s.spot_tp_price)} (+${s.spot_tp_pct}%)</span>
            </div>
            <div style="color:var(--ink-3);margin-top:2px">
              Liq perp: $${p(s.perp_liq_price)} (+${s.liq_dist_pct}%) |
              <span style="color:var(--ink-2)">Cierre: ambos al mismo precio</span>
            </div>
          </div>`;
        } else if (s.mode === 'cross_exchange') {
          // Cross-exchange: TP de un lado = SL del otro (cierre conjunto)
          html += `
          <div style="margin-top:6px;padding:6px 8px;background:var(--line);border-radius:6px;font-size:12px">
            <div style="color:var(--ink-2);margin-bottom:4px">Cross-Exchange (liq dist: ${s.liq_dist_pct}%)</div>
            <div style="margin-bottom:3px"><b>LONG</b> (entrada: $${p(s.long_entry)}):
              <br><span style="color:var(--red)">&nbsp;SL: $${p(s.long_sl_price)} (-${s.long_sl_pct}%)</span> &nbsp;
              <span style="color:var(--green)">TP: $${p(s.long_tp_price)} (+${s.long_tp_pct}%)</span>
              <span style="color:var(--ink-3)"> | Liq: $${p(s.long_liq_price)}</span>
            </div>
            <div style="margin-bottom:3px"><b>SHORT</b> (entrada: $${p(s.short_entry)}):
              <br><span style="color:var(--red)">&nbsp;SL: $${p(s.short_sl_price)} (+${s.short_sl_pct}%)</span> &nbsp;
              <span style="color:var(--green)">TP: $${p(s.short_tp_price)} (-${s.short_tp_pct}%)</span>
              <span style="color:var(--ink-3)"> | Liq: $${p(s.short_liq_price)}</span>
            </div>
            <div style="color:var(--ink-2);margin-top:2px;font-size:12px">
              TP Long = SL Short (precio sube) | TP Short = SL Long (precio baja)
            </div>
          </div>`;
        }
      }

      el.innerHTML = html;
      calcCache[oppId] = { html, capVal: cap, levVal: lev };
    } else {
      el.textContent = data.msg;
      el.style.color = '#ef4444';
    }
  } catch (e) {
    el.textContent = 'Error';
  }
}

async function enterPosition(oppId, idx) {
  const cap = parseFloat(document.getElementById('cap-' + idx).value);
  const lev = parseInt(document.getElementById('lev-' + idx).value) || 1;
  if (!cap || cap <= 0) { showToast('Ingresa capital primero', 'warning'); return; }
  if (!await showConfirm(`Abrir posicion con $${cap} x${lev}?`)) return;

  try {
    const res = await fetch('/api/open_position', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ opportunity_id: oppId, capital: cap, leverage: lev }),
    });
    const data = await res.json();
    if (data.ok) {
      showStepsModal(data);
      loadCurrentOpps();
    } else {
      showToast(data.msg, 'error');
    }
  } catch (e) {
    showToast('Error al abrir posicion', 'error');
  }
}

function showStepsModal(data) {
  document.getElementById('modal-title').textContent =
    `Posicion abierta: ${data.position.symbol}`;
  const steps = (data.steps || []).map(s => `<div class="step">${s}</div>`).join('');
  document.getElementById('modal-body').innerHTML = `
    ${steps}
    ${renderEntryStrategy(data.entry_strategy)}
    <div class="est-summary">
      <div class="est-row"><span>Ganancia diaria estimada</span><span class="est-val">$${data.estimated_daily?.toFixed(2)}</span></div>
      <div class="est-row"><span>Ganancia 3 dias</span><span class="est-val">$${data.estimated_3day?.toFixed(2)}</span></div>
      <div class="est-row"><span>Fees (entrada+salida)</span><span>$${data.fees_total?.toFixed(2)}</span></div>
      <div class="est-row"><span>Break-even</span><span>${data.break_even_hours?.toFixed(1)}h</span></div>
    </div>
    <p style="font-size:12px;color:var(--orange);margin-top:8px">
      Ejecuta estos pasos manualmente en el exchange. El bot monitoreara los pagos automaticamente.
    </p>`;
  document.getElementById('modal').classList.add('open');
}

function closeModal() {
  document.getElementById('modal').classList.remove('open');
}

// ── Auto-execution (real orders via API keys) ─────────────────
function posIsCex(p) {
  const legs = p.mode === 'cross_exchange'
    ? [p.long_exchange, p.short_exchange] : [p.exchange];
  return legs.every(e => CEX_EXCHANGES.includes((e || '').toLowerCase()));
}

function posIsAutoClosable(p) {
  return posIsCex(p) && (p.source === 'auto' || p.source === 'imported');
}

function execEligibility(meta) {
  // meta: {mode, exchange, long_exchange, short_exchange, has_spot}
  const isCross = meta.mode === 'cross_exchange';
  const legs = isCross ? [meta.long_exchange, meta.short_exchange] : [meta.exchange];
  if (meta.mode === 'defi' || !legs.every(e => CEX_EXCHANGES.includes((e || '').toLowerCase()))) {
    return { ok: false, tip: 'Solo CEX (DeFi → flujo manual)' };
  }
  if (_cexKeysLoaded) {
    const missing = legs.filter(e => !_cexKeys.has((e || '').toLowerCase()));
    if (missing.length) {
      return { ok: false, tip: `Configura las API keys de ${missing.join(', ')} en la pestaña Cuenta` };
    }
  }
  if (!isCross && meta.has_spot === false) {
    // El scan solo lista pares sin spot CEX cuando el on-chain está activo y el
    // token está en Alpha (spot_venue='bsc'); cualquier otro caso no es cubrible.
    if (meta.spot_venue === 'bsc') {
      return { ok: true, tip: 'Spot solo on-chain (Alpha BSC): requiere tu wallet BSC dedicada' };
    }
    return { ok: false, tip: 'Spot no operable por API (Onchain/Web3) → manual' };
  }
  return { ok: true, tip: 'Coloca las órdenes reales por API' };
}

function execButton(o, i) {
  const el = execEligibility({
    mode: o.mode, exchange: o.exchange,
    long_exchange: o.long_exchange, short_exchange: o.short_exchange,
    has_spot: o.has_spot, spot_venue: o.spot_venue,
  });
  const dis = el.ok ? '' : 'disabled';
  return `<button class="btn btn-exec" ${dis} title="${el.tip}" onclick="autoExecuteOpen('${o._id}',${i})" data-oid="${o._id}">Ejecutar</button>`;
}

async function autoExecuteOpen(oppId, idx) {
  // idx may be -1 (button built without index): resolve the input by data attr.
  const capEl = idx >= 0 ? document.getElementById('cap-' + idx)
    : document.querySelector(`[data-oid="${oppId}"]`)?.closest('.opp-actions')?.querySelector('input[id^="cap-"]');
  const levEl = idx >= 0 ? document.getElementById('lev-' + idx)
    : document.querySelector(`[data-oid="${oppId}"]`)?.closest('.opp-actions')?.querySelector('input[id^="lev-"]');
  const cap = parseFloat(capEl?.value);
  const lev = parseInt(levEl?.value) || 1;
  if (!cap || cap <= 0) { showToast('Ingresa capital primero', 'warning'); return; }

  const meta = { ..._oppMeta[oppId], capital: cap, leverage: lev };
  const ans = await showExecConfirm('open', meta);
  if (ans.choice === 'cancel') return;
  // On-chain siempre pasa por la simulación: muestra el costo ida y vuelta antes de confirmar.
  const previewFirst = ans.choice === 'dry' || meta.has_spot === false;
  await runExec('/api/execute_open',
    { opportunity_id: oppId, capital: cap, leverage: lev, dry_run: previewFirst, twap: ans.twap },
    previewFirst, 'open', `Apertura ${meta.symbol}`);
}

// Apertura parcial (falló un tramo o se canceló): suma a la misma posición con el mismo
// leverage. Siempre simula primero; el capital restante es editable.
async function autoExecuteTopup(posId) {
  const p = (_lastPosData?.positions || []).find(x => String(x.id) === String(posId)) || {};
  const raw = prompt(`Completar apertura de ${p.symbol} (x${p.leverage || 1}). Capital a sumar (USD):`,
                     String(p.topup_capital || ''));
  if (raw === null) return;
  const cap = parseFloat(raw);
  if (!cap || cap <= 0) { showToast('Capital inválido', 'warning'); return; }
  const meta = {
    symbol: p.symbol, mode: p.mode, exchange: p.exchange, spot_venue: p.spot_venue,
    has_spot: p.spot_venue === 'bsc' ? false : true, capital: cap, leverage: p.leverage || 1,
    topup: true,
  };
  const ans = await showExecConfirm('open', meta);
  if (ans.choice === 'cancel') return;
  const previewFirst = ans.choice === 'dry' || p.spot_venue === 'bsc';
  await runExec('/api/execute_open',
    { position_id: posId, capital: cap, leverage: meta.leverage, dry_run: previewFirst, twap: ans.twap },
    previewFirst, 'open', `Completar ${p.symbol}`);
}

async function autoExecuteClose(posId, symbol) {
  const p = (_lastPosData?.positions || []).find(x => String(x.id) === String(posId)) || {};
  const meta = {
    symbol, mode: p.mode, exchange: p.exchange, spot_venue: p.spot_venue,
    long_exchange: p.long_exchange, short_exchange: p.short_exchange, _close: true,
    spot_qty: p.spot_qty, perp_qty: p.perp_qty, early_close: earlyCloseWarning(p), pos_id: posId,
  };
  const ans = await showExecConfirm('close', meta);
  if (ans.choice === 'cancel') return;
  await runExec('/api/execute_close',
    { position_id: posId, dry_run: ans.choice === 'dry', twap: ans.twap },
    ans.choice === 'dry', 'close', `Cierre ${symbol}`);
}

// Cerrar antes de la regla de salida es la mayor fuente de pérdida (reports/profit_study_20261117.md:
// salir a los 3 d rinde +0.07 % por operación frente a +1.65 % manteniendo hasta la regla).
function earlyCloseWarning(p) {
  if (!p || p.mode === 'cross_exchange') return '';
  const rates = (p.payments || []).filter(x => !x.kind && x.rate != null).map(x => +x.rate);
  const ruleMet = rates.length >= 2 && rates.slice(-2).every(r => r <= 0) && (p.current_fr ?? 1) <= 0;
  if (ruleMet) return '';
  const days = (p.elapsed_h || 0) / 24;
  return `<strong>La regla de salida aún no se cumple</strong> (tres settlements seguidos sin cobrar). `
    + `Lleva ${days.toFixed(1)} días. En el estudio de 12 meses, salir a los 3 días dejó +0.07 % por operación `
    + `frente a +1.65 % manteniendo hasta la regla: el costo de entrar y salir se paga con días de funding. `
    + `Cierra antes solo por riesgo (seguros, token offline, liquidación).`;
}

// Resultado de precio de cerrar ahora frente a la entrada (analysis/exit_rule.py:close_now). Informativo.
async function loadClosePreview(posId, box) {
  let d = null;
  try { d = await (await fetch(`/api/close_preview/${posId}`)).json(); } catch (e) { /* sin aviso */ }
  if (!d || !d.ok) { box.textContent = `Resultado de precio: ${d?.msg || 'no disponible'}.`; return; }
  const usd = v => `${v >= 0 ? '+' : '−'}$${Math.abs(v).toFixed(2)}`;
  const good = d.price_usd >= 0;
  box.classList.toggle('exec-warn', !good);
  box.innerHTML = `Si cierras ahora, el precio te deja <strong>${usd(d.price_usd)}</strong> (spot ${usd(d.spot_usd)}, short ${usd(d.perp_usd)}`
    + `${d.realized_usd ? `, ya realizado ${usd(d.realized_usd)}` : ''}). `
    + (good ? 'La salida cubre la entrada.'
      : `Para no perder en precio, el basis de venta debe llegar a <strong>${d.basis_even.toFixed(2)} %</strong>; ahora está en ${d.basis_now.toFixed(2)} %.`)
    + ' No incluye el funding.';
}

function _fmtQty(v) { return v == null ? '—' : (+v).toPrecision(5); }

function showExecConfirm(kind, meta) {
  const isCross = meta.mode === 'cross_exchange';
  const sym = meta.symbol;
  const onchain = !isCross && meta.has_spot === false;
  const isBsc = !isCross && (onchain || meta.spot_venue === 'bsc');
  let legsHtml;
  if (kind === 'open') {
    legsHtml = isCross
      ? `<li><strong>Long PERP</strong> ${sym} en <strong>${meta.long_exchange}</strong> · límite</li>
         <li><strong>Short PERP</strong> ${sym} en <strong>${meta.short_exchange}</strong> · límite (90s; se igualan las piernas)</li>`
      : onchain
        ? `<li><strong>Compra SPOT on-chain</strong> ${sym} en <strong>BSC</strong> (tu wallet dedicada) · swap con slippage máx.</li>
           <li><strong>Short PERP</strong> ${sym} en <strong>${meta.exchange}</strong> · market por la cantidad recibida</li>`
        : `<li><strong>Long SPOT</strong> ${sym} en <strong>${meta.exchange}</strong> · maker post-only al mejor bid (re-precio), taker solo si el basis lo permite</li>
           <li><strong>Short PERP</strong> ${sym} en <strong>${meta.exchange}</strong> · market por cada fill del spot (siempre cubierto)</li>`;
  } else {
    legsHtml = isCross
      ? `<li>Cerrar <strong>Long</strong> en ${meta.long_exchange} y <strong>Short</strong> en ${meta.short_exchange} · market reduceOnly</li>`
      : `<li>Vender <strong>${_fmtQty(meta.spot_qty)} ${sym}</strong> ${meta.spot_venue === 'bsc' ? 'on-chain (BSC)' : 'spot (maker → market)'} </li>
         <li>Recomprar <strong>${_fmtQty(meta.perp_qty)}</strong> del short perp por cada fill · market reduceOnly</li>`;
  }
  const head = kind === 'open' && meta.topup
    ? `Vas a completar la posición abierta de ${sym}: se suman <strong>$${meta.capital}</strong> con leverage <strong>x${meta.leverage}</strong> y los seguros se re-colocan sobre el total.`
    : kind === 'open'
    ? `Vas a abrir una posición real con <strong>$${meta.capital}</strong> de capital y leverage <strong>x${meta.leverage}</strong> (margen aislado).`
    : `Vas a cerrar la posición real de ${sym} usando las cantidades registradas.`;
  // Sugerencia de capital por confianza (backtest: sizing 1.25×/0.75× por tier). Solo informativa.
  const sizeNote = kind === 'open' && meta.size_mult && meta.size_mult !== 1
    ? `<div class="exec-note">${meta.consensus != null ? `Consenso <strong>${meta.consensus.toFixed(1)}</strong> (${meta.consensus_label})` : `Confianza <strong>${meta.confidence_tier}</strong> (${Math.round((meta.confidence || 0) * 100)} %)`}: capital sugerido <strong>$${Math.round(meta.capital * meta.size_mult)}</strong> (×${meta.size_mult}). La decisión es tuya.</div>`
    : '';
  const riskNote = kind !== 'open' ? ''
    : meta.net_apr_risk != null && meta.net_apr_risk <= 0
      ? `<div class="exec-note exec-warn">Riesgo de desplome alto: ${(meta.crash_prob * 100).toFixed(0)} % en 7 días. Descontada la pérdida esperada, el APR neto queda en <strong>${meta.net_apr_risk.toFixed(0)} %</strong>. No se recomienda entrar.</div>`
      : meta.risk_missing ? '<div class="exec-note">Riesgo de desplome sin medir: faltan velas de este token.</div>' : '';

  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'confirm-overlay';
    overlay.innerHTML = `
      <div class="confirm-box exec-box">
        <div class="exec-title">${kind === 'open' ? 'Ejecutar órdenes' : 'Cerrar posición'} — ${sym}</div>
        <div class="exec-sub">${head}</div>
        <ul class="exec-legs">${legsHtml}</ul>
        ${sizeNote}
        ${riskNote}
        ${meta.early_close ? `<div class="exec-note exec-warn">${meta.early_close}</div>` : ''}
        ${kind === 'close' && isBsc ? '<div class="exec-note" id="close-preview">Calculando el resultado de precio…</div>' : ''}
        ${isBsc ? `<div class="exec-note">On-chain: espera a que el basis ejecutable al tamaño del tramo sea favorable (hasta 6 h para abrir; hasta 48 h para cerrar sin perder en precio, según cómo entraste) y ejecuta por tramos de swap + short pareados cada 15 min, para que el pool se re-arbitre. «Ejecutar ya» en el progreso corta la espera.</div>` : ''}
        ${isCross || isBsc ? '' : `
        <label class="exec-twap"><input type="checkbox" id="exec-twap-on"> TWAP pareado (montos grandes)</label>
        <div class="exec-twap-cfg" id="exec-twap-cfg" style="display:none">
          <label>Tramos <input type="number" id="exec-twap-slices" min="2" max="96" value="6"></label>
          <label>Duración (min) <input type="number" id="exec-twap-min" min="5" max="1440" value="30"></label>
        </div>`}
        ${kind === 'open' ? `<div class="exec-note">Usa <em>Simular</em> para ver liquidación estimada, fondos por wallet y si conviene TWAP.</div>` : ''}
        <div class="exec-warn">⚠ Esto coloca órdenes con dinero real en tu cuenta.</div>
        <div class="confirm-actions exec-actions">
          <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
          <button class="btn btn-calc" data-action="dry" title="Validar sin enviar órdenes">Simular</button>
          <button class="btn btn-danger" data-action="real">${kind === 'open' ? 'Ejecutar órdenes reales' : 'Cerrar de verdad'}</button>
        </div>
      </div>`;
    const twapOn = overlay.querySelector('#exec-twap-on');
    if (twapOn) {
      twapOn.onchange = () => { overlay.querySelector('#exec-twap-cfg').style.display = twapOn.checked ? 'flex' : 'none'; };
    }
    const readTwap = () => {
      if (!twapOn || !twapOn.checked) return null;
      const slices = parseInt(overlay.querySelector('#exec-twap-slices').value) || 1;
      const mins = parseInt(overlay.querySelector('#exec-twap-min').value) || 5;
      return slices > 1 ? { slices, duration_s: mins * 60 } : null;
    };
    const close = (choice) => {
      const twap = readTwap();
      overlay.remove(); document.removeEventListener('keydown', onEsc);
      resolve({ choice, twap });
    };
    overlay.querySelector('[data-action="cancel"]').onclick = () => close('cancel');
    overlay.querySelector('[data-action="dry"]').onclick = () => close('dry');
    overlay.querySelector('[data-action="real"]').onclick = () => close('real');
    overlay.onclick = (e) => { if (e.target === overlay) close('cancel'); };
    const onEsc = (e) => { if (e.key === 'Escape') close('cancel'); };
    document.addEventListener('keydown', onEsc);
    document.body.appendChild(overlay);
    const preview = overlay.querySelector('#close-preview');
    if (preview) loadClosePreview(meta.pos_id, preview);
    overlay.querySelector('[data-action="cancel"]').focus();
  });
}

async function runExec(url, body, isDry, kind, title) {
  const ov = document.createElement('div');
  ov.className = 'exec-loading';
  ov.innerHTML = `<div class="exec-spinner"></div><div class="exec-loading-txt">${isDry ? 'Simulando…' : 'Enviando…'}</div>`;
  document.body.appendChild(ov);
  try {
    const res = await fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!data.ok) {
      if (data.code === 'MULTI_ASSETS' || data.exec?.code === 'MULTI_ASSETS') {
        showToast(data.msg + ' Ve a Cuenta → Binance para desactivarlo.', 'error', 9000);
      } else {
        showToast(data.msg || 'Ejecución fallida', 'error', 8000);
      }
      return;
    }
    if (isDry) {
      // A dry run can be promoted to a real run from the result modal.
      _execContinue = () => runExec(url, { ...body, dry_run: false }, false, kind, title);
      showExecResult(title, data, true);
    } else if (data.job_id) {
      watchJob(data.job_id, title, kind);
    }
  } catch (e) {
    showToast('Error de red al ejecutar', 'error');
  } finally {
    ov.remove();
  }
}

// ── Job de ejecución en background: progreso en vivo ──────────
let _jobTimer = null;

function watchJob(jobId, title, kind) {
  if (_jobTimer) clearTimeout(_jobTimer);
  document.getElementById('modal-title').textContent = `${title} · en curso`;
  document.getElementById('modal-body').innerHTML = `
    <div class="job-box" id="job-box">
      <div class="exec-spinner"></div>
      <div id="job-progress" class="job-progress">Iniciando…</div>
      <button class="btn btn-calc" id="job-fire" style="width:100%;margin-top:10px;display:none" onclick="fireJob(${jobId})">Ejecutar ya</button>
      <button class="btn btn-secondary" style="width:100%;margin-top:10px" onclick="cancelJob(${jobId})">Detener (cubre lo ejecutado)</button>
      <div class="exec-note" style="margin-top:8px">Puedes cerrar esta ventana: la ejecución sigue en el servidor y recibirás el resultado por Telegram.</div>
    </div>`;
  document.getElementById('modal').classList.add('open');
  const poll = async () => {
    try {
      const res = await fetch(`/api/exec/jobs/${jobId}`);
      const data = await res.json();
      if (!data.ok) return;
      const j = data.job;
      const pr = j.progress || {};
      const el = document.getElementById('job-progress');
      if (el) {
        el.innerHTML = j.status === 'armed'
          ? _armedText(j)
          : pr.phase === 'close'
              ? `Spot vendido: <strong>${_fmtQty(pr.spot_sold)}</strong> · Short recomprado: <strong>${_fmtQty(pr.perp_closed)}</strong>`
              : pr.phase === 'open'
                ? `Spot neto: <strong>${_fmtQty(pr.spot_net)}</strong> · Short cubierto: <strong>${_fmtQty(pr.perp_hedged)}</strong>${pr.slices_done != null && j.params?.twap ? ` · tramo ${pr.slices_done + 1}/${j.params.twap.slices}` : ''}`
                : `Estado: ${j.status}`;
      }
      const fireBtn = document.getElementById('job-fire');
      if (fireBtn) fireBtn.style.display = j.status === 'armed' ? '' : 'none';
      if (['done', 'failed', 'canceled', 'cancelled', 'expired', 'interrupted'].includes(j.status)) {
        _jobTimer = null;
        const r = j.result || {};
        if (j.status === 'done') {
          showExecResult(title, { exec: r }, false, j);
        } else {
          const statusLabel = { failed: 'falló', expired: 'venció la espera', cancelled: 'cancelado' }[j.status] || j.status;
          document.getElementById('modal-title').textContent = `${title} · ${statusLabel}`;
          document.getElementById('modal-body').innerHTML = `
            <div class="exec-warn">${j.error || r.msg || 'La ejecución no se completó'}</div>
            ${r.partial ? '<div class="exec-note">Se guardó la parte ejecutada y cubierta como posición.</div>' : ''}`;
        }
        loadPositions();
        if (kind === 'open') loadCurrentOpps();
        return;
      }
      if (j.status === 'armed') { _jobTimer = setTimeout(poll, 15000); return; }
    } catch (e) { /* reintento */ }
    _jobTimer = setTimeout(poll, 2000);
  };
  poll();
}

function _armedText(j) {
  const pr = j.progress || {};
  const wait = j.params?.wait || {};
  const until = wait.deadline ? new Date(wait.deadline * 1000).toLocaleTimeString() : '—';
  const now = pr.basis_pct != null ? `${(+pr.basis_pct).toFixed(3)}%` : 'midiendo…';
  const theta = pr.theta ?? wait.theta;
  const goal = wait.zone ? ' (precio total ≥ 0 según tu entrada)' : '';
  return `Esperando basis para swap: actual <strong>${now}</strong> · umbral <strong>${(+theta).toFixed(2)}%</strong>${goal} · vence ${until}`;
}

async function fireJob(jobId) {
  try {
    const res = await fetch(`/api/exec/jobs/${jobId}/fire`, { method: 'POST' });
    const data = await res.json();
    showToast(data.msg || 'Solicitado', data.ok ? 'info' : 'warning');
    loadArmedJobs();
  } catch (e) { showToast('Error de red', 'error'); }
}

async function cancelArmedJob(jobId) {
  await cancelJob(jobId);
  setTimeout(loadArmedJobs, 1000);
}

async function loadArmedJobs() {
  const box = document.getElementById('armed-jobs');
  if (!box) return;
  try {
    const res = await fetch('/api/exec/jobs/armed');
    if (!res.ok) return;
    const data = await res.json();
    box.innerHTML = (data.jobs || []).map(j => `
      <div class="armed-job">
        <div><strong>${j.kind === 'open' ? 'Apertura' : 'Cierre'} ${j.params?.symbol || ''}</strong> · ${_armedText(j)}</div>
        <div class="armed-actions">
          <button class="btn btn-secondary" onclick="cancelArmedJob(${j.id})">Cancelar</button>
          <button class="btn btn-calc" onclick="fireJob(${j.id})">Ejecutar ya</button>
        </div>
      </div>`).join('');
  } catch (e) { /* non-fatal */ }
}

async function cancelJob(jobId) {
  try {
    const res = await fetch(`/api/exec/jobs/${jobId}/cancel`, { method: 'POST' });
    const data = await res.json();
    showToast(data.msg || 'Cancelación solicitada', data.ok ? 'info' : 'warning');
  } catch (e) { showToast('Error de red', 'error'); }
}

async function resumeActiveJob() {
  try {
    const res = await fetch('/api/exec/jobs/active');
    if (!res.ok) return;
    const data = await res.json();
    if (data.ok && data.job) {
      const j = data.job;
      const label = { open: 'Apertura', rebalance: 'Rebalanceo' }[j.kind] || 'Cierre';
      watchJob(j.id, `${label} ${j.params?.symbol || ''}`, j.kind);
    }
  } catch (e) { /* non-fatal */ }
}

function showExecResult(title, data, isDry, job) {
  const ex = data.exec || {};
  const legs = ex.legs || [];
  const rows = legs.map(l => `
    <tr>
      <td>${l.side === 'buy' ? 'Compra' : 'Venta'} ${l.kind || ''}</td>
      <td>${l.exchange || ''} ${l.symbol || ''}</td>
      <td>${_fmtQty(l.amount)}</td>
      <td>${l.price != null ? '$' + (+l.price).toPrecision(6) : (l.type || '—')}</td>
      <td>${l.fee_usd != null ? '$' + (+l.fee_usd).toFixed(4) : (l.type && l.price != null ? l.type : '—')}</td>
    </tr>`).join('');
  const fees = ex.entry_fees_usd != null ? ex.entry_fees_usd
    : (ex.exit_fees_usd != null ? ex.exit_fees_usd : null);
  const ids = (ex.order_ids || []).filter(Boolean).join(', ');
  const liq = ex.liquidation;
  const w = ex.wallets;
  const tw = ex.twap;

  let extra = '';
  if (ex.leverage) {
    extra += `<div class="est-row"><span>Leverage (aislado)</span><span class="est-val">x${ex.leverage}${ex.max_leverage ? ` <span style="font-size:12px;color:var(--text-secondary)">máx x${ex.max_leverage}</span>` : ''}</span></div>`;
  }
  if (liq && liq.liq_price) {
    extra += `<div class="est-row"><span>Liquidación est. del short</span><span class="est-val" style="color:${liq.warning ? 'var(--red)' : 'inherit'}">$${(+liq.liq_price).toPrecision(6)} (+${liq.liq_distance_pct}%)</span></div>`;
    if (liq.sl_price) extra += `<div class="est-row"><span>Seguros: SL short + venta spot</span><span class="est-val">$${(+liq.sl_price).toPrecision(6)} (80% hacia liq.)</span></div>`;
    if (liq.warning) extra += `<div class="exec-warn" style="margin:6px 0">Distancia a liquidación &lt; 33%: un rally moderado puede liquidar el short. Considera menos leverage.</div>`;
  }
  if (ex.basis_pct != null) {
    extra += `<div class="est-row"><span>Basis (perp − spot)</span><span class="est-val" style="color:${ex.basis_pct >= 0 ? 'var(--green)' : 'var(--red)'}">${(+ex.basis_pct).toFixed(3)}%</span></div>`;
  }
  if (w && !w.unchecked) {
    extra += `<div class="est-row"><span>${ex.spot_venue === 'bsc' ? 'USDT wallet BSC' : 'USDT Spot'}</span><span class="est-val">$${w.spot_have} / necesita $${w.spot_need}</span></div>
              <div class="est-row"><span>Margen Futuros</span><span class="est-val">$${w.futures_have} / necesita $${w.futures_need}</span></div>`;
    if (!w.ok) extra += `<div class="exec-warn" style="margin:6px 0">${w.msg}</div>`;
    else if ((w.transfers || []).length) extra += `<div class="exec-note">Se transferirá automáticamente: ${w.transfers.map(t => `$${t.amount} → ${t.to === 'future' ? 'Futuros' : 'Spot'}`).join(', ')}</div>`;
  }
  const cost = ex.execution_cost;
  if (cost && cost.rt_cost_pct != null) {
    extra += `<div class="est-row"><span>Costo ida y vuelta estimado</span><span class="est-val">${(+cost.rt_cost_pct).toFixed(2)}%</span></div>`;
    if (cost.payback_days != null) {
      extra += `<div class="est-row"><span>Días de funding para pagarlo</span><span class="est-val">${cost.payback_days}</span></div>`;
      if (cost.payback_days > 10) extra += `<div class="exec-warn" style="margin:6px 0">Tarda más de 10 días en pagar su costo. Confirma solo si piensas sostener la posición ese tiempo.</div>`;
    }
  }
  if (tw && tw.suggest) {
    extra += `<div class="exec-note">Sugerido TWAP: ${tw.slices} tramos en ~${Math.round(tw.duration_s / 60)} min${tw.depth_usd_0_2pct ? ` (profundidad ±0.2%: $${Math.round(tw.depth_usd_0_2pct)})` : (tw.impact_pct != null ? ` (impacto sin trocear: ${(+tw.impact_pct).toFixed(2)}%)` : '')}.</div>`;
  }
  if (ex.drift) extra += `<div class="exec-warn" style="margin:6px 0">${ex.drift}</div>`;
  if (ex.partial_note) extra += `<div class="exec-warn" style="margin:6px 0">${ex.partial_note}</div>`;

  document.getElementById('modal-title').textContent =
    `${title} ${isDry ? '· SIMULACIÓN' : '· Ejecutado'}`;
  document.getElementById('modal-body').innerHTML = `
    ${isDry ? '<div class="exec-warn" style="margin-bottom:8px">Simulación — no se enviaron órdenes.</div>'
            : '<div class="exec-ok">✓ Ejecución completada.</div>'}
    <table class="exec-table">
      <thead><tr><th>Lado</th><th>Mercado</th><th>Cant.</th><th>Precio</th><th>Fee</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5">Sin detalle de piernas</td></tr>'}</tbody>
    </table>
    <div class="est-summary">
      ${extra}
      ${fees != null ? `<div class="est-row"><span>Fees ${ex.exit_fees_usd != null ? 'de salida' : 'de entrada'}${isDry ? ' (est.)' : ' (reales)'}</span><span class="est-val">$${(+fees).toFixed(4)}</span></div>` : ''}
      ${ids ? `<div class="est-row"><span>Órdenes</span><span style="font-size:12px">${ids}</span></div>` : ''}
    </div>
    ${isDry && _execContinue && !(w && !w.ok) ? `<button class="btn btn-danger" style="width:100%;margin-top:10px" onclick="(window._runExecContinue&&window._runExecContinue())">Ejecutar órdenes reales</button>` : ''}`;
  document.getElementById('modal').classList.add('open');
}

// Bridge for the dry-run result modal's "execute for real" button.
window._runExecContinue = function () {
  closeModal();
  if (_execContinue) { const fn = _execContinue; _execContinue = null; fn(); }
};

// ── Positions ─────────────────────────────────────────────────
async function loadPositions() {
  loadArmedJobs();
  const posEl = document.getElementById('pos-list');
  if (!posEl.children.length || posEl.querySelector('.skeleton-card')) showSkeletons(posEl, 2);
  try {
    const [posRes, histRes] = await Promise.all([
      fetch('/api/positions'),
      fetch('/api/history'),
    ]);
    const posData = await posRes.json();
    const histData = await histRes.json();
    const h = posHash(posData);
    if (h !== _lastPosHash || posEl.querySelector('.skeleton-card')) {
      _lastPosHash = h;
      renderPositions(posData);
      renderHistory(histData);
    }
    updateStatus(posData);
    loadDailyEarnings();
  } catch (e) {
    console.error('loadPositions error:', e);
  }
}

let _posAiData = {};
let _posAiLoading = false;
let _lastPosData = null;

async function analyzePositionsAI(posId) {
  if (_posAiLoading) return;
  _posAiLoading = true;
  const btn = document.getElementById('pos-ai-btn');
  if (btn) { btn.disabled = true; btn.textContent = posId ? 'Analizando posición...' : 'Analizando posiciones...'; }
  try {
    const res = await fetch('/api/positions/ai', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(posId ? { position_id: posId } : {}),
    });
    const data = await res.json();
    if (data.ok && data.analyses) {
      _posAiData = posId ? { ..._posAiData, ...data.analyses } : data.analyses;
      // Update switch analysis in cached position data (on-demand results)
      if (data.switch_results && _lastPosData && _lastPosData.positions) {
        for (const p of _lastPosData.positions) {
          const pid = String(p.id || '');
          if (data.switch_results[pid]) {
            p.switch_analysis = data.switch_results[pid];
          }
        }
      }
      if (_lastPosData) renderPositions(_lastPosData);
      showToast('Analisis IA completado', 'success');
    } else {
      showToast('Sin resultados de IA', 'warning');
    }
  } catch (e) {
    showToast('Error al analizar posiciones', 'error');
  } finally {
    _posAiLoading = false;
    const btn2 = document.getElementById('pos-ai-btn');
    if (btn2) { btn2.disabled = false; btn2.innerHTML = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a4 4 0 014 4v1a4 4 0 01-8 0V6a4 4 0 014-4z"/><path d="M8 14s-4 2-4 6h16c0-4-4-6-4-6"/></svg> Analizar con IA'; }
  }
}

function protectionBadge(pr) {
  if (!pr) return '';
  if (pr.status === 'runner') {
    const fill = pr.spot && pr.spot.fill_price ? `Spot vendido a ${pr.spot.fill_price}` : 'Spot vendido';
    const tip = `${fill} | Take profit short: ${pr.tp ? pr.tp.price : '—'} | SL ${pr.sl_price} | se recompra a los ${pr.tp && pr.tp.max_secs ? Math.round(pr.tp.max_secs / 60) : 15} min si no toca`;
    return `<span class="ind-badge badge-unprotected" title="${tip.replace(/"/g, '&quot;')}">SHORT SUELTO</span>`;
  }
  if (pr.status !== 'active') {
    return `<span class="ind-badge badge-unprotected" title="${(pr.msg || 'Seguros no colocados').replace(/"/g, '&quot;')}">SIN SEGUROS</span>`;
  }
  const legs = [];
  if (pr.perp) legs.push(`SL short: ${pr.perp.status}`);
  if (pr.spot) {
    let s = `Venta spot (${pr.spot.venue}): ${pr.spot.status}`;
    if (pr.spot.expires_at) s += `, expira ${new Date(pr.spot.expires_at * 1000).toLocaleString()}`;
    legs.push(s);
  }
  if ((pr.errors || []).length) legs.push('Errores: ' + pr.errors.join('; '));
  const ok = pr.perp && pr.perp.status === 'open' && pr.spot && pr.spot.status === 'open';
  return `<span class="ind-badge ${ok ? 'badge-protected' : 'badge-unprotected'}" title="${legs.join(' | ').replace(/"/g, '&quot;')}">🛡 SL $${(+pr.sl_price).toPrecision(5)}</span>`;
}

function renderPositions(data) {
  _lastPosData = data;
  const positions = data.positions || [];
  const summary = data.summary || {};
  const alerts = data.alerts || [];
  renderEarningsChart(positions);

  // Capital bar
  document.getElementById('capital-bar').innerHTML = `
    <div class="cap-item"><div class="cap-val">$${summary.total?.toFixed(0) || 0}</div><div class="cap-label">${summary.capital_source === 'real' ? `<span title="Saldo real sincronizado ${summary.synced_at ? new Date(summary.synced_at * 1000).toLocaleTimeString() : ''}">Total (real)</span>` : 'Total'}</div></div>
    <div class="cap-item"><div class="cap-val" style="color:var(--blue)">$${summary.used?.toFixed(0) || 0}</div><div class="cap-label">En uso</div></div>
    <div class="cap-item"><div class="cap-val" style="color:var(--green)">$${summary.available?.toFixed(0) || 0}</div><div class="cap-label">Disponible</div></div>
    <div class="cap-item"><div class="cap-val" style="color:var(--green)">$${data.total_earned?.toFixed(2) || 0}</div><div class="cap-label">Ganancia</div></div>
    <div class="cap-item"><div class="cap-val">${summary.count || 0}/${summary.max_positions || 5}</div><div class="cap-label">Pos</div></div>
    <div class="cap-item"><button class="pos-ai-btn" id="pos-ai-btn" onclick="analyzePositionsAI()"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a4 4 0 014 4v1a4 4 0 01-8 0V6a4 4 0 014-4z"/><path d="M8 14s-4 2-4 6h16c0-4-4-6-4-6"/></svg> Analizar con IA</button></div>`;

  if (summary.importable) {
    document.getElementById('capital-bar').insertAdjacentHTML('beforeend',
      `<div class="cap-item"><button class="pos-ai-btn" onclick="H.go('cuenta','account')" title="Hay posiciones en tu Binance que basyo no está siguiendo">${summary.importable} por importar</button></div>`);
  }

  // Alerts
  document.getElementById('alerts-bar').innerHTML = alerts.map(a => `
    <div class="alert-item ${a.severity === 'WARNING' ? 'warning' : ''}">
      ${a.symbol} (${a.exchange}): ${a.message}
    </div>`).join('');

  if (alerts.some(a => a.severity === 'CRITICAL')) playBeep();

  const el = document.getElementById('pos-list');
  if (!positions.length) {
    el.innerHTML = `<div class="empty-state">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M12 10v4m-2-2h4"/></svg>
      <div class="empty-title">Sin posiciones activas</div>
      <div class="empty-sub"><span class="empty-cta" onclick="H.go('funding','opportunities')">Ir a Oportunidades</span></div>
    </div>`;
    return;
  }

  el.innerHTML = positions.map((p, idx) => {
    const mode = p.mode === 'spot_perp' ? 'Spot-Perp' : 'Cross-Ex';
    const exchange = p.mode === 'cross_exchange'
      ? `${p.long_exchange}/${p.short_exchange}` : p.exchange;
    const frColor = p.current_fr > 0 ? 'var(--green)' : 'var(--red)';
    const earnColor = p.net_earned >= 0 ? 'var(--green)' : 'var(--red)';
    const posId = p.id || String(idx);

    let alertHtml = '';
    if (p.fr_reversed) {
      alertHtml = '<div class="pos-alert">FR CAMBIO DE SIGNO — CERRAR</div>';
    }
    (p.drift || []).forEach(d => {
      alertHtml += `<div class="pos-alert pos-drift">Desajuste con Binance: ${d.msg}</div>`;
    });
    const real = p.real;
    const realHtml = real ? `
      <div class="pos-real">
        <span title="Cantidad real del short en Binance">Short real: <strong>${_fmtQty(real.qty)}</strong></span>
        <span>Mark: <strong>$${(+real.mark_price).toPrecision(6)}</strong></span>
        ${real.liq_price ? `<span title="Precio de liquidación real (positionRisk)">Liq.: <strong style="color:var(--red)">$${(+real.liq_price).toPrecision(6)}</strong> (${real.mark_price ? '+' + ((real.liq_price / real.mark_price - 1) * 100).toFixed(1) + '%' : ''})</span>` : ''}
        <span>x${real.leverage || '—'} ${real.margin_mode || ''}</span>
        ${p.spot_qty != null ? `<span>Spot: <strong>${_fmtQty(p.spot_qty)}</strong></span>` : ''}
      </div>` : (p.spot_qty != null ? `<div class="pos-real"><span>Spot: <strong>${_fmtQty(p.spot_qty)}</strong></span><span>Short: <strong>${_fmtQty(p.perp_qty)}</strong></span></div>` : '');

    const payments = (p.payments || []).filter(pay => !pay.kind);
    const lastPayments = payments.slice(-5).reverse();
    let payTable = '';
    if (lastPayments.length) {
      payTable = `
        <div class="pay-toggle" onclick="this.nextElementSibling.style.display=this.nextElementSibling.style.display==='none'?'block':'none'">
          ${lastPayments.length} pagos recientes
        </div>
        <div style="display:none">
          <table class="pay-table">
            <tr><th>#</th><th>Hora</th><th>Tasa</th><th>+/-</th><th>Acum</th></tr>
            ${lastPayments.map((pay, i) => `
              <tr>
                <td>${payments.length - i}</td>
                <td>${new Date(pay.ts * 1000).toLocaleTimeString()}</td>
                <td>${(pay.rate * 100).toFixed(4)}%</td>
                <td style="color:${pay.earned >= 0 ? 'var(--green)' : 'var(--red)'}">$${(pay.earned ?? 0).toFixed(4)}</td>
                <td style="color:${pay.cumulative >= 0 ? 'var(--green)' : 'var(--red)'}">$${(pay.cumulative ?? 0).toFixed(2)}</td>
              </tr>`).join('')}
          </table>
        </div>`;
    }

    return `
    <div class="pos-card">
      ${alertHtml}
      <div class="pos-header">
        <div class="pos-header-left">
          <span class="pos-symbol">${p.symbol}</span>
          <span class="opp-mode">${mode}</span>
          <span class="opp-exchange">${exchange}</span>
          ${p.source === 'auto' ? '<span class="ind-badge badge-auto" title="Posición abierta automáticamente por API">AUTO</span>' : ''}
          ${p.source === 'imported' ? '<span class="ind-badge badge-auto" title="Importada desde tu cuenta de Binance">IMPORTADA</span>' : ''}
          ${p.spot_venue === 'bsc' ? '<span class="ind-badge badge-onchain" title="Pierna spot en tu wallet BSC">BSC</span>' : ''}
          ${p.earnings_source === 'real' ? '<span class="ind-badge badge-real" title="Funding real leído del income de Binance">FUNDING REAL</span>' : ''}
          ${protectionBadge(p.protection)}
        </div>
        <div class="pos-header-actions">
          ${p.topup_capital ? `<button class="btn btn-exec" onclick="autoExecuteTopup('${posId}')" title="La apertura quedó parcial: faltan $${p.topup_capital} del capital pedido">Completar apertura</button>` : ''}
          ${posIsAutoClosable(p) ? `<button class="btn btn-exec" onclick="autoExecuteClose('${posId}','${p.symbol}')" title="Cerrar colocando órdenes reales">Cerrar (auto)</button>` : ''}
          <button class="btn btn-danger" onclick="closePos('${posId}','${p.symbol}')">Cerrar</button>
        </div>
      </div>

      ${realHtml}
      <div class="pos-grid">
        <div class="pos-field"><span class="label">Capital</span><span class="value">$${p.capital_used.toFixed(0)}</span></div>
        <div class="pos-field"><span class="label">Tiempo</span><span class="value">${p.elapsed_h?.toFixed(1)}h</span></div>
        <div class="pos-field"><span class="label">Pagos</span><span class="value">${p.payment_count || p.intervals || 0}</span></div>
        <div class="pos-field"><span class="label">Prox pago</span><span class="value">${p.mins_next > 0 ? Math.round(p.mins_next) + 'min' : '—'}</span></div>
        <div class="pos-field"><span class="label">FR entrada</span><span class="value">${(p.entry_fr*100).toFixed(4)}%</span></div>
        <div class="pos-field"><span class="label">FR actual</span><span class="value" style="color:${frColor}">${(p.current_fr*100).toFixed(4)}%</span></div>
        <div class="pos-field"><span class="label">APR</span><span class="value" style="color:${frColor}">${p.current_apr?.toFixed(1)}%</span></div>
        <div class="pos-field" title="APR neto esperado del par según el modelo (último scan). ≤ 0: el funding futuro ya no compensa"><span class="label">Neto esp.</span><span class="value" style="color:${p.outlook_net_apr == null ? 'var(--text-secondary)' : (p.outlook_net_apr > 0 ? 'var(--green)' : 'var(--red)')}">${p.outlook_net_apr == null ? '—' : p.outlook_net_apr.toFixed(1) + '%'}</span></div>
        <div class="pos-field"><span class="label">Precio vs entrada</span><span class="value" style="color:${p.price_change_pct > 0 ? 'var(--red)' : p.price_change_pct < 0 ? 'var(--green)' : 'var(--text-secondary)'}" title="Subida del precio acerca la liquidacion del short">${p.price_change_pct != null ? (p.price_change_pct >= 0 ? '+' : '') + p.price_change_pct.toFixed(2) + '%' : '—'}</span></div>
        <div class="pos-field"><span class="label">Prom</span><span class="value">${p.avg_rate ? (p.avg_rate*100).toFixed(4) + '%' : '—'}</span></div>
        <div class="pos-field"><span class="label">Ganancia</span><span class="value fees-clickable" onclick="editPosEarnings('${posId}')" title="Editar ganancia acumulada (si tu exchange muestra otro total)" style="color:var(--green); cursor:pointer; text-decoration:underline dotted">$${p.est_earned?.toFixed(2)}</span></div>
        <div class="pos-field pos-field-fees">
          <span class="label">
            Fees
            ${p.fees_is_real
              ? '<span class="fee-real" title="Fees reales confirmados">\u2713</span>'
              : '<span class="fee-warn" title="Estos fees son estimados. Pulsa el valor para introducir los reales que pagaste.">\u26A0</span>'}
          </span>
          <span class="value fees-clickable" onclick="editPosFees('${posId}')" title="Editar fees reales" style="color:var(--red); cursor:pointer; text-decoration:underline dotted">
            $${p.est_fees_total?.toFixed(2)}
          </span>
        </div>
        ${p.entry_basis_usd != null ? `<div class="pos-field"><span class="label" title="(precio perp − precio spot de entrada) × cantidad, con fills reales. Slippage de entrada vs mid: ${p.entry_slippage_usd != null ? '$' + (+p.entry_slippage_usd).toFixed(2) : '—'} (ya incluido). Se realiza al cerrar, junto con el basis de salida.">Basis entrada</span><span class="value" style="color:${p.entry_basis_usd >= 0 ? 'var(--green)' : 'var(--red)'}">${p.entry_basis_usd >= 0 ? '+' : '−'}$${Math.abs(p.entry_basis_usd).toFixed(2)}${p.entry_basis_pct != null ? ` <span style="font-size:12px;opacity:.7">(${(+p.entry_basis_pct).toFixed(3)}%)</span>` : ''}</span></div>` : ''}
        <div class="pos-field"><span class="label" title="Funding − fees${p.realized_price_pnl ? ' + PnL de precio de cierres parciales' : ''}. El PnL de precio (basis + slippage) se suma al cerrar.">Neto</span><span class="value" style="color:${earnColor};font-weight:700">$${p.net_earned?.toFixed(2)}</span></div>
        ${realReturnField(p)}
      </div>

      ${payTable}
      ${p.switch_analysis ? (() => {
        const sa = p.switch_analysis;
        const best = sa.best_switch;
        const health = sa.position_health || {};
        const rec = sa.recommendation;
        const hScore = health.health_score || 0;
        const feePct = health.fee_recovery_pct || 0;
        const trend = health.trend || 'unknown';
        const trendIcon = trend === 'up' ? '\u2191' : trend === 'down' ? '\u2193' : trend === 'stable' ? '\u2192' : '?';
        const trendColor = trend === 'up' ? 'var(--green)' : trend === 'down' ? 'var(--red)' : 'var(--text-secondary)';
        const healthColor = hScore >= 70 ? 'var(--green)' : hScore >= 40 ? 'var(--orange)' : 'var(--red)';
        const feeColor = feePct >= 100 ? 'var(--green)' : feePct >= 50 ? 'var(--orange)' : 'var(--red)';
        const recClass = rec === 'SWITCH' ? 'dp-switch' : rec === 'CONSIDER' ? 'dp-consider' : 'dp-hold';
        const recLabel = rec === 'SWITCH' ? 'CAMBIAR' : rec === 'CONSIDER' ? 'EVALUAR' : 'MANTENER';
        const recIcon = rec === 'SWITCH' ? '\uD83D\uDD04' : rec === 'CONSIDER' ? '\uD83D\uDCA1' : '\u2705';

        let healthReasons = '';
        if (health.reasons_positive && health.reasons_positive.length) {
          healthReasons += health.reasons_positive.map(r => `<span class="dp-reason dp-reason-pos">+ ${r}</span>`).join('');
        }
        if (health.reasons_negative && health.reasons_negative.length) {
          healthReasons += health.reasons_negative.map(r => `<span class="dp-reason dp-reason-neg">- ${r}</span>`).join('');
        }

        let comparisonHtml = '';
        if (best && rec !== 'HOLD') {
          const curProj = sa.current_projected || 0;
          const newProj = best.projected_gain_new || 0;
          const switchCost = best.switch_cost || 0;
          const netNew = newProj - switchCost;
          const improvement = best.improvement_pct || 0;
          comparisonHtml = `
          <div class="dp-comparison">
            <div class="dp-comp-title">Comparacion: Quedarse vs Cambiar</div>
            <div class="dp-comp-table">
              <div class="dp-comp-row dp-comp-header">
                <span></span><span>Actual</span><span>${best.symbol}</span>
              </div>
              <div class="dp-comp-row">
                <span class="dp-comp-label">APR</span>
                <span>${sa.current_apr?.toFixed(1) || '?'}%</span>
                <span style="color:${best.apr > (sa.current_apr || 0) ? 'var(--green)' : 'var(--text-secondary)'}">${best.apr?.toFixed(1)}%</span>
              </div>
              <div class="dp-comp-row">
                <span class="dp-comp-label">Net APR</span>
                <span>${sa.current_net_apr != null ? sa.current_net_apr.toFixed(1) + '%' : '?'}</span>
                <span style="color:${(best.net_apr != null ? best.net_apr : best.score) > (sa.current_net_apr != null ? sa.current_net_apr : (sa.current_score || 0)) ? 'var(--green)' : 'var(--text-secondary)'}">${best.net_apr != null ? best.net_apr.toFixed(1) + '%' : (best.apr != null ? best.apr.toFixed(1) + '%' : '?')}</span>
              </div>
              <div class="dp-comp-row">
                <span class="dp-comp-label">Proy 72h</span>
                <span>$${curProj.toFixed(2)}</span>
                <span style="color:${newProj > curProj ? 'var(--green)' : 'var(--text-secondary)'}">$${newProj.toFixed(2)}</span>
              </div>
              <div class="dp-comp-row">
                <span class="dp-comp-label">Estabilidad</span>
                <span>-</span>
                <span>${best.stability_grade || '?'} (${best.consistency ? best.consistency.toFixed(0) + '%' : '?'})</span>
              </div>
              <div class="dp-comp-row dp-comp-cost">
                <span class="dp-comp-label">Costo switch</span>
                <span colspan="2" style="color:var(--red)">-$${switchCost.toFixed(2)}</span>
                <span>BE: ${best.break_even_h?.toFixed(0)}h</span>
              </div>
              <div class="dp-comp-row dp-comp-result">
                <span class="dp-comp-label">Beneficio neto</span>
                <span></span>
                <span style="color:${best.adjusted_switch_value > 0 ? 'var(--green)' : 'var(--red)'}; font-weight:700">
                  ${best.adjusted_switch_value > 0 ? '+' : ''}$${best.adjusted_switch_value?.toFixed(2)}
                  ${improvement > 0 ? ` (+${improvement.toFixed(0)}%)` : ''}
                </span>
              </div>
            </div>
          </div>`;
        }

        const summary = sa.decision_summary || '';

        return `
        <div class="decision-panel ${recClass}">
          <div class="dp-header" onclick="this.closest('.decision-panel').classList.toggle('dp-open')">
            <div class="dp-header-left">
              <span class="dp-badge ${recClass}">${recIcon} ${recLabel}</span>
              <span class="dp-health-label">Salud</span>
              <span class="dp-health-score" style="color:${healthColor}">${hScore}/100</span>
            </div>
            <div class="dp-expand-btn">
              <svg class="dp-arrow" width="10" height="10" viewBox="0 0 10 10"><path d="M2 4l3 3 3-3" stroke="currentColor" fill="none" stroke-width="1.5"/></svg>
            </div>
          </div>

          <div class="dp-indicators">
            <div class="dp-indicator">
              <span class="dp-ind-label">Fees</span>
              <div class="dp-progress-bar"><div class="dp-progress-fill" style="width:${Math.min(100, feePct)}%;background:${feeColor}"></div></div>
              <span class="dp-ind-val" style="color:${feeColor}">${feePct.toFixed(0)}%</span>
            </div>
            <div class="dp-indicator">
              <span class="dp-ind-label">Tendencia</span>
              <span class="dp-trend" style="color:${trendColor}">${trendIcon} ${trend === 'up' ? 'Subiendo' : trend === 'down' ? 'Bajando' : trend === 'stable' ? 'Estable' : 'Sin datos'}</span>
            </div>
            <div class="dp-indicator">
              <span class="dp-ind-label">FR retenido</span>
              <span class="dp-ind-val" style="color:${(health.rate_retention || 0) >= 80 ? 'var(--green)' : (health.rate_retention || 0) >= 50 ? 'var(--orange)' : 'var(--red)'}">${(health.rate_retention || 0).toFixed(0)}%</span>
            </div>
          </div>

          ${summary ? `<div class="dp-summary">${summary}</div>` : ''}

          <div class="dp-details">
            ${healthReasons ? `<div class="dp-reasons">${healthReasons}</div>` : ''}
            ${comparisonHtml}
          </div>
        </div>`;
      })() : ''}
      ${_posAiData[posId] ? `
      <div class="pos-ai" id="pos-ai-${idx}">
        <button class="btn-ai-toggle" onclick="this.parentElement.classList.toggle('open')">
          <svg class="ai-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a4 4 0 014 4v1a4 4 0 01-8 0V6a4 4 0 014-4z"/><path d="M8 14s-4 2-4 6h16c0-4-4-6-4-6"/></svg>
          <span class="ai-label">Analisis IA</span>
          <span class="ai-badge ${_posAiData[posId].signal === 'MANTENER' ? 'ai-buy' : _posAiData[posId].signal === 'CERRAR' ? 'ai-avoid' : 'ai-watch'}">${_posAiData[posId].signal}</span>
          <span class="ai-conf">${_posAiData[posId].confidence}/10</span>
          <svg class="ai-arrow" width="10" height="10" viewBox="0 0 10 10"><path d="M2 4l3 3 3-3" stroke="currentColor" fill="none" stroke-width="1.5"/></svg>
        </button>
        <div class="ai-body">
          <div class="ai-analysis">${_posAiData[posId].analysis}</div>
          ${_posAiData[posId].action_plan ? `<div class="ai-action-plan"><span class="ai-action-label">Plan de accion:</span> ${_posAiData[posId].action_plan}</div>` : ''}
        </div>
      </div>` : `
      <div class="pos-ai"><button class="btn-ai-toggle" onclick="analyzePositionsAI('${posId}')">${AI_ICON}<span class="ai-label">Analizar con IA</span></button></div>`}
    </div>`;
  }).join('');
}

async function closePos(posId, symbol) {
  // Look up the position so we can pre-populate the estimated exit fee
  let estExit = 0;
  let estEntry = 0;
  try {
    const pos = (_lastPosData?.positions || []).find(p => String(p.id) === String(posId));
    if (pos) {
      estExit = pos.exit_fees_effective ?? pos.exit_fees_est ?? 0;
      estEntry = pos.entry_fees_effective ?? pos.entry_fees ?? 0;
    }
  } catch (_) { /* noop */ }

  const confirmed = await showCloseModal(symbol, estEntry, estExit);
  if (!confirmed) return;

  try {
    const res = await fetch('/api/close_position', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        position_id: posId,
        reason: 'manual',
        exit_fees_real: confirmed.exit_fees_real,
      }),
    });
    const data = await res.json();
    if (data.ok) {
      const r = data.result;
      showToast(`${r.symbol} cerrada — Neto: $${r.net_earned.toFixed(2)} (${r.hours.toFixed(1)}h)`, r.net_earned >= 0 ? 'success' : 'warning', 6000);
      if (data.warning) showToast(data.warning, 'error', 12000);
      loadPositions();
    } else {
      showToast(data.msg, 'error');
    }
  } catch (e) {
    showToast('Error al cerrar posicion', 'error');
  }
}

// ── Fee editor modal ─────────────────────────────────────────
function showCloseModal(symbol, estEntry, estExit) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'confirm-overlay';
    overlay.innerHTML = `
      <div class="confirm-box" style="max-width:420px">
        <div class="confirm-msg" style="text-align:left">
          <div style="font-size:15px;font-weight:600;margin-bottom:8px">Cerrar posicion ${symbol}</div>
          <div style="font-size:12px;color:var(--text-secondary);margin-bottom:12px">
            Opcional: introduce las fees reales de salida que pagaste.
            Si lo dejas vacio, se usa el estimado de $${(estExit || 0).toFixed(2)}.
          </div>
          <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
            Fees reales de salida (USD)
          </label>
          <input type="number" step="0.01" min="0" id="close-exit-fees" placeholder="${(estExit || 0).toFixed(2)}"
                 style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px" />
        </div>
        <div class="confirm-actions">
          <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
          <button class="btn btn-danger" data-action="ok">Cerrar posicion</button>
        </div>
      </div>`;
    const close = (val) => { overlay.remove(); resolve(val); };
    overlay.querySelector('[data-action="ok"]').onclick = () => {
      const raw = overlay.querySelector('#close-exit-fees').value;
      const val = raw === '' ? null : parseFloat(raw);
      close({ exit_fees_real: (isNaN(val) || val < 0) ? null : val });
    };
    overlay.querySelector('[data-action="cancel"]').onclick = () => close(false);
    overlay.onclick = (e) => { if (e.target === overlay) close(false); };
    const onEsc = (e) => { if (e.key === 'Escape') { document.removeEventListener('keydown', onEsc); close(false); } };
    document.addEventListener('keydown', onEsc);
    document.body.appendChild(overlay);
    setTimeout(() => overlay.querySelector('#close-exit-fees').focus(), 50);
  });
}

async function editPosFees(posId) {
  const pos = (_lastPosData?.positions || []).find(p => String(p.id) === String(posId));
  if (!pos) { showToast('Posicion no encontrada', 'error'); return; }

  const entryCur = pos.entry_fees_real ?? pos.entry_fees_effective ?? pos.entry_fees ?? 0;
  const exitCur = pos.exit_fees_real ?? pos.exit_fees_effective ?? pos.exit_fees_est ?? 0;
  const entryEst = pos.entry_fees ?? 0;
  const exitEst = pos.exit_fees_est ?? 0;

  const overlay = document.createElement('div');
  overlay.className = 'confirm-overlay';
  overlay.innerHTML = `
    <div class="confirm-box" style="max-width:460px">
      <div class="confirm-msg" style="text-align:left">
        <div style="font-size:15px;font-weight:600;margin-bottom:4px">Fees reales — ${pos.symbol}</div>
        <div style="font-size:12px;color:var(--text-secondary);margin-bottom:14px">
          Introduce las fees que realmente pagaste. Vacio = usar estimado.
        </div>

        <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
          Fees entrada (USD) <span style="opacity:.6">— estimado $${entryEst.toFixed(2)}</span>
        </label>
        <input type="number" step="0.01" min="0" id="fee-entry"
               value="${pos.entry_fees_real != null ? entryCur.toFixed(2) : ''}"
               placeholder="${entryEst.toFixed(2)}"
               style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px;margin-bottom:12px" />

        <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
          Fees salida (USD) <span style="opacity:.6">— estimado $${exitEst.toFixed(2)}</span>
        </label>
        <input type="number" step="0.01" min="0" id="fee-exit"
               value="${pos.exit_fees_real != null ? exitCur.toFixed(2) : ''}"
               placeholder="${exitEst.toFixed(2)}"
               style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px" />
      </div>
      <div class="confirm-actions">
        <button class="btn btn-secondary" data-action="clear" title="Volver al estimado">Limpiar</button>
        <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
        <button class="btn btn-primary" data-action="ok">Guardar</button>
      </div>
    </div>`;

  const cleanup = () => overlay.remove();
  document.body.appendChild(overlay);
  setTimeout(() => overlay.querySelector('#fee-entry').focus(), 50);

  const send = async (body) => {
    try {
      const res = await fetch(`/api/positions/${encodeURIComponent(posId)}/fees`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.ok) {
        showToast('Fees actualizadas', 'success');
        cleanup();
        loadPositions();
      } else {
        showToast(data.msg || 'Error al actualizar fees', 'error');
      }
    } catch (e) {
      showToast('Error de red al actualizar fees', 'error');
    }
  };

  overlay.querySelector('[data-action="ok"]').onclick = () => {
    const eRaw = overlay.querySelector('#fee-entry').value;
    const xRaw = overlay.querySelector('#fee-exit').value;
    const body = {};
    if (eRaw !== '') {
      const v = parseFloat(eRaw);
      if (isNaN(v) || v < 0) { showToast('Fees de entrada invalidas', 'error'); return; }
      body.entry_fees_real = v;
    } else {
      body.entry_fees_real = null;
    }
    if (xRaw !== '') {
      const v = parseFloat(xRaw);
      if (isNaN(v) || v < 0) { showToast('Fees de salida invalidas', 'error'); return; }
      body.exit_fees_real = v;
    } else {
      body.exit_fees_real = null;
    }
    send(body);
  };
  overlay.querySelector('[data-action="clear"]').onclick = () => {
    send({ entry_fees_real: null, exit_fees_real: null });
  };
  overlay.querySelector('[data-action="cancel"]').onclick = cleanup;
  overlay.onclick = (e) => { if (e.target === overlay) cleanup(); };
  const onEsc = (e) => { if (e.key === 'Escape') { document.removeEventListener('keydown', onEsc); cleanup(); } };
  document.addEventListener('keydown', onEsc);
}

async function editPosEarnings(posId) {
  const pos = (_lastPosData?.positions || []).find(p => String(p.id) === String(posId));
  if (!pos) { showToast('Posicion no encontrada', 'error'); return; }

  const curEarned = pos.est_earned ?? pos.earned_real ?? 0;

  const overlay = document.createElement('div');
  overlay.className = 'confirm-overlay';
  overlay.innerHTML = `
    <div class="confirm-box" style="max-width:460px">
      <div class="confirm-msg" style="text-align:left">
        <div style="font-size:15px;font-weight:600;margin-bottom:4px">Ganancia acumulada — ${pos.symbol}</div>
        <div style="font-size:12px;color:var(--text-secondary);margin-bottom:14px">
          Si tu exchange muestra un total distinto, ajustalo aqui. Los proximos pagos
          se sumaran a partir de este valor. Queda registrado en el historial de pagos.
        </div>
        <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
          Total ganado (USD) <span style="opacity:.6">— actual $${curEarned.toFixed(4)}</span>
        </label>
        <input type="number" step="0.0001" id="earn-total"
               value="${curEarned.toFixed(4)}"
               style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px" />
      </div>
      <div class="confirm-actions">
        <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
        <button class="btn btn-primary" data-action="ok">Guardar</button>
      </div>
    </div>`;

  const cleanup = () => overlay.remove();
  document.body.appendChild(overlay);
  setTimeout(() => overlay.querySelector('#earn-total').focus(), 50);

  overlay.querySelector('[data-action="ok"]').onclick = async () => {
    const raw = overlay.querySelector('#earn-total').value;
    if (raw === '') { showToast('Introduce un valor', 'error'); return; }
    const v = parseFloat(raw);
    if (isNaN(v) || !isFinite(v)) { showToast('Valor invalido', 'error'); return; }
    try {
      const res = await fetch(`/api/positions/${encodeURIComponent(posId)}/earnings`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ earned: v }),
      });
      const data = await res.json();
      if (data.ok) {
        showToast(`Ganancia ajustada (${data.delta >= 0 ? '+' : ''}$${data.delta.toFixed(4)})`, 'success');
        cleanup();
        loadPositions();
      } else {
        showToast(data.msg || 'Error al ajustar ganancia', 'error');
      }
    } catch (e) {
      showToast('Error de red', 'error');
    }
  };
  overlay.querySelector('[data-action="cancel"]').onclick = cleanup;
  overlay.onclick = (e) => { if (e.target === overlay) cleanup(); };
  const onEsc = (e) => { if (e.key === 'Escape') { document.removeEventListener('keydown', onEsc); cleanup(); } };
  document.addEventListener('keydown', onEsc);
}

async function editHistEarnings(histId) {
  const hist = (_lastHistoryData || []).find(h => String(h.id) === String(histId));
  if (!hist) { showToast('Registro no encontrado', 'error'); return; }

  const curEarned = hist.earned || 0;
  const curFees = hist.fees || 0;

  const overlay = document.createElement('div');
  overlay.className = 'confirm-overlay';
  overlay.innerHTML = `
    <div class="confirm-box" style="max-width:460px">
      <div class="confirm-msg" style="text-align:left">
        <div style="font-size:15px;font-weight:600;margin-bottom:4px">Editar cerrada — ${hist.symbol}</div>
        <div style="font-size:12px;color:var(--text-secondary);margin-bottom:14px">
          Ajusta ganancia y/o fees si descubriste una divergencia con tu exchange.
          El neto se recalcula como ganancia - fees.
        </div>
        <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
          Ganancia (USD)
        </label>
        <input type="number" step="0.0001" id="hist-earned"
               value="${curEarned.toFixed(4)}"
               style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px;margin-bottom:12px" />
        <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:4px">
          Fees totales (USD)
        </label>
        <input type="number" step="0.01" min="0" id="hist-fees"
               value="${curFees.toFixed(2)}"
               style="width:100%;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:14px" />
      </div>
      <div class="confirm-actions">
        <button class="btn btn-secondary" data-action="cancel">Cancelar</button>
        <button class="btn btn-primary" data-action="ok">Guardar</button>
      </div>
    </div>`;

  const cleanup = () => overlay.remove();
  document.body.appendChild(overlay);
  setTimeout(() => overlay.querySelector('#hist-earned').focus(), 50);

  overlay.querySelector('[data-action="ok"]').onclick = async () => {
    const eRaw = overlay.querySelector('#hist-earned').value;
    const fRaw = overlay.querySelector('#hist-fees').value;
    const body = {};
    if (eRaw !== '') {
      const v = parseFloat(eRaw);
      if (isNaN(v) || !isFinite(v)) { showToast('Ganancia invalida', 'error'); return; }
      body.earned = v;
    }
    if (fRaw !== '') {
      const v = parseFloat(fRaw);
      if (isNaN(v) || !isFinite(v) || v < 0) { showToast('Fees invalidos', 'error'); return; }
      body.fees = v;
    }
    if (Object.keys(body).length === 0) { showToast('Nada para guardar', 'warning'); return; }
    try {
      const res = await fetch(`/api/history/${encodeURIComponent(histId)}/earnings`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.ok) {
        showToast('Historial actualizado', 'success');
        cleanup();
        loadPositions();
      } else {
        showToast(data.msg || 'Error al actualizar', 'error');
      }
    } catch (e) {
      showToast('Error de red', 'error');
    }
  };
  overlay.querySelector('[data-action="cancel"]').onclick = cleanup;
  overlay.onclick = (e) => { if (e.target === overlay) cleanup(); };
  const onEsc = (e) => { if (e.key === 'Escape') { document.removeEventListener('keydown', onEsc); cleanup(); } };
  document.addEventListener('keydown', onEsc);
}

let _lastHistoryData = [];

// Rentabilidad real sobre el capital TOTAL (spot + margen): "+0.52 % · 18.9 % anual".
function fmtRealReturn(roc, apr) {
  if (roc == null) return '—';
  const s = `${roc >= 0 ? '+' : ''}${roc.toFixed(2)}%`;
  return apr == null ? s : `${s} <span style="font-size:12px;opacity:.75">· ${apr.toFixed(1)}% anual</span>`;
}

function realReturnField(p) {
  if (p.real_roc_pct == null) return '';
  const color = p.real_roc_pct >= 0 ? 'var(--green)' : 'var(--red)';
  const unreal = p.unrealized_price_pnl;
  const tip = `Rentabilidad lograda sobre el capital total $${(p.capital_used || 0).toFixed(0)} `
    + `(spot + margen; solo el nocional cobra funding). Neto a mercado $${(p.net_mtm ?? 0).toFixed(2)}`
    + (unreal != null ? ` = neto $${(p.net_earned || 0).toFixed(2)} + precio no realizado `
      + `${unreal >= 0 ? '+' : '−'}$${Math.abs(unreal).toFixed(2)}${p.mtm_approx ? ' (sin basis reciente: spot ≈ perp)' : ''}` : '')
    + `. Anualizado sobre ${(p.days_held || 0).toFixed(1)} días.`;
  return `<div class="pos-field" title="${tip}"><span class="label">Rent. real</span><span class="value" style="color:${color};font-weight:700">${fmtRealReturn(p.real_roc_pct, p.real_apr_pct)}</span></div>`;
}

function exportCSV() {
  if (!_lastHistoryData.length) { showToast('Sin historial para exportar', 'warning'); return; }
  const headers = ['Simbolo','Exchange','Modo','Capital','Exposicion','Apalancamiento','Horas','Pagos','Ganancia','Fees','PnL Precio','Slippage','Neto','Rent. real % (capital total)','Rent. real anual %','Tasa Promedio','Razon','Fecha Cierre'];
  const rows = _lastHistoryData.map(h => [
    h.symbol, h.exchange, h.mode || 'spot_perp',
    h.capital_used?.toFixed(2) || '', h.exposure?.toFixed(2) || '', h.leverage || '1',
    h.hours?.toFixed(1) || '',
    h.payment_count || h.intervals || '', h.earned?.toFixed(4) || '',
    h.fees?.toFixed(4) || '', h.price_pnl != null ? h.price_pnl.toFixed(4) : '',
    h.slippage_usd != null ? h.slippage_usd.toFixed(4) : '', (h.net_earned ?? h.earned)?.toFixed(4) || '',
    h.real_roc_pct != null ? h.real_roc_pct.toFixed(3) : '', h.real_apr_pct != null ? h.real_apr_pct.toFixed(2) : '',
    h.avg_rate ? (h.avg_rate * 100).toFixed(4) + '%' : '',
    h.reason || '', h.closed_at || h.time || '',
  ]);
  const csv = '\uFEFF' + [headers, ...rows].map(r => r.map(c => `"${c}"`).join(',')).join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = 'historial_funding.csv'; a.click();
  URL.revokeObjectURL(url);
  showToast('CSV exportado', 'success');
}

const HISTORY_PREVIEW_COUNT = 5;

function renderHistory(data) {
  const history = data.history || [];
  _lastHistoryData = history;
  const el = document.getElementById('history-list');
  if (!history.length) {
    el.innerHTML = `<div class="empty-state" style="padding:24px">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" style="width:32px;height:32px"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>
      <div class="empty-title">Sin historial</div>
      <div class="empty-sub">Las posiciones cerradas apareceran aqui</div>
    </div>`;
    return;
  }
  _drawHistoryRows(el, history, HISTORY_PREVIEW_COUNT);
}

function _drawHistoryRows(container, ordered, limit) {
  const visible = ordered.slice(0, limit);
  const rowsHtml = visible.map(h => {
    const net = (h.net_earned ?? h.earned) || 0;
    const netColor = net >= 0 ? 'var(--green, #22c55e)' : 'var(--red, #ef4444)';
    const sign = net >= 0 ? '+' : '';
    const date = h.closed_at ? h.closed_at.split('T')[0] : (h.time?.split('T')[0] || '');
    const hours = (h.hours != null) ? `${h.hours.toFixed(1)}h` : '';
    const pays = h.payment_count || h.intervals || 0;
    const exp = h.exposure ? `$${h.exposure.toFixed(0)}` : '';
    const lev = h.leverage > 1 ? ` ${h.leverage}x` : '';
    const editBtn = h.id
      ? `<button class="hist-edit" onclick="editHistEarnings('${h.id}')" title="Editar ganancia/fees manualmente" aria-label="Editar">✎</button>`
      : '';
    const editedMark = h.notes
      ? ' <span title="Editado manualmente" style="opacity:.6;font-size:12px">✎</span>'
      : '';
    // Desglose del neto real: funding + PnL de precio (fills reales) − fees.
    const ex = h.exec || {};
    const pp = h.price_pnl;
    const fmt = v => `${v >= 0 ? '+' : '−'}$${Math.abs(v).toFixed(2)}`;
    const breakdown = pp != null
      ? `<div class="hist-sub hist-breakdown" title="Basis entrada ${ex.entry_basis_pct != null ? (+ex.entry_basis_pct).toFixed(3) + '%' : '—'} · salida ${ex.exit_basis_pct != null ? (+ex.exit_basis_pct).toFixed(3) + '%' : '—'}${h.slippage_usd != null ? ' · slippage vs mid ' + fmt(-h.slippage_usd) + ' (ya incluido en precio)' : ''}">
          <span>Funding ${fmt(h.earned || 0)}</span>
          <span>Precio ${fmt(pp)}</span>
          <span>Fees −$${(h.fees || 0).toFixed(2)}</span>
          ${h.slippage_usd != null ? `<span style="opacity:.7">Slip ${fmt(-h.slippage_usd)}</span>` : ''}
        </div>`
      : '';
    return `
    <div class="hist-item">
      <div class="hist-main">
        <span class="hist-sym">${h.symbol}</span>
        <span class="hist-meta">${h.exchange} · ${h.mode || 'spot_perp'}</span>
      </div>
      <div class="hist-sub">
        <span>${hours}</span>
        <span>${pays} pagos</span>
        ${exp ? `<span>${exp}${lev}</span>` : ''}
        <span>${date}</span>
      </div>
      ${breakdown}
      <div class="hist-net" style="color:${netColor}">${sign}$${net.toFixed(2)}${h.real_roc_pct != null ? ` <span class="hist-roc" title="Rentabilidad real sobre el capital total $${(h.capital_used || 0).toFixed(0)} (spot + margen)">${fmtRealReturn(h.real_roc_pct, h.real_apr_pct)}</span>` : ''}${editedMark}${editBtn}</div>
    </div>`;
  }).join('');

  const hidden = ordered.length - visible.length;
  const isCollapsed = limit <= HISTORY_PREVIEW_COUNT;
  const actionBtn = ordered.length > HISTORY_PREVIEW_COUNT
    ? (isCollapsed
        ? `<button class="btn btn-secondary" id="hist-toggle" style="margin-top:8px;width:100%">Ver más (${hidden})</button>`
        : `<button class="btn btn-secondary" id="hist-toggle" style="margin-top:8px;width:100%">Ver menos</button>`)
    : '';
  container.innerHTML = rowsHtml + actionBtn;

  const btn = document.getElementById('hist-toggle');
  if (btn) {
    btn.addEventListener('click', () => {
      const nextLimit = isCollapsed ? ordered.length : HISTORY_PREVIEW_COUNT;
      _drawHistoryRows(container, ordered, nextLimit);
    });
  }
}

async function clearHistory(resetAll) {
  const msg = resetAll
    ? 'RESET TOTAL: Borrar historial + cerrar todas las posiciones. Continuar?'
    : 'Borrar todo el historial de posiciones cerradas?';
  if (!await showConfirm(msg)) return;
  try {
    const res = await fetch('/api/clear_history', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reset_all: resetAll }),
    });
    const data = await res.json();
    showToast(data.msg || 'Listo', 'success');
    loadPositions();
  } catch (e) {
    showToast('Error al borrar', 'error');
  }
}

// ── Config ────────────────────────────────────────────────────
async function loadConfig() {
  try {
    const res = await fetch('/api/config');
    const cfg = await res.json();
    document.getElementById('cfg-capital').value = cfg.total_capital;
    const real = cfg.capital_source === 'real';
    document.getElementById('cfg-capital-wrap').style.display = real ? 'none' : '';
    const rc = document.getElementById('cfg-capital-real');
    rc.style.display = real ? '' : 'none';
    if (real) {
      const rb = cfg.real_balances || {};
      rc.innerHTML = `Capital real (sincronizado): <strong>$${(+cfg.total_capital).toFixed(2)}</strong>
        <span style="font-size:12px;color:var(--text-secondary)">Spot $${(+rb.spot || 0).toFixed(2)} · Futuros $${(+rb.futures || 0).toFixed(2)}${rb.wallet ? ` · Wallet BSC $${(+rb.wallet).toFixed(2)}` : ''} + capital en posiciones</span>`;
    }
    document.getElementById('cfg-max-pos').value = cfg.max_positions;
    document.getElementById('cfg-alert-min').value = cfg.alert_minutes_before;
    document.getElementById('cfg-email-on').checked = cfg.email_enabled;
    document.getElementById('cfg-tg-token').value = cfg.tg_bot_token || '';
    document.getElementById('cfg-tg-chatid').value = cfg.tg_chat_id || '';
    document.getElementById('cfg-tg-actions').checked = !!cfg.tg_actions_enabled;
    document.getElementById('cfg-reb-paused').checked = !!cfg.rebalance_paused;
  } catch (e) {
    console.error('loadConfig error:', e);
  }
}

async function saveConfig() {
  const data = {
    max_positions: parseInt(document.getElementById('cfg-max-pos').value),
    alert_minutes_before: parseInt(document.getElementById('cfg-alert-min').value),
    email_enabled: document.getElementById('cfg-email-on').checked,
    tg_bot_token: document.getElementById('cfg-tg-token').value,
    tg_chat_id: document.getElementById('cfg-tg-chatid').value,
    tg_actions_enabled: document.getElementById('cfg-tg-actions').checked,
    rebalance_paused: document.getElementById('cfg-reb-paused').checked,
  };
  if (document.getElementById('cfg-capital-wrap').style.display !== 'none') {
    data.total_capital = parseFloat(document.getElementById('cfg-capital').value);
  }

  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const result = await res.json();
    document.getElementById('cfg-status').textContent = result.msg || 'Guardado';
    setTimeout(() => document.getElementById('cfg-status').textContent = '', 3000);
  } catch (e) {
    document.getElementById('cfg-status').textContent = 'Error';
  }
}

async function testEmail() {
  document.getElementById('email-status').textContent = 'Enviando...';
  document.getElementById('email-status').style.color = '#888';
  try {
    const res = await fetch('/api/test_email', { method: 'POST' });
    const data = await res.json();
    document.getElementById('email-status').textContent = data.msg;
    document.getElementById('email-status').style.color = data.ok ? '#22c55e' : '#ef4444';
  } catch (e) {
    document.getElementById('email-status').textContent = 'Error de conexion';
    document.getElementById('email-status').style.color = '#ef4444';
  }
}

// ── Force scan ────────────────────────────────────────────────
let scanPolling = null;

function setScanUI(scanning) {
  const btn = document.getElementById('btn-scan');
  const bar = document.getElementById('scan-progress');
  if (scanning) {
    btn.disabled = true;
    btn.textContent = 'Escaneando...';
    bar.style.display = 'flex';
  } else {
    btn.disabled = false;
    btn.textContent = 'Escanear';
    bar.style.display = 'none';
    if (scanPolling) { clearInterval(scanPolling); scanPolling = null; }
  }
}

async function forceScan() {
  const btn = document.getElementById('btn-scan');
  if (btn.disabled) return;
  try {
    await fetch('/api/force_scan', { method: 'POST' });
    setScanUI(true);
    // Poll every 3s until scan finishes
    scanPolling = setInterval(async () => {
      try {
        const res = await fetch('/api/opportunities');
        const data = await res.json();
        if (!data.scanning) {
          setScanUI(false);
          renderOpps(data);
          updateStatus(data);
        }
      } catch (e) {}
    }, 3000);
  } catch (e) {}
}

// ── Status bar ────────────────────────────────────────────────
function updateStatus(data) {
  if (data.status) document.getElementById('st-status').innerHTML = '<i class="status-dot"></i>' + data.status;
  if (data.scan_count !== undefined)
    document.getElementById('st-scan').textContent = 'Scan #' + data.scan_count;
  if (data.last_scan) {
    let display = data.last_scan;
    const v = Number(data.last_scan);
    if (!isNaN(v) && v > 1e9) {
      const d = new Date(v * 1000);
      display = d.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit', second:'2-digit'});
    }
    document.getElementById('st-time').textContent = display;
  }
}

// ── Audio alert ───────────────────────────────────────────────
function playBeep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.frequency.value = 800;
    gain.gain.value = 0.3;
    osc.start();
    osc.stop(ctx.currentTime + 0.3);
  } catch (e) {}
}

// ── Account & Exchange Keys (SaaS) ───────────────────────────
const EXCHANGES = ['Binance', 'Bybit', 'OKX', 'Bitget'];

async function loadAccount() {
  const el = document.getElementById('exchange-keys-list');
  if (!el) return;
  try {
    const res = await fetch('/api/account');
    if (res.status === 401) return;
    const data = await res.json();
    if (!data.ok) return;

    const keyMap = {};
    (data.exchange_keys || []).forEach(k => { keyMap[k.exchange] = k.has_key; });

    el.innerHTML = EXCHANGES.map(ex => {
      const hasKey = keyMap[ex] || false;
      const statusIcon = hasKey ? '<span style="color:var(--green)">&#10003; Configurada</span>' : '<span style="color:var(--ink-3)">No configurada</span>';
      return `
        <div class="cfg-section" style="margin:6px 0;padding:12px">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
            <strong style="font-size:12px;color:var(--ink)">${ex}</strong>
            ${statusIcon}
          </div>
          <div class="cfg-grid" style="grid-template-columns:1fr 1fr">
            <label>API Key<input type="password" id="ek-key-${ex}" class="inp" placeholder="${hasKey ? '••••••••' : 'API Key'}"></label>
            <label>API Secret<input type="password" id="ek-secret-${ex}" class="inp" placeholder="${hasKey ? '••••••••' : 'API Secret'}"></label>
            ${ex === 'OKX' || ex === 'Bitget' ? `<label>Passphrase<input type="password" id="ek-pass-${ex}" class="inp" placeholder="${hasKey ? '••••••••' : 'Passphrase'}"></label>` : ''}
          </div>
          <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
            <button class="btn btn-primary" onclick="saveExchangeKey('${ex}')" style="font-size:12px;padding:4px 12px">Guardar</button>
            ${hasKey ? `<button class="btn btn-calc" onclick="testExchangeKey('${ex}')" style="font-size:12px;padding:4px 12px">Probar conexión</button>` : ''}
            ${hasKey ? `<button class="btn btn-danger" onclick="deleteExchangeKey('${ex}')" style="font-size:12px;padding:4px 12px">Eliminar</button>` : ''}
            <span id="ek-status-${ex}" style="font-size:12px;align-self:center"></span>
          </div>
        </div>`;
    }).join('');
    // Keep the auto-execution key set in sync with what's configured.
    _cexKeys = new Set((data.exchange_keys || [])
      .filter(k => k.has_key).map(k => (k.exchange || '').toLowerCase()));
    _cexKeysLoaded = true;
    loadBinancePanel();
    loadWalletPanel();
  } catch (e) {
    console.error('loadAccount error:', e);
  }
}

async function saveExchangeKey(exchange) {
  const key = document.getElementById('ek-key-' + exchange)?.value || '';
  const secret = document.getElementById('ek-secret-' + exchange)?.value || '';
  const pass = document.getElementById('ek-pass-' + exchange)?.value || '';
  if (!key && !secret) { showToast('Ingresa al menos API Key y Secret', 'warning'); return; }
  try {
    const res = await fetch('/api/account/exchange_keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exchange, api_key: key, api_secret: secret, passphrase: pass }),
    });
    const data = await res.json();
    const warns = (data.check?.permissions?.warnings || []).join(' ');
    showToast(data.msg + (warns ? ' — ' + warns : ''), data.ok ? (warns ? 'warning' : 'success') : 'error', warns ? 9000 : 4000);
    if (data.ok) { loadAccount(); setTimeout(loadBinancePanel, 4000); }
  } catch (e) {
    showToast('Error al guardar keys', 'error');
  }
}

async function testExchangeKey(exchange) {
  const statusEl = document.getElementById('ek-status-' + exchange);
  if (statusEl) { statusEl.textContent = 'Probando…'; statusEl.style.color = '#888'; }
  try {
    const res = await fetch('/api/account/exchange_keys/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exchange }),
    });
    const data = await res.json();
    if (statusEl) {
      statusEl.style.color = data.ok ? '#22c55e' : '#ef4444';
      const bal = data.usdt_balance != null ? ` · USDT: ${(+data.usdt_balance).toFixed(2)}` : '';
      statusEl.textContent = (data.ok ? '✓ ' : '✗ ') + (data.msg || '') + (data.ok ? bal : '');
    }
    const warns = (data.permissions?.warnings || []).join(' ');
    showToast((data.msg || (data.ok ? 'Conexión OK' : 'Conexión fallida')) + (warns ? ' — ' + warns : ''),
      data.ok ? (warns ? 'warning' : 'success') : 'error', warns ? 9000 : 6000);
  } catch (e) {
    if (statusEl) { statusEl.style.color = '#ef4444'; statusEl.textContent = '✗ Error de red'; }
    showToast('Error al probar conexión', 'error');
  }
}

async function deleteExchangeKey(exchange) {
  if (!await showConfirm(`Eliminar API keys de ${exchange}?`)) return;
  try {
    const res = await fetch('/api/account/exchange_keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exchange, api_key: '', api_secret: '' }),
    });
    const data = await res.json();
    showToast(data.msg, data.ok ? 'success' : 'error');
    if (data.ok) loadAccount();
  } catch (e) {
    showToast('Error al eliminar keys', 'error');
  }
}

// ── Binance: cuenta real (sync, permisos, importar) ──────────
function _usd(v) { return v == null ? '—' : '$' + (+v).toLocaleString(undefined, { maximumFractionDigits: 2 }); }

async function loadBinancePanel() {
  const el = document.getElementById('binance-panel');
  if (!el) return;
  try {
    const res = await fetch('/api/account/binance');
    if (!res.ok) return;
    const data = await res.json();
    if (!data.connected) {
      el.innerHTML = '<span style="font-size:12px;color:var(--ink-3)">Configura tus API keys de Binance arriba para sincronizar tu cuenta.</span>';
      return;
    }
    const snap = data.snapshot;
    const d = (snap && snap.data) || {};
    const perm = d.permissions || {};
    const mode = d.account_mode || {};
    const bal = d.balances || {};
    const imp = d.importable || [];
    const drift = d.drift || [];
    const cfg = await (await fetch('/api/config')).json();
    const when = snap && snap.synced_at ? new Date(snap.synced_at * 1000).toLocaleString() : 'nunca';

    let modeHtml = '';
    if (mode.portfolio_margin) {
      modeHtml += '<div class="exec-warn">Cuenta en Portfolio Margin: basyo no opera PM (usa endpoints distintos). Desactívalo en Binance para usar la auto-ejecución.</div>';
    }
    if (mode.multi_assets) {
      modeHtml += `<div class="exec-warn">Futuros en modo Multi-Assets: solo admite margen cruzado y basyo opera en <strong>aislado</strong>.
        <button class="btn btn-danger" style="font-size:12px;padding:3px 10px;margin-left:6px" onclick="disableMultiAssets()">Desactivar Multi-Assets</button></div>`;
    }
    const permRows = (perm.errors || []).map(e => `<div class="exec-warn">${e}</div>`).join('')
      + (perm.warnings || []).map(w => `<div class="exec-note">⚠ ${w}</div>`).join('');

    el.innerHTML = `
      ${snap && !snap.ok ? `<div class="exec-warn">Último sync falló: ${snap.error || ''}</div>` : ''}
      <div class="bn-grid">
        <div><span class="label">USDT Spot libre</span><strong>${_usd(bal.spot_usdt_free)}</strong></div>
        <div><span class="label">Futuros disponible</span><strong>${_usd(bal.futures_available)}</strong></div>
        <div><span class="label">Futuros wallet</span><strong>${_usd(bal.futures_wallet)}</strong></div>
        <div><span class="label">PnL no realizado</span><strong style="color:${(bal.futures_unrealized || 0) >= 0 ? 'var(--green)' : 'var(--red)'}">${_usd(bal.futures_unrealized)}</strong></div>
        <div><span class="label">Modo posición</span><strong>${mode.hedge_mode == null ? '—' : (mode.hedge_mode ? 'Hedge' : 'One-way')}</strong></div>
        <div><span class="label">Último sync</span><strong style="font-size:12px">${when}</strong></div>
      </div>
      ${modeHtml}${permRows}
      <label class="exec-twap" style="margin-top:8px"><input type="checkbox" id="bn-auto-transfer" ${cfg.auto_transfer ? 'checked' : ''} onchange="saveAutoTransfer(this.checked)">
        Transferir USDT automáticamente entre Spot y Futuros antes de abrir (requiere permiso "Universal Transfer")</label>
      ${drift.length ? `<div style="margin-top:8px">${drift.map(x => `<div class="exec-warn">${x.symbol}: ${x.msg}</div>`).join('')}</div>` : ''}
      ${imp.length ? `
        <div style="margin-top:10px;font-size:12px;color:var(--ink)">Posiciones en Binance no seguidas por basyo</div>
        <table class="exec-table" style="margin-top:4px">
          <thead><tr><th>Símbolo</th><th>Short</th><th>Spot</th><th>Cobertura</th><th>Lev.</th><th></th></tr></thead>
          <tbody>${imp.map(p => `<tr>
            <td>${p.symbol}</td><td>${_fmtQty(p.qty)}</td><td>${_fmtQty(p.spot_held)}</td>
            <td style="color:${p.hedged_pct >= 95 ? 'var(--green)' : 'var(--red)'}">${p.hedged_pct}%</td>
            <td>x${p.leverage || '—'} ${p.margin_mode || ''}</td>
            <td><button class="btn btn-primary" style="font-size:12px;padding:2px 8px" onclick="importBinancePos('${p.symbol}')">Importar</button></td>
          </tr>`).join('')}</tbody>
        </table>` : ''}
      <div style="margin-top:10px"><button class="btn btn-calc" style="font-size:12px;padding:4px 12px" onclick="syncBinance(this)">Sincronizar ahora</button></div>`;
  } catch (e) {
    console.error('loadBinancePanel error:', e);
  }
}

async function syncBinance(btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Sincronizando…'; }
  try {
    const res = await fetch('/api/account/binance/sync', { method: 'POST' });
    const data = await res.json();
    showToast(data.ok ? 'Cuenta sincronizada' : (data.msg || 'Sync falló'), data.ok ? 'success' : 'error');
  } catch (e) { showToast('Error de red', 'error'); }
  loadBinancePanel();
}

async function disableMultiAssets() {
  if (!await showConfirm('Desactivar Multi-Assets en tus futuros de Binance? Pasará a Single-Asset (USDT como margen). Requiere no tener posiciones de futuros abiertas.')) return;
  try {
    const res = await fetch('/api/account/binance/multi_assets_off', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm: true }),
    });
    const data = await res.json();
    showToast(data.msg, data.ok ? 'success' : 'error', 7000);
    if (data.ok) setTimeout(loadBinancePanel, 1500);
  } catch (e) { showToast('Error de red', 'error'); }
}

async function importBinancePos(symbol) {
  if (!await showConfirm(`Importar ${symbol} desde Binance? basyo empezará a seguirla con funding real y podrás cerrarla en automático.`)) return;
  try {
    const res = await fetch('/api/account/binance/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol }),
    });
    const data = await res.json();
    showToast(data.msg, data.ok ? 'success' : 'error', 7000);
    if (data.ok) { loadBinancePanel(); loadPositions(); }
  } catch (e) { showToast('Error de red', 'error'); }
}

async function saveAutoTransfer(on) {
  try {
    await fetch('/api/account/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ auto_transfer: !!on }),
    });
    showToast(on ? 'Transferencia automática activada' : 'Transferencia automática desactivada', 'info');
  } catch (e) { showToast('Error de red', 'error'); }
}

// ── Wallet BSC dedicada ──────────────────────────────────────
async function loadWalletPanel() {
  const el = document.getElementById('wallet-panel');
  if (!el) return;
  try {
    const res = await fetch('/api/account/wallet');
    if (!res.ok) return;
    const data = await res.json();
    const w = data.wallet;
    const sd = (data.snapshot && data.snapshot.data) || {};
    if (w) {
      el.innerHTML = `
        <div class="bn-grid">
          <div><span class="label">Dirección</span><strong style="font-size:12px;word-break:break-all">${w.address}</strong></div>
          <div><span class="label">USDT</span><strong>${_usd(sd.usdt)}</strong></div>
          <div><span class="label">BNB (gas)</span><strong>${sd.bnb != null ? (+sd.bnb).toFixed(4) : '—'}</strong></div>
        </div>
        ${sd.bnb != null && sd.bnb < 0.005 ? '<div class="exec-warn">Poco BNB para gas: deposita al menos 0.01 BNB.</div>' : ''}
        <div style="margin-top:8px"><button class="btn btn-danger" style="font-size:12px;padding:4px 12px" onclick="deleteWallet()">Quitar wallet de basyo</button></div>`;
      return;
    }
    el.innerHTML = `
      <p style="font-size:12px;color:var(--text-secondary);line-height:1.6">
        Muchos tokens con perpetuo en Binance solo tienen spot en <strong>Binance Alpha</strong> (on-chain). Binance no ofrece API para operar Alpha,
        así que basyo compra el spot en BSC con una <strong>wallet dedicada</strong> y abre el short en Binance.</p>
      <div class="exec-warn" style="margin:6px 0">Usa una wallet NUEVA solo para basyo, con el saldo que estés dispuesto a arriesgar. Nunca tu wallet principal.
        La llave se guarda cifrada y basyo firma swaps por ti. Tú depositas y retiras los fondos.</div>
      <label style="font-size:12px">Private key (hex)<input type="password" id="wallet-pk" class="inp" placeholder="0x…"></label>
      <label class="exec-twap"><input type="checkbox" id="wallet-accept"> Entiendo el riesgo y es una wallet dedicada</label>
      <div style="margin-top:8px"><button class="btn btn-primary" style="font-size:12px;padding:4px 12px" onclick="saveWallet()">Guardar wallet</button></div>`;
  } catch (e) {
    console.error('loadWalletPanel error:', e);
  }
}

async function saveWallet() {
  const pk = document.getElementById('wallet-pk')?.value || '';
  const accept = document.getElementById('wallet-accept')?.checked;
  if (!accept) { showToast('Debes aceptar el aviso de riesgo', 'warning'); return; }
  try {
    const res = await fetch('/api/account/wallet', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ private_key: pk, accept_risk: true }),
    });
    const data = await res.json();
    showToast(data.msg, data.ok ? 'success' : 'error');
    if (data.ok) loadWalletPanel();
  } catch (e) { showToast('Error de red', 'error'); }
}

async function deleteWallet() {
  if (!await showConfirm('Quitar la wallet de basyo? Los fondos siguen en tu wallet; basyo dejará de poder operar la pierna on-chain.')) return;
  try {
    const res = await fetch('/api/account/wallet', { method: 'DELETE' });
    const data = await res.json();
    showToast(data.msg, data.ok ? 'success' : 'error');
    loadWalletPanel();
  } catch (e) { showToast('Error de red', 'error'); }
}

async function deleteAccount() {
  if (!await showConfirm('ELIMINAR CUENTA: Se borraran todos tus datos permanentemente. Continuar?')) return;
  try {
    const res = await fetch('/api/account', { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) window.location.href = '/';
    else showToast(data.msg, 'error');
  } catch (e) {
    showToast('Error al eliminar cuenta', 'error');
  }
}

// ── Auth ─────────────────────────────────────────────────────
async function doLogout() {
  try {
    await fetch('/auth/logout', { method: 'POST' });
  } catch (e) {}
  window.location.href = '/';
}

// Sesión: el HTML es estático (servicio web), así que el gate de login y el
// email se resuelven aquí. Sin sesión → landing con el modal de login abierto.
async function loadMe() {
  try {
    const res = await fetch('/auth/me');
    if (res.status === 401) { window.location.href = '/?login=1'; return; }
    const data = await res.json();
    const email = (data.user && data.user.email) || '';
    document.querySelectorAll('.js-user-email').forEach(el => { el.textContent = email; });
  } catch (e) { /* non-fatal */ }
}

// ── Init ──────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  loadMe();
  refresh();
  // Mark first render done after initial load completes
  setTimeout(() => { _isFirstRender = false; }, 2000);
  startRefresh();
  loadFilters();
  loadUserKeys();
  resumeActiveJob();
  loadExchangeStatus();
  setInterval(loadExchangeStatus, 300000);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeModal();
  });
});

// ── Informes mensuales (cada usuario = un inversor) ───────────
// El backend arma los números (/api/reports/monthly); el PDF se genera aquí con
// jsPDF (cargado bajo demanda) para no sumar dependencias ni RAM al servidor.
const MONTHS_ES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
  'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];
let _report = null;
let _reportChart = null;

function monthLabel(m) {
  const [y, mm] = m.split('-').map(Number);
  return `${MONTHS_ES[mm - 1]} ${y}`;
}

async function loadReportMonths() {
  const sel = document.getElementById('report-month');
  if (!sel || sel.options.length) return;   // solo la primera vez (refresh cada 30 s)
  try {
    const r = await (await fetch('/api/reports/months')).json();
    const months = r.months || [];
    sel.innerHTML = months.map(m => `<option value="${m}">${monthLabel(m)}</option>`).join('');
    if (months.length) loadReport();
    else document.getElementById('report-preview').innerHTML = '<div class="empty-sub">Sin actividad todavía</div>';
  } catch (e) {
    document.getElementById('report-preview').innerHTML = '<div class="empty-sub">Error cargando meses</div>';
  }
}

async function loadReport() {
  const month = document.getElementById('report-month').value;
  const el = document.getElementById('report-preview');
  const btn = document.getElementById('report-pdf-btn');
  btn.disabled = true;
  el.innerHTML = '<div class="empty-sub">Calculando…</div>';
  try {
    const r = await (await fetch('/api/reports/monthly?month=' + encodeURIComponent(month))).json();
    if (!r.ok) throw new Error(r.msg || 'error');
    _report = r.report;
    el.innerHTML = renderReportPreview(_report);
    btn.disabled = false;
  } catch (e) {
    _report = null;
    el.innerHTML = `<div class="empty-sub">No se pudo generar: ${escapeHtml(e.message)}</div>`;
  }
}

const usd = (v, sign = false) => v == null ? '—'
  : `${v < 0 ? '-' : (sign && v > 0 ? '+' : '')}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const pct = (v, d = 2, sign = true) => v == null ? '—' : `${sign && v > 0 ? '+' : ''}${v.toFixed(d)}%`;

// Textos del informe: los mismos en la vista previa y en el PDF, sin jerga.
function reportStartLabel(c) {
  if (c.source === 'deployed') return 'Capital invertido en promedio';
  return c.start_estimated ? 'Capital inicial (estimado)' : 'Empezaste el mes con';
}

function reportKpis(R) {
  const n = R.pnl.net, y = R.month.slice(0, 4);
  return [
    { label: reportStartLabel(R.capital), value: usd(R.capital.start),
      sub: R.capital.source === 'deployed' ? 'sin registro diario' : R.capital.start_estimated ? 'según el registro más cercano'
        : `${R.partial_month ? 'hoy' : 'al cierre'}: ${usd(R.capital.end)}`, v: null },
    { label: n < 0 ? 'Perdiste' : 'Ganaste', value: usd(Math.abs(n)), sub: 'después de comisiones', v: n },
    { label: 'Rentabilidad del mes', value: pct(R.return_pct), sub: 'sobre el capital inicial', v: R.return_pct },
    { label: `En lo que va de ${y}`, value: pct(R.ytd.return_pct),
      sub: usd(R.ytd.net, true) + (R.ytd.estimated ? ' · estimado' : ''), v: R.ytd.return_pct },
  ];
}

function reportBreakdown(R) {
  return [['Cobros por financiación (funding)', R.pnl.funding], ['Compra y venta (diferencia de precios)', R.pnl.price],
    ['Comisiones', R.pnl.fees], [R.pnl.net < 0 ? 'Pérdida del mes' : 'Ganancia del mes', R.pnl.net]];
}

function reportSummary(R) {
  const s = [];
  if (R.n_positions) {
    const won = Math.round(R.n_closed * (R.win_rate_pct || 0) / 100);
    s.push(`${R.partial_month ? `Mes en curso (${R.days.toFixed(0)} días). ` : ''}Tuviste ${R.n_positions} ${R.n_positions === 1 ? 'posición' : 'posiciones'}`
      + (R.n_closed ? ` y cerraste ${R.n_closed}: ${won} con ganancia y ${R.n_closed - won} sin ganancia.` : '; no cerraste ninguna.'));
  } else s.push('No tuviste posiciones este mes.');
  for (const x of R.exceptional) {
    s.push(`Incluye una operación excepcional: ${x.symbol} dejó ${usd(x.price, true)} en compra y venta. No esperes que se repita.`);
  }
  if (R.capital_change_unexplained != null) {
    const d = R.capital_change_unexplained;
    s.push(`Tu capital ${d > 0 ? 'subió' : 'bajó'} ${usd(Math.abs(d))} por algo distinto al resultado del mes, como un aporte, un retiro o un ajuste de saldo. `
      + 'La rentabilidad no lo tiene en cuenta.');
  }
  for (const x of R.excluded) {
    s.push(`No se cuenta un cobro de ${usd(x.usd)} en ${x.symbol} (${x.date}), ni en el mes ni en el año: es un registro erróneo.`);
  }
  return s.join(' ');
}

function reportExpectationText(R) {
  const e = R.expectation;
  let s = 'Próximos 30 días: ' + (e.next_30d_usd != null
    ? `el modelo estima ${usd(e.next_30d_usd, true)} (${pct(e.next_30d_pct)} de tu capital) con ${e.positions_with_outlook === 1 ? 'la posición abierta' : `las ${e.positions_with_outlook} posiciones abiertas`}. Es una estimación, no una garantía.`
    : 'no hay posiciones abiertas con estimación del modelo.');
  const o = e.own_range_pct;
  if (o) s += o.months === 1 ? ` Tu mes anterior con actividad rindió ${pct(o.median)}.`
    : ` En tus últimos ${o.months} meses con actividad, la rentabilidad mensual estuvo entre ${pct(o.min)} y ${pct(o.max)}.`;
  return s;
}

function reportMethodNote(R) {
  const c = R.capital;
  return 'Cómo se calcula: rentabilidad = resultado del mes / '
    + (c.source === 'deployed' ? 'capital invertido en promedio, porque no hay registro diario de tu capital. '
      : 'capital con el que empezaste el mes' + (c.start_estimated ? ' (estimado con el registro más cercano). ' : '. '))
    + 'El acumulado del año encadena los meses. Los cobros cuentan el día en que se pagan; la compra y venta, al cerrar la posición. '
    + 'A 1x, cerca de la mitad del capital compra el token y la otra mitad respalda el short. '
    + 'Los resultados pasados no garantizan los futuros.';
}

function reportOpenText(R) {
  if (R.open_now.unrealized_price_pnl == null) return '';
  return `Posiciones abiertas hoy: ${R.open_now.count} (${usd(R.open_now.capital)}). Si las cerraras ahora, la compra y venta dejaría `
    + `${usd(R.open_now.unrealized_price_pnl, true)}; no está incluido arriba.`;
}

function renderReportPreview(R) {
  const cls = v => v > 0 ? 'kpi-positive' : (v < 0 ? 'kpi-negative' : '');
  const rows = R.positions.map(p => `<tr><td>${escapeHtml(p.symbol)}</td><td>${p.opened}</td><td>${p.closed || 'abierta'}</td>
    <td>${usd(p.capital)}</td><td>${p.days_in_month}</td><td style="color:${p.net >= 0 ? 'var(--green)' : 'var(--red)'}">${usd(p.net, true)}</td>
    <td>${pct(p.roc_pct)}</td></tr>`).join('');
  return `
    <div class="earnings-kpis report-kpis">
      ${reportKpis(R).map(k => `<div class="kpi-card ${cls(k.v)}"><div class="kpi-label">${k.label}</div><div class="kpi-value">${k.value}</div>
        <div class="kpi-sub">${k.sub}</div></div>`).join('')}
    </div>
    <div class="report-table-wrap"><table class="report-table report-breakdown"><thead><tr><th>De dónde salió</th><th>USD</th></tr></thead><tbody>
      ${reportBreakdown(R).map(([l, v], i, a) => `<tr><td>${i === a.length - 1 ? `<b>${l}</b>` : l}</td><td>${i === a.length - 1 ? `<b>${usd(v, true)}</b>` : usd(v, true)}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="report-summary">${escapeHtml(reportSummary(R))}</p>
    ${reportOpenText(R) ? `<p class="report-note">${escapeHtml(reportOpenText(R))}</p>` : ''}
    <p class="report-note">${escapeHtml(reportExpectationText(R))}</p>
    <p class="report-note">${escapeHtml(reportMethodNote(R))}</p>
    ${rows ? `<div class="report-table-wrap"><table class="report-table"><thead><tr><th>Símbolo</th><th>Apertura</th><th>Cierre</th><th>Invertido</th><th>Días</th><th>Resultado</th><th>Rent.</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}`;
}

function _loadScript(src) {
  return new Promise((ok, fail) => {
    if (document.querySelector(`script[src="${src}"]`)) return ok();
    const s = document.createElement('script');
    s.src = src; s.onload = ok; s.onerror = () => fail(new Error('No se pudo cargar ' + src));
    document.head.appendChild(s);
  });
}

// Fuentes estándar de jsPDF = WinAnsi: sin "−", "≈", "…", "—".
const _pdfTxt = s => String(s).replace(/[−–—]/g, '-').replace(/≈/g, '~').replace(/…/g, '...');

function _reportChartImage(R) {
  const cv = document.getElementById('report-chart');
  cv.width = 1000; cv.height = 300;
  if (_reportChart) _reportChart.destroy();
  _reportChart = new Chart(cv, {
    type: 'bar',
    data: {
      labels: R.daily.map(d => d.date.slice(8)),
      datasets: [{ data: R.daily.map(d => d.net), backgroundColor: R.daily.map(d => d.net >= 0 ? '#16a34a' : '#dc2626') }],
    },
    options: {
      animation: false, responsive: false, devicePixelRatio: 2,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: '#444', font: { size: 14 } }, grid: { display: false } },
        y: { ticks: { color: '#444', font: { size: 14 }, callback: v => '$' + v }, grid: { color: '#e5e7eb' } },
      },
    },
    plugins: [{ id: 'bg', beforeDraw: c => { const x = c.ctx; x.save(); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.restore(); } }],
  });
  return cv.toDataURL('image/png');
}

async function downloadReportPdf() {
  if (!_report) return;
  const btn = document.getElementById('report-pdf-btn');
  btn.disabled = true;
  try {
    await _loadScript('https://cdn.jsdelivr.net/npm/jspdf@2.5.2/dist/jspdf.umd.min.js');
    await _loadScript('https://cdn.jsdelivr.net/npm/jspdf-autotable@3.8.4/dist/jspdf.plugin.autotable.min.js');
    buildReportPdf(_report).save(`basyo_informe_${_report.month}.pdf`);
    showToast('Informe descargado', 'success');
  } catch (e) {
    showToast('Error generando PDF: ' + e.message, 'error');
  } finally {
    btn.disabled = false;
  }
}

function buildReportPdf(R) {
  const { jsPDF } = window.jspdf;
  const doc = new jsPDF({ unit: 'mm', format: 'a4' });
  const T = _pdfTxt, W = 210, M = 14;
  const green = [22, 163, 74], red = [220, 38, 38], ink = [17, 24, 39], mute = [107, 114, 128];
  const col = v => (v == null || v === 0) ? ink : (v > 0 ? green : red);

  // Encabezado
  doc.setFillColor(17, 19, 24); doc.rect(0, 0, W, 30, 'F');
  doc.setTextColor(255); doc.setFont('helvetica', 'bold'); doc.setFontSize(18);
  doc.text('basyo', M, 13);
  doc.setFontSize(11); doc.setFont('helvetica', 'normal');
  doc.text(T('Informe mensual - ' + monthLabel(R.month) + (R.partial_month ? ' (parcial)' : '')), M, 21);
  doc.setFontSize(8);
  doc.text(T(`Inversor: ${R.investor.email}`), W - M, 13, { align: 'right' });
  doc.text(T(`Generado: ${R.generated_at.slice(0, 16).replace('T', ' ')} UTC`), W - M, 21, { align: 'right' });

  // KPIs
  const kpis = reportKpis(R).map(k => [k.label, k.value, k.sub, k.v]);
  const bw = (W - 2 * M - 9) / 4;
  kpis.forEach(([lab, val, sub, v], i) => {
    const x = M + i * (bw + 3), y0 = 36;
    doc.setDrawColor(229, 231, 235); doc.setFillColor(249, 250, 251); doc.roundedRect(x, y0, bw, 24, 2, 2, 'FD');
    doc.setFontSize(7.5); doc.setTextColor(...mute); doc.text(T(lab), x + 3, y0 + 6);
    doc.setFontSize(14); doc.setFont('helvetica', 'bold'); doc.setTextColor(...col(v)); doc.text(T(val), x + 3, y0 + 14);
    doc.setFont('helvetica', 'normal'); doc.setFontSize(7); doc.setTextColor(...mute);
    doc.text(doc.splitTextToSize(T(sub), bw - 6), x + 3, y0 + 19.5);
  });

  // Resumen
  let y = 68;
  doc.setTextColor(...ink); doc.setFontSize(9.5);
  const sum = doc.splitTextToSize(T(reportSummary(R)), W - 2 * M);
  doc.text(sum, M, y); y += sum.length * 4.6 + 3;

  // Desglose
  doc.autoTable({
    startY: y, margin: { left: M, right: M, bottom: 20 }, theme: 'plain', styles: { fontSize: 8.5, cellPadding: 1.2 },
    head: [['De dónde salió', 'USD']].map(r => r.map(T)), headStyles: { fontStyle: 'bold', textColor: ink },
    body: reportBreakdown(R).map(([l, v]) => [T(l), T(usd(v, true))]),
    columnStyles: { 1: { halign: 'right' } },
    didParseCell: d => { if (d.section === 'body' && d.row.index === 3) d.cell.styles.fontStyle = 'bold'; },
    tableWidth: 100,
  });
  y = doc.lastAutoTable.finalY + 4;

  // Gráfica diaria
  const ch = (W - 2 * M) * 0.3;
  doc.setFontSize(9); doc.setFont('helvetica', 'bold'); doc.text(T('Resultado por día (USD)'), M, y);
  doc.setFont('helvetica', 'normal');
  doc.addImage(_reportChartImage(R), 'PNG', M, y + 2, W - 2 * M, ch);
  y += 2 + ch + 5;

  // Posiciones
  if (R.positions.length) {
    doc.autoTable({
      startY: y, margin: { left: M, right: M, bottom: 20 }, styles: { fontSize: 7.5, cellPadding: 1.3 },
      headStyles: { fillColor: [17, 19, 24] },
      head: [['Símbolo', 'Apertura', 'Cierre', 'Invertido', 'Días', 'Cobros', 'Compra/venta', 'Comisiones', 'Resultado', 'Rent.'].map(T)],
      body: R.positions.map(p => [p.symbol, p.opened, p.closed || 'abierta', usd(p.capital), p.days_in_month,
        usd(p.funding, true), usd(p.price, true), usd(p.fees, true), usd(p.net, true), pct(p.roc_pct)].map(T)),
      columnStyles: Object.fromEntries([3, 4, 5, 6, 7, 8, 9].map(i => [i, { halign: 'right' }])),
      didParseCell: d => {
        if (d.section === 'body' && (d.column.index === 8 || d.column.index === 9)) d.cell.styles.textColor = col(R.positions[d.row.index].net);
      },
    });
    y = doc.lastAutoTable.finalY + 5;
  }

  // Expectativas
  const e = R.expectation;
  const lines = [reportExpectationText(R), 'Como referencia, ' + e.reference];
  if (reportOpenText(R)) lines.push(reportOpenText(R));
  if (y > 245) { doc.addPage(); y = 20; }
  doc.setFontSize(9); doc.setFont('helvetica', 'bold'); doc.setTextColor(...ink); doc.text(T('Qué esperar'), M, y);
  doc.setFont('helvetica', 'normal'); doc.setFontSize(8.5); y += 4.5;
  lines.forEach(l => { const t = doc.splitTextToSize(T('- ' + l), W - 2 * M); doc.text(t, M, y); y += t.length * 4 + 0.8; });

  // Nota metodológica (pie de la primera página)
  const note = reportMethodNote(R);
  doc.setPage(1);
  doc.setFontSize(7); doc.setTextColor(...mute);
  doc.text(doc.splitTextToSize(T(note), W - 2 * M), M, 282);
  return doc;
}
