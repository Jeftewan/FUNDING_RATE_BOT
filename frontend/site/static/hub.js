/* Marco del hub: módulos, tema, formato, gráfico de líneas, diálogos e Inicio. Usa showToast y escapeHtml de app.js. */
const H = (() => {
  const nf = (d, sign) => new Intl.NumberFormat('es-CO', { minimumFractionDigits: d, maximumFractionDigits: d, signDisplay: sign ? 'exceptZero' : 'auto' });
  const ok = v => v !== null && v !== undefined && Number.isFinite(Number(v));
  const z = (v, d) => Math.abs(v) < .5 * 10 ** -d ? 0 : v;                 // sin «−0,00»
  const usd = (v, d = 2, sign = false) => ok(v) ? nf(d, sign).format(z(v, d)) + ' USD' : 'Sin dato';
  const pct = (v, d = 1, sign = false) => ok(v) ? nf(d, sign).format(z(v * 100, d)) + ' %' : 'Sin dato';
  const num = (v, d = 2) => ok(v) ? nf(d).format(z(v, d)) : 'Sin dato';
  const big = v => ok(v) ? new Intl.NumberFormat('es-CO', { notation: 'compact', maximumFractionDigits: 1 }).format(v) : 'Sin dato';
  const cls = v => !ok(v) || Math.abs(v) < .005 ? '' : v > 0 ? 'pos' : 'neg';
  const when = (ts, o = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) => ts ? new Date(ts * 1000).toLocaleString('es-CO', o) : 'Sin dato';
  const span = s => s < 5400 ? `${Math.max(1, Math.round(s / 60))} min` : s < 129600 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} días`;
  const ago = ts => ts ? 'hace ' + span(Date.now() / 1000 - ts) : 'nunca';
  const esc = s => escapeHtml(String(s ?? ''));

  async function get(url) {
    const r = await fetch(url);
    if (r.status === 401) { location.href = '/?login=1'; throw new Error('Sesión vencida'); }
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.msg || `El servidor respondió ${r.status}`);
    return d;
  }
  async function send(url, body = {}, method = 'POST') {
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.msg || `El servidor respondió ${r.status}`);
    return d;
  }
  const loading = `<div class="panel stack" aria-busy="true"><div class="sk" style="width:40%"></div><div class="sk big"></div></div>`;
  const failed = (e, retry) => `<div class="panel empty" role="alert"><strong>No se pudo cargar</strong>${esc(e.message)}<div style="margin-top:12px"><button class="btn small" onclick="${retry}">Reintentar</button></div></div>`;
  /* Repinta solo si cambió: no roba el foco ni mueve la página */
  function paint(el, html) {
    if (!el || el._h === html) return false;
    const f = document.activeElement, key = f && el.contains(f) ? f.dataset.k : null;
    el._h = html; el.innerHTML = html;
    if (key) el.querySelector(`[data-k="${CSS.escape(key)}"]`)?.focus();
    return true;
  }

  /* Líneas en una sola unidad (USD). series: [{name, color, pts: [[ts, v]]}] */
  function lines(el, series, label) {
    series = series.filter(s => s.pts.length > 1);
    if (!el) return;
    if (!series.length) { el.innerHTML = '<div class="empty">La curva aparece cuando haya al menos dos horas de datos.</div>'; return; }
    const W = Math.max(280, el.clientWidth || 600), HT = 220, L = 58, R = 8, T = 10, B = 26;
    const all = series.flatMap(s => s.pts), xs = all.map(p => p[0]), ys = all.map(p => p[1]).concat(0);
    const x0 = Math.min(...xs), x1 = Math.max(...xs);
    let y0 = Math.min(...ys), y1 = Math.max(...ys);
    const raw = (y1 - y0 || 1) / 4, mag = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 2.5, 5, 10].map(k => k * mag).find(k => k >= raw);
    y0 = Math.floor(y0 / st) * st; y1 = Math.ceil(y1 / st) * st; if (y0 === y1) y1 += st;
    const X = t => L + (t - x0) / (x1 - x0 || 1) * (W - L - R), Y = v => T + (y1 - v) / (y1 - y0) * (HT - T - B);
    const dec = st >= 1 ? 0 : st >= .1 ? 1 : 2;
    let g = '';
    for (let v = y0; v <= y1 + st / 2; v += st) g += `<line class="${Math.abs(v) < st / 1e6 ? 'zero' : 'grid'}" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${num(v, dec)}</text>`;
    const day = (x1 - x0) > 2 * 86400, n = W < 480 ? 2 : 4;
    for (let i = 0; i <= n; i++) { const t = x0 + (x1 - x0) * i / n; g += `<text x="${X(t)}" y="${HT - 6}" text-anchor="${i === 0 ? 'start' : i === n ? 'end' : 'middle'}">${when(t, day ? { day: 'numeric', month: 'short' } : { hour: '2-digit', minute: '2-digit' })}</text>`; }
    el.innerHTML = (series.length > 1 ? `<div class="legend">${series.map(s => `<span><i class="key" style="background:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>` : '')
      + `<div class="plot" style="position:relative"><svg viewBox="0 0 ${W} ${HT}" role="img" aria-label="${esc(label)}" tabindex="0">${g}${series.map(s => `<path class="ln" stroke="${s.color}" d="M${s.pts.map(p => X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join('L')}"/>`).join('')}<g class="hv" hidden><line class="cross" y1="${T}" y2="${HT - B}"/>${series.map(s => `<circle r="4.5" fill="${s.color}" stroke="var(--surface)" stroke-width="2"/>`).join('')}</g></svg><div class="tip" hidden></div></div>`;
    const svg = el.querySelector('svg'), hv = el.querySelector('.hv'), tip = el.querySelector('.tip');
    const main = series.reduce((a, b) => b.pts.length > a.pts.length ? b : a).pts;
    const near = (p, t) => p.reduce((a, b) => Math.abs(b[0] - t) < Math.abs(a[0] - t) ? b : a);
    let idx = main.length - 1;
    const show = t => {
      const q = series.map(s => near(s.pts, t)), x = X(q[0][0]);
      hv.removeAttribute('hidden'); tip.hidden = false;
      hv.querySelector('line').setAttribute('x1', x); hv.querySelector('line').setAttribute('x2', x);
      hv.querySelectorAll('circle').forEach((c, i) => { c.setAttribute('cx', X(q[i][0])); c.setAttribute('cy', Y(q[i][1])); });
      tip.innerHTML = `<div class="dim">${when(q[0][0])}</div>` + series.map((s, i) => `<div><i class="key" style="background:${s.color}"></i>${esc(s.name)} <b class="num">${usd(q[i][1], 2, true)}</b></div>`).join('');
      const px = x / W * svg.clientWidth; tip.style.left = Math.min(Math.max(0, px + 12), svg.clientWidth - tip.offsetWidth) + 'px';
      if (px + 12 + tip.offsetWidth > svg.clientWidth) tip.style.left = Math.max(0, px - 12 - tip.offsetWidth) + 'px';
    };
    const hide = () => { hv.setAttribute('hidden', ''); tip.hidden = true; };
    svg.addEventListener('pointermove', e => { const r = svg.getBoundingClientRect(); show(x0 + ((e.clientX - r.left) / r.width * W - L) / (W - L - R) * (x1 - x0)); });
    svg.addEventListener('pointerleave', hide); svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', e => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!d) return; e.preventDefault(); idx = Math.min(main.length - 1, Math.max(0, idx + d)); show(main[idx][0]); });
  }

  function dialog(html) {
    const d = document.createElement('dialog');
    d.className = 'dlg'; d.innerHTML = `<div class="in">${html}</div>`;
    const t = d.querySelector('h2'); if (t) { t.id = 'dlg-t'; d.setAttribute('aria-labelledby', 'dlg-t'); }
    const back = document.activeElement;
    d.addEventListener('click', e => { if (e.target === d || e.target.closest('[data-x]')) d.close(); });
    d.addEventListener('close', () => { d.remove(); back?.focus?.(); });
    document.body.append(d); d.showModal();
    return d;
  }
  /* Botón que espera: no se puede pulsar dos veces y dice qué pasa */
  async function busy(btn, text, fn) {
    const old = btn.textContent; btn.disabled = true; btn.textContent = text;
    try { return await fn(); } catch (e) { const er = btn.closest('dialog')?.querySelector('.err'); if (er) er.textContent = e.message; else showToast(e.message, 'error'); }
    finally { btn.disabled = false; btn.textContent = old; }
  }

  // ── Módulos y rutas (#inicio, #funding/positions, #yield/pools, #cuenta/config) ──
  const MODS = { inicio: null, funding: ['opportunities', 'positions', 'reports'], yield: ['resumen', 'pools', 'posiciones', 'actividad', 'ajustes'], cuenta: ['config', 'account', 'help'] };
  const last = { funding: 'opportunities', yield: 'resumen', cuenta: 'config' };
  let mod = null;
  function go(m, sub) {
    if (!(m in MODS)) m = 'inicio';
    if (MODS[m]) { sub = MODS[m].includes(sub) ? sub : last[m]; last[m] = sub; }
    const changed = m !== mod; mod = m;
    document.querySelectorAll('.main > section').forEach(s => { s.hidden = s.id !== 'm-' + m; });
    document.querySelectorAll('[data-mod]').forEach(b => b.dataset.mod === m ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
    const h = '#' + m + (MODS[m] ? '/' + sub : '');
    if (location.hash !== h) history.pushState(null, '', h);
    if (m === 'funding' || m === 'cuenta') { if (currentTab !== sub || changed) switchTab(sub); }
    else if (m === 'yield') Y.show(sub);
    else home();
    if (changed) window.scrollTo(0, 0);
    document.title = { inicio: 'Inicio', funding: 'Funding', yield: 'Yield', cuenta: 'Cuenta' }[m] + ' · Basyo';
  }
  const route = () => { const [m, s] = location.hash.slice(1).split('/'); go(m || 'inicio', s); };
  const at = m => mod === m && !document.hidden;

  function theme(t) {
    if (t) { localStorage.setItem('basyo_theme', t); document.documentElement.dataset.theme = t; }
    const dark = document.documentElement.dataset.theme === 'dark';
    document.querySelectorAll('[data-theme-btn]').forEach(b => { b.setAttribute('aria-label', dark ? 'Usar tema claro' : 'Usar tema oscuro'); b.innerHTML = dark ? '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>' : '<svg viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg>'; });
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
  }

  // ── Inicio ──
  const yieldValue = y => { const f = y?.funds; return !y || y.status === 'off' ? 0 : (f ? f.usdc + f.usdt + f.lent : 0) + y.used; };
  async function home() {
    const el = document.getElementById('home');
    if (!el._h) el.innerHTML = loading;
    let d; try { d = await get('/api/hub/summary'); } catch (e) { el._h = ''; el.innerHTML = failed(e, 'H.home()'); return; }
    const f = d.funding, y = d.yield && d.yield.status !== 'off' ? d.yield : null, p = d.paper;
    const total = (f.total || 0) + yieldValue(y), net = f.net_30d + (y ? y.pnl : 0);
    let acc = 0; const fs = (f.series || []).filter(x => x.date).map(x => [new Date(x.date + 'T00:00:00Z').getTime() / 1000, acc += x.net || 0]);
    const html = `<div class="mod-head"><h1>Inicio</h1></div><div class="stack">
      <div class="panel"><div class="head-row"><div><div class="dim">Capital en Basyo</div><div class="hero-num">${usd(total, 0)}</div></div>
        <dl class="figs" style="grid-template-columns:repeat(2,auto)"><div><dt>Hoy</dt><dd class="${cls(f.today + (y ? y.pnl_day : 0))}">${usd(f.today + (y ? y.pnl_day : 0), 2, true)}</dd></div><div><dt>Neto, 30 días</dt><dd class="${cls(net)}">${usd(net, 2, true)}</dd></div></dl></div></div>
      <div class="mods">
        <button class="panel mod-card" data-k="c-f" onclick="H.go('funding','positions')"><span class="name">Funding <span class="tag ${f.open ? 'on' : ''}">${f.open ? f.open + (f.open === 1 ? ' posición' : ' posiciones') : 'Sin posiciones'}</span></span>
          <span class="dim">Cobra la tasa de los perpetuos con el precio cubierto</span>
          <dl class="figs"><div><dt>Capital en uso</dt><dd>${usd(f.capital, 0)}</dd></div><div><dt>Neto, 30 días</dt><dd class="${cls(f.net_30d)}">${usd(f.net_30d, 2, true)}</dd></div></dl></button>
        <button class="panel mod-card" data-k="c-y" onclick="H.go('yield','resumen')"><span class="name">Yield ${y ? `<span class="tag ${y.status === 'on' ? 'on' : 'hold'}">${y.status === 'on' ? 'Activo' : 'En pausa'}</span>` : '<span class="tag">En papel</span>'}</span>
          <span class="dim">Cobra comisiones de pools con el precio cubierto</span>
          <dl class="figs"><div><dt>${y ? 'Capital en uso' : 'Cartera de papel'}</dt><dd>${usd((y || p || {}).used, 0)}</dd></div><div><dt>${y ? 'Resultado' : 'Resultado en papel'}</dt><dd class="${cls((y || p || {}).pnl)}">${usd((y || p || {}).pnl, 2, true)}</dd></div></dl></button>
      </div>
      <div class="panel"><h2>Resultado acumulado, 30 días</h2><div class="chart" id="home-chart" data-n="${fs.length + (y ? y.series.length : 0)}"></div></div></div>`;
    if (paint(el, html)) lines(document.getElementById('home-chart'), [{ name: 'Funding', color: 'var(--s-funding)', pts: fs }, ...(y ? [{ name: 'Yield', color: 'var(--s-yield)', pts: y.series }] : [])], 'Resultado acumulado por módulo en los últimos 30 días');
  }

  document.addEventListener('DOMContentLoaded', () => {
    theme(); route();
    addEventListener('popstate', route); addEventListener('hashchange', route);
    document.addEventListener('click', e => { const m = e.target.closest('[data-mod]'); if (m) go(m.dataset.mod); if (e.target.closest('[data-theme-btn]')) theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); });
    setInterval(() => { if (at('inicio')) home(); else if (at('yield')) Y.refresh(); }, 15000);
    let t; addEventListener('resize', () => { clearTimeout(t); t = setTimeout(() => { const h = document.getElementById('home'); if (at('inicio')) { h._h = ''; home(); } else if (at('yield')) Y.redraw(); }, 200); });
  });
  return { usd, pct, num, big, cls, when, span, ago, esc, get, send, loading, failed, paint, lines, dialog, busy, go, home, last };
})();
