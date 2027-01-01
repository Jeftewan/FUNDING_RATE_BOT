/* Módulo Yield: resumen, pools, posiciones, actividad y ajustes. Ningún botón ejecuta: deja el pedido y el motor lo atiende. */
const Y = (() => {
  const { usd, pct, num, big, cls, when, span, ago, esc, get, send, loading, failed, paint, lines, dialog, busy } = H;
  const SCOPES = { real: 'Real', C1: 'Papel: prudente', R6: 'Papel: amplia' };
  let tab = 'resumen', scope = null, sum = null, only = true;
  const el = () => document.getElementById('yield-body');
  const CHECK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 13l4 4 10-11"/></svg>', RING = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/></svg>';
  const acc = () => scope === 'real' ? sum.real : sum.paper.find(p => p.rule === scope);

  async function load() {
    sum = await get('/api/yield/summary');
    if (!scope) scope = sum.real && sum.real.status !== 'off' ? 'real' : 'C1';
    head();
  }
  function head() {
    const r = sum.real, on = r?.status;
    paint(document.getElementById('yield-acts'), on === 'on' ? '<span class="tag on">Activo con dinero real</span><button class="btn small" data-k="pause" onclick="Y.pause()">Pausar</button>'
      : on === 'paused' ? '<span class="tag hold">En pausa</span><button class="btn small btn-primary" data-k="res" onclick="Y.activate()">Reanudar</button>'
      : '<span class="tag">Solo en papel</span><button class="btn small btn-primary" data-k="act" onclick="Y.activate()">Activar con dinero real</button>');
  }
  const seg = () => `<div class="seg" role="group" aria-label="Cartera">${Object.entries(SCOPES).map(([k, v]) => `<button data-k="s-${k}" aria-pressed="${scope === k}" onclick="Y.setScope('${k}')">${v}</button>`).join('')}</div>`;

  async function show(t) {
    tab = t;
    document.querySelectorAll('#yield-tabs button').forEach(b => b.setAttribute('aria-selected', b.dataset.t === t));
    el()._h = ''; el().innerHTML = loading;
    await refresh(true);
  }
  async function refresh(first) {
    const mine = tab;
    try { await load(); await VIEW[mine](mine); }
    catch (e) { if (first && mine === tab) el().innerHTML = failed(e, `Y.show('${mine}')`); }
  }

  /* ── La regla del rango: dónde está el precio entre los dos bordes ── */
  function gauge(p) {
    if (!p.px0 || !p.px || !p.width) return '';
    const x = Math.log(p.px / p.px0), w = p.width, stop = p.stop ? Math.log(p.stop / p.px0) : null;
    const lim = Math.max(1.55 * w, Math.abs(x) * 1.08, (stop || 0) * 1.08), at = v => Math.min(99, Math.max(1, (v + lim) / (2 * lim) * 100));
    const inside = Math.abs(x) < w;
    const say = `Precio ${num(p.px)}, ${inside ? 'dentro' : 'fuera'} del rango de ${num(p.px0 * Math.exp(-w))} a ${num(p.px0 * Math.exp(w))}`;
    return `<div class="gauge" role="img" aria-label="${say}"><div class="rail"></div><div class="band" style="left:${at(-w)}%;width:${at(w) - at(-w)}%"></div>
      <i class="edge" style="left:${at(-w)}%"></i><i class="edge" style="left:${at(w)}%"></i>${stop ? `<i class="stop" style="left:${at(stop)}%"></i>` : ''}<i class="mark" style="left:${at(x)}%"></i>
      <span class="now" style="left:${Math.min(90, Math.max(10, at(x)))}%">${num(p.px)}${inside ? '' : ' fuera'}</span><span class="lab" style="left:${at(-w)}%">${num(p.px0 * Math.exp(-w))}</span><span class="lab" style="left:${at(w)}%">${num(p.px0 * Math.exp(w))}</span></div>`;
  }
  function parts(p) {
    const q = p.parts; if (!q) return '';
    const rows = [['Comisiones', q.fees], ['Precio del LP', q.price], ['Short', q.short], ['Funding', q.funding], ['Costos', q.costs]], m = Math.max(...rows.map(r => Math.abs(r[1])), .01);
    return `<dl class="parts">${rows.map(([n, v]) => `<div><dt>${n}</dt><i aria-hidden="true"><b class="${v >= 0 ? 'p' : 'n'}" style="width:${Math.abs(v) / m * 49}%"></b></i><dd>${num(v)}</dd></div>`).join('')}</dl>`;
  }
  const STEP = { withdraw: 'Retirar de Kamino', buy: 'Comprar token', short: 'Abrir short', lp: 'Aportar al pool', unlp: 'Retirar del pool', sell: 'Vender token', cover0: 'Recomprar short' };
  function steps(p) {
    if (p.status === 'open') return '';
    const plan = p.status === 'opening' ? ['buy', 'short', 'lp'] : ['unlp', 'sell', 'cover0'], st = Object.fromEntries(p.steps.map(s => [s.key, s.state]));
    const now = plan.find(k => st[k] !== 'ok');
    return `<ol class="steps" aria-label="Avance">${plan.map(k => `<li class="${st[k] === 'ok' ? 'ok' : k === now ? 'now' : ''}">${STEP[k]}${st[k] === 'ok' ? ', hecho' : k === now ? ', en curso' : ''}</li>`).join('')}</ol>`;
  }
  function card(p) {
    const real = scope === 'real';
    return `<article class="panel"><div class="pos-head"><div><h3>${esc(p.sym)}/USDC</h3><div class="sub">${esc(p.venue === 'orca' ? 'Orca' : 'Raydium')}, ${usd(p.size, 0)} en el pool, short a ${p.leverage}x, abierta ${ago(p.opened_at)}</div></div>
      <div class="pos-net ${cls(p.pnl)}">${usd(p.pnl, 2, true)}<small>${pct(p.pnl / p.capital, 2, true)} del capital</small></div></div>
      ${gauge(p)}${p.error ? `<p class="note warn" style="margin:0 0 12px">${esc(p.error)}</p>` : ''}${parts(p)}${steps(p)}
      <div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap"><button class="btn small" data-k="d-${p.id}" onclick="Y.detail(${p.id})">Ver movimientos</button>${real && p.status === 'open' ? `<button class="btn small btn-danger" data-k="x-${p.id}" onclick="Y.close(${p.id})">Cerrar posición</button>` : ''}</div></article>`;
  }

  // ── Vistas ──
  async function resumen(mine) {
    const a = acc(), d = await get('/api/yield/positions?scope=' + scope);
    if (mine !== tab) return;
    const real = scope === 'real';
    if (real && (!a || a.status === 'off')) { paint(el(), `<div class="stack">${seg()}${checklist()}</div>`); return; }
    const sg = sum.data, f = a.funds;
    const html = `<div class="stack">${seg()}
      ${a.status === 'paused' ? `<p class="note warn" role="status">En pausa${a.reason ? ': ' + esc(a.reason) : ''}. No se abren posiciones; las abiertas se siguen vigilando.</p>` : ''}
      <div class="panel"><div class="head-row"><div><div class="dim">Resultado${a.days ? ' en ' + span(a.days * 86400) : ''}${real ? '' : ', simulado'}</div><div class="hero-num ${cls(a.pnl)}">${usd(a.pnl, 2, true)}</div></div>
        <div class="dim" style="max-width:34ch">${a.apr === null ? 'El rendimiento anual se muestra con 7 días de datos.' : `${pct(a.apr)} anual al ritmo actual. No es una promesa.`}</div></div>
        <dl class="figs" style="margin-top:24px"><div><dt>Últimas 24 h</dt><dd class="${cls(a.pnl_day)}">${usd(a.pnl_day, 2, true)}</dd></div>
          <div><dt>Capital en uso</dt><dd>${usd(a.used, 0)}<small>de ${usd(a.capital, 0)}</small></dd></div>
          <div><dt>Ocioso en Kamino</dt><dd>${real ? usd(f?.lent, 0) : usd(Math.max(0, a.capital + a.pnl - a.used), 0)}<small>${sum.lend_apy ? pct(sum.lend_apy) + ' anual' : ''}</small></dd></div>
          <div><dt>Cerradas</dt><dd>${a.closed}<small>${a.closed ? a.won + ' con ganancia' : 'todavía ninguna'}</small></dd></div></dl></div>
      ${d.open.length ? d.open.map(card).join('') : `<div class="panel empty"><strong>Sin posiciones abiertas</strong>${sg.signals < sg.pools ? `Se están preparando los datos: ${sg.signals} de ${sg.pools} pools listos.` : `Ningún pool cumple ahora todas las condiciones. Última revisión ${ago(a.looked)}.`}<div style="margin-top:12px"><button class="btn small" data-k="gp" onclick="H.go('yield','pools')">Ver por qué</button></div></div>`}
      <div class="panel"><h2>Resultado acumulado</h2><div class="chart" id="y-chart" data-n="${a.series.length}"></div></div></div>`;
    if (paint(el(), html)) lines(document.getElementById('y-chart'), [{ name: SCOPES[scope], color: real ? 'var(--s-yield)' : 'var(--s-paper)', pts: a.series }], 'Resultado acumulado en USD');
  }
  function checklist() {
    const r = sum.ready, row = (ok, t, s, b) => `<li class="${ok ? 'ok' : ''}">${ok ? CHECK : RING}<div>${t}<small>${s}</small></div>${!ok && b ? b : '<span></span>'}</li>`;
    return `<div class="panel stack"><div><h2 style="margin-bottom:4px">Para operar con dinero real</h2><p class="dim">El bot elige el pool, compra el token, abre el short y vigila. Tú pones los límites.</p></div>
      <ul class="todo">${row(r.binance, 'Llaves de Binance', 'Con futuros habilitados y sin permiso de retiro. También hay que aceptar el acuerdo de perpetuos de acciones en Binance.', '<button class="btn small" data-k="k1" onclick="H.go(\'cuenta\',\'account\')">Agregar</button>')}
      ${row(!!r.wallet, 'Wallet de Solana dedicada', r.wallet ? `<span class="num">${esc(r.wallet.slice(0, 6))}…${esc(r.wallet.slice(-6))}</span>` : 'Una wallet nueva, solo para esto, con USDC o USDT y unos 0,1 SOL para comisiones de red.', '<button class="btn small" data-k="k2" onclick="Y.wallet()">Conectar</button>')}
      ${row(r.enabled && r.worker, 'Operación real habilitada en el servidor', r.enabled && r.worker ? 'Lista' : 'Está apagada en la configuración del servidor.')}</ul>
      <div><button class="btn btn-primary" data-k="k3" onclick="Y.activate()" ${r.binance && r.wallet && r.enabled && r.worker ? '' : 'disabled'}>Activar con dinero real</button></div></div>`;
  }

  async function pools(mine) {
    const d = await get('/api/yield/pools'); if (mine !== tab) return;
    const n = d.pools.filter(p => p.ok).length, ready = d.pools.filter(p => p.margin !== null), list = only ? ready.slice(0, 25) : d.pools;
    paint(el(), `<div class="stack"><div class="head-row"><p class="dim">${n ? `${n} de ${d.pools.length} pools cumplen ahora` : `Ninguno de los ${d.pools.length} pools cumple ahora`}. Revisión ${ago(d.looked)}.</p>
      <button class="btn small" data-k="all" onclick="Y.toggle()">${only ? 'Ver todos' : 'Ver los mejores'}</button></div>
      <div class="panel"><div class="tw"><table class="tbl"><thead><tr><th scope="col">Pool</th><th scope="col" class="r">Neto esperado</th><th scope="col" class="r">Margen</th><th scope="col" class="r wide">Liquidez activa</th><th scope="col" class="r wide">APR publicado</th><th scope="col">Estado</th></tr></thead><tbody>
      ${list.map(p => `<tr class="go" onclick="Y.pool('${p.id}')"><td><button class="link" data-k="p-${p.id}" onclick="event.stopPropagation();Y.pool('${p.id}')">${esc(p.sym)}</button><span class="sub">${p.venue === 'orca' ? 'Orca' : 'Raydium'}, comisión ${pct(p.fee, 2)}</span></td>
        <td class="r ${p.ok ? 'pos' : ''}">${p.net === null ? '<span class="dim">Sin dato</span>' : pct(p.net)}</td><td class="r">${p.margin === null ? '<span class="dim">Sin dato</span>' : num(p.margin)}</td><td class="r wide">${big(p.density)}</td><td class="r wide dim">${p.apr_pool === null ? 'Sin dato' : pct(p.apr_pool, 0)}</td>
        <td>${p.ok ? '<span class="tag on">Cumple</span>' : `<span class="dim">${esc(p.why || '')}</span>`}</td></tr>`).join('') || '<tr><td colspan="6"><div class="empty"><strong>Todavía no hay señales</strong>La primera tanda tarda unos minutos.</div></td></tr>'}
      </tbody></table></div></div>
      <p class="dim" style="max-width:72ch;font-size:13px">El margen es lo que pagan las comisiones por cada dólar que cuesta el movimiento del precio: sobre 1 gana una posición cubierta. El APR publicado no descuenta ese costo, por eso suele ser mucho mayor que el neto.</p></div>`);
  }
  async function posiciones(mine) {
    const d = await get('/api/yield/positions?scope=' + scope); if (mine !== tab) return;
    paint(el(), `<div class="stack">${seg()}${d.open.map(card).join('')}<div class="panel"><h2>Cerradas</h2>${d.closed.length ? `<div class="tw"><table class="tbl"><thead><tr><th scope="col">Pool</th><th scope="col" class="r">Neto</th><th scope="col" class="r wide">Duración</th><th scope="col">Motivo de salida</th><th scope="col" class="r wide">Cierre</th></tr></thead><tbody>
      ${d.closed.map(p => `<tr class="go" onclick="Y.detail(${p.id})"><td><button class="link" data-k="c-${p.id}" onclick="event.stopPropagation();Y.detail(${p.id})">${esc(p.sym)}</button><span class="sub">${usd(p.size, 0)}</span></td><td class="r ${cls(p.pnl)}">${num(p.pnl)}<span class="sub">${pct(p.pnl / p.capital, 2, true)}</span></td><td class="r wide">${span(p.closed_at - p.opened_at)}</td><td>${esc(p.reason || '')}</td><td class="r wide">${when(p.closed_at)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">Todavía no se ha cerrado ninguna.</div>'}</div></div>`);
  }
  const KIND = { swap: 'Cambio de token', lp: 'Pool', fee: 'Comisiones cobradas', perp: 'Short', perp_fee: 'Comisión de Binance', funding: 'Funding', gas: 'Red de Solana', lend: 'Interés de Kamino' };
  const ref = (r, chain) => r && chain && r.length > 60 ? `<a href="https://solscan.io/tx/${encodeURIComponent(r)}" target="_blank" rel="noopener">${esc(r.slice(0, 8))}…</a>` : r ? esc(r.slice(0, 14)) : '';
  async function actividad(mine) {
    const d = await get('/api/yield/ledger?scope=' + scope); if (mine !== tab) return;
    paint(el(), `<div class="stack">${seg()}<div class="panel">${d.rows.length ? `<div class="tw"><table class="tbl"><thead><tr><th scope="col">Fecha</th><th scope="col">Movimiento</th><th scope="col" class="r">USD</th><th scope="col" class="wide">Comprobante</th></tr></thead><tbody>${d.rows.map(x => `<tr><td>${when(x.ts)}</td><td>${KIND[x.kind] || esc(x.kind)}<span class="sub">${esc(x.sym || 'Cartera')}</span></td><td class="r ${cls(x.usd)}">${num(x.usd, Math.abs(x.usd) < .01 ? 4 : 2)}</td><td class="wide num">${ref(x.ref, true)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty"><strong>Sin movimientos</strong>Cada compra, comisión y pago aparece aquí con su comprobante.</div>'}</div></div>`);
  }
  async function ajustes() {
    if (el().querySelector('form')) return;                      // no borrar lo que se está escribiendo
    const c = sum.real?.config || sum.defaults, L = sum.limits, w = sum.ready.wallet;
    paint(el(), `<div class="stack"><form class="panel stack" onsubmit="Y.save(event)"><h2 style="margin:0">Límites con dinero real</h2><div class="two">
      <label class="field">Máximo por posición, en USD<input type="number" name="max_position" inputmode="decimal" min="${L.max_position[0]}" max="${L.max_position[1]}" step="1" required value="${c.max_position}"><small>Lo que entra al pool. El short necesita además entre 10 y 50 % en futuros de Binance.</small></label>
      <label class="field">Posiciones a la vez<input type="number" name="max_positions" min="1" max="${L.max_positions[1]}" step="1" required value="${c.max_positions}"><small>Siempre en activos distintos.</small></label></div>
      <label class="check"><input type="checkbox" name="lend" ${c.lend ? 'checked' : ''}><span>Prestar en Kamino el USDC que no se use${sum.lend_apy ? `, ahora al ${pct(sum.lend_apy)} anual` : ''}</span></label>
      <p class="dim" style="font-size:14px">Si se pierde ${pct(c.daily_loss, 0)} en un día o ${pct(c.weekly_loss, 0)} en una semana del capital asignado, el bot cierra todo y se detiene.</p>
      <div><button class="btn btn-primary">Guardar límites</button></div></form>
      <div class="panel stack"><h2 style="margin:0">Wallet de Solana</h2>${w ? `<p class="num" style="overflow-wrap:anywhere">${esc(w)}</p><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn small" onclick="Y.wallet()">Cambiar</button><button class="btn small btn-danger" onclick="Y.unwallet()">Quitar de Basyo</button></div>` : '<p class="dim">Sin wallet conectada.</p><div><button class="btn small btn-primary" onclick="Y.wallet()">Conectar wallet</button></div>'}</div></div>`);
  }
  const VIEW = { resumen, pools, posiciones, actividad, ajustes };

  // ── Acciones ──
  function activate() {
    const r = sum.ready, c = sum.real?.config || sum.defaults, again = sum.real?.status === 'paused';
    if (!r.binance || !r.wallet || !r.enabled || !r.worker) { scope = 'real'; H.go('yield', 'resumen'); return; }
    const d = dialog(`<h2>${again ? 'Reanudar Yield' : 'Activar con dinero real'}</h2>
      <p>El bot podrá abrir hasta <b>${c.max_positions} posiciones de ${usd(c.max_position, 0)}</b> cada una, con su short en Binance, sin pedirte confirmación.</p>
      <p class="note warn">Puedes perder dinero: saltos de precio, fallos del emisor del token o de los contratos no los cubre el short. Esta estrategia se activa antes de completar su prueba en papel.</p>
      ${again ? '' : '<label class="field">Escribe ACTIVAR para confirmar<input type="text" name="c" autocomplete="off" autocapitalize="characters"></label>'}
      <p class="err" role="alert"></p><div class="foot"><button class="btn" data-x>Cancelar</button><button class="btn btn-primary" data-ok>${again ? 'Reanudar' : 'Activar'}</button></div>`);
    d.querySelector('[data-ok]').onclick = e => busy(e.target, 'Activando…', async () => { const x = await send('/api/yield/activate', { confirm: d.querySelector('[name=c]')?.value }); d.close(); scope = 'real'; showToast(x.msg, 'success'); H.go('yield', 'resumen'); refresh(); });
  }
  function pause() {
    const d = dialog(`<h2>Pausar Yield</h2><p>No se abrirán posiciones nuevas. Las abiertas siguen vigiladas y cubiertas.</p><label class="check"><input type="checkbox" name="all"><span>Cerrar también todas las posiciones abiertas</span></label><p class="err" role="alert"></p><div class="foot"><button class="btn" data-x>Cancelar</button><button class="btn btn-primary" data-ok>Pausar</button></div>`);
    d.querySelector('[data-ok]').onclick = e => busy(e.target, 'Pausando…', async () => { const x = await send('/api/yield/pause', { close_all: d.querySelector('[name=all]').checked }); d.close(); showToast(x.msg, 'success'); refresh(); });
  }
  async function close(id) {
    let x; try { x = await get('/api/yield/positions/' + id); } catch (e) { return showToast(e.message, 'error'); }
    const p = x.position, d = dialog(`<h2>Cerrar ${esc(p.sym)}/USDC</h2><p>Se retira la liquidez, se vende el token y se recompra el short. Tarda uno o dos minutos.</p>
      <dl class="figs" style="grid-template-columns:repeat(2,1fr)"><div><dt>Neto ahora</dt><dd class="${cls(p.pnl)}">${usd(p.pnl, 2, true)}</dd></div><div><dt>Costo estimado de cerrar</dt><dd>${usd(x.close_cost)}</dd></div></dl>
      <p class="err" role="alert"></p><div class="foot"><button class="btn" data-x>Dejarla abierta</button><button class="btn btn-danger" data-ok>Cerrar posición</button></div>`);
    d.querySelector('[data-ok]').onclick = e => busy(e.target, 'Cerrando…', async () => { const r = await send(`/api/yield/positions/${id}/close`); d.close(); showToast(r.msg, 'success'); refresh(); });
  }
  async function detail(id) {
    let x; try { x = await get('/api/yield/positions/' + id); } catch (e) { return showToast(e.message, 'error'); }
    const p = x.position, e = p.entry || {};
    dialog(`<h2>${esc(p.sym)}/USDC</h2><p class="dim">Abierta el ${when(p.opened_at)}${p.closed_at ? `, cerrada el ${when(p.closed_at)}: ${esc(p.reason || '')}` : ''}. Al entrar se esperaba ${pct(e.net)} anual con margen ${num(e.margin)}.</p>${parts(p)}
      <div class="tw"><table class="tbl"><thead><tr><th scope="col">Fecha</th><th scope="col">Movimiento</th><th scope="col" class="r">USD</th><th scope="col">Comprobante</th></tr></thead><tbody>${x.ledger.map(l => `<tr><td>${when(l.ts)}</td><td>${KIND[l.kind] || esc(l.kind)}</td><td class="r ${cls(l.usd)}">${num(l.usd, Math.abs(l.usd) < .01 ? 4 : 2)}</td><td class="num">${ref(l.ref, true)}</td></tr>`).join('')}</tbody></table></div><div class="foot"><button class="btn" data-x>Listo</button></div>`);
  }
  async function pool(id) {
    let x, all; try { [x, all] = await Promise.all([get('/api/yield/pools/' + encodeURIComponent(id)), get('/api/yield/pools')]); } catch (e) { return showToast(e.message, 'error'); }
    const p = all.pools.find(q => q.id === id) || {}, g = x.signal?.g || [], sh = x.shadow.filter(s => s.actual !== null);
    dialog(`<h2>${esc(p.sym)}/USDC en ${p.venue === 'orca' ? 'Orca' : 'Raydium'}</h2>${p.ok ? '<p class="note">Cumple todas las condiciones de entrada.</p>' : `<p class="note warn">No se entra: ${esc(p.why || 'sin evaluar')}.</p>`}
      <dl class="figs" style="grid-template-columns:repeat(2,1fr)"><div><dt>Neto esperado</dt><dd>${pct(p.net)}<small>anual, sobre todo el capital</small></dd></div><div><dt>Rango que usaría</dt><dd>${p.width ? '±' + pct(p.width) : 'Sin dato'}</dd></div>
      <div><dt>Margen, 14 días</dt><dd>${num(g[0])}<small>${num(g[6])} sin días de pico</small></dd></div><div><dt>Margen, 3 y 7 días</dt><dd>${num(g[7])} y ${num(g[8])}</dd></div>
      <div><dt>Volatilidad diaria</dt><dd>${pct(g[1])}</dd></div><div><dt>Funding del short</dt><dd class="${cls(g[3])}">${pct(g[3], 1, true)}<small>anual</small></dd></div>
      <div><dt>Costo de cambiar</dt><dd>${pct(p.swap, 2)}<small>por lado</small></dd></div><div><dt>Comisiones, 14 días</dt><dd>${usd(x.signal?.fee14, 0)}</dd></div></dl>
      <p class="dim" style="font-size:13px">Modelo en observación: ${x.shadow.length ? `anticipa un margen de ${num(Math.exp(x.shadow[0].predicted))} para los próximos 7 días${sh.length ? `; ya se pueden comparar ${sh.length} predicciones` : ''}. No decide nada.` : 'todavía sin predicciones.'}</p><div class="foot"><button class="btn" data-x>Listo</button></div>`);
  }
  function wallet() {
    const d = dialog(`<h2>Conectar wallet de Solana</h2><p class="note warn">Usa una wallet nueva, solo para Basyo. Quien tenga su llave controla los fondos: nunca pegues la de tu wallet principal.</p>
      <label class="field">Llave privada<input type="password" name="k" autocomplete="off" spellcheck="false"><small>En Phantom: Ajustes, Administrar cuentas, Mostrar llave privada. Se guarda cifrada y no se vuelve a mostrar.</small></label>
      <label class="check"><input type="checkbox" name="r"><span>Entiendo que el bot moverá los fondos de esta wallet sin pedir confirmación.</span></label><p class="err" role="alert"></p><div class="foot"><button class="btn" data-x>Cancelar</button><button class="btn btn-primary" data-ok>Guardar wallet</button></div>`);
    d.querySelector('[data-ok]').onclick = e => busy(e.target, 'Guardando…', async () => { const x = await send('/api/yield/wallet', { private_key: d.querySelector('[name=k]').value, accept_risk: d.querySelector('[name=r]').checked }); d.close(); showToast(x.msg, 'success'); el()._h = ''; el().innerHTML = ''; refresh(); });
  }
  function unwallet() {
    const d = dialog('<h2>Quitar la wallet</h2><p>Basyo borra la llave cifrada y apaga Yield. Los fondos siguen en tu wallet.</p><p class="err" role="alert"></p><div class="foot"><button class="btn" data-x>Cancelar</button><button class="btn btn-danger" data-ok>Quitar wallet</button></div>');
    d.querySelector('[data-ok]').onclick = e => busy(e.target, 'Quitando…', async () => { const x = await send('/api/yield/wallet', {}, 'DELETE'); d.close(); showToast(x.msg, 'success'); el()._h = ''; el().innerHTML = ''; refresh(); });
  }
  function save(ev) {
    ev.preventDefault(); const f = ev.target;
    busy(f.querySelector('button'), 'Guardando…', async () => showToast((await send('/api/yield/config', { max_position: f.max_position.value, max_positions: f.max_positions.value, lend: f.lend.checked })).msg, 'success'));
  }
  return { show, refresh, redraw: () => { if (tab === 'resumen') { el()._h = ''; refresh(); } }, setScope: s => { scope = s; refresh(); }, toggle: () => { only = !only; refresh(); }, activate, pause, close, detail, pool, wallet, unwallet, save };
})();
