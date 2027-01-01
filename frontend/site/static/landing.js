/* Demostración del rango y acceso. Las cifras salen de la fórmula de liquidez concentrada, sin comisiones. */
(() => {
  const $ = s => document.querySelector(s), f = (v, sign) => new Intl.NumberFormat('es-CO', { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: sign ? 'exceptZero' : 'auto' }).format(Math.abs(v) < .005 ? 0 : v);
  const P0 = 100, PA = 96, PB = 104, s = Math.sqrt, clamp = p => Math.min(PB, Math.max(PA, p));
  const tok = (L, p) => L * (1 / s(clamp(p)) - 1 / s(PB)), cash = (L, p) => L * (s(clamp(p)) - s(PA)), val = (L, p) => tok(L, p) * p + cash(L, p);
  const L = 1000 / val(1, P0), N = tok(L, P0);
  const bar = (el, v) => { const w = Math.min(50, Math.abs(v) / 36 * 50); el.style.cssText = `width:${w}%;${v >= 0 ? 'left' : 'right'}:50%;background:var(--${v >= 0 ? 'good' : 'bad'});border-radius:${v >= 0 ? '0 4px 4px 0' : '4px 0 0 4px'}`; };
  function draw() {
    const d = Number($('#r').value), p = P0 * (1 + d / 100), a = val(L, p) - 1000, b = N * (P0 - p), c = a + b;
    $('#p').value = f(p); $('#r').setAttribute('aria-valuetext', `${f(d, true)} %`);
    [a, b, c].forEach((v, i) => { $('#v' + (i + 1)).value = f(v, true); bar($('#b' + (i + 1)), v); });
    $('#say').textContent = Math.abs(d) >= 4 ? 'El precio salió del rango: el bot retira la liquidez y cierra el short.'
      : Math.abs(c) < .05 ? 'En una posición de 1.000 USD, el pool y el short se compensan.'
      : `En una posición de 1.000 USD queda un costo de ${f(-c)} USD. Solo se entra si las comisiones esperadas lo superan con margen.`;
  }
  $('#r').addEventListener('input', draw); draw();

  const d = $('#dlg'), form = d.querySelector('form'), err = d.querySelector('.err'); let mode = 'login';
  function open(m) {
    mode = m; const reg = m === 'register'; err.textContent = '';
    $('#dt').textContent = reg ? 'Crear cuenta' : 'Entrar'; $('#go').textContent = reg ? 'Crear cuenta' : 'Entrar';
    $('#terms').hidden = !reg; form.password.autocomplete = reg ? 'new-password' : 'current-password';
    d.querySelector('.swap span').textContent = reg ? '¿Ya tienes cuenta?' : '¿Aún no tienes cuenta?'; $('#other').textContent = reg ? 'Entrar' : 'Crear cuenta';
    if (!d.open) d.showModal(); form.email.focus();
  }
  document.querySelectorAll('[data-open]').forEach(b => b.addEventListener('click', () => b.dataset.in ? location.assign('/app') : open(b.dataset.open)));
  $('#other').onclick = () => open(mode === 'login' ? 'register' : 'login');
  d.querySelector('.x').onclick = () => d.close(); d.addEventListener('click', e => { if (e.target === d) d.close(); });
  form.addEventListener('submit', async e => {
    e.preventDefault(); err.textContent = '';
    if (!form.email.checkValidity()) { err.textContent = 'Escribe un correo válido.'; form.email.focus(); return; }
    if (form.password.value.length < 6) { err.textContent = 'La contraseña tiene al menos 6 caracteres.'; form.password.focus(); return; }
    if (mode === 'register' && !form.terms.checked) { err.textContent = 'Para crear la cuenta acepta los términos.'; return; }
    const b = $('#go'), t = b.textContent; b.disabled = true; b.textContent = 'Un momento…';
    try {
      const r = await fetch('/auth/' + mode, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: form.email.value, password: form.password.value, terms_accepted: form.terms.checked }) });
      const x = await r.json().catch(() => ({}));
      if (r.ok && x.ok) { location.assign('/app'); return; }
      err.textContent = x.msg || 'No se pudo entrar. Intenta de nuevo.';
    } catch { err.textContent = 'Sin conexión con el servidor. Revisa tu internet e intenta de nuevo.'; }
    b.disabled = false; b.textContent = t;
  });
  fetch('/auth/me').then(r => r.ok ? r.json() : null).then(x => { if (x && x.ok !== false && (x.email || x.user)) document.querySelectorAll('[data-open]').forEach(b => { b.dataset.in = 1; b.textContent = 'Abrir el panel'; }); }).catch(() => {});
  if (new URLSearchParams(location.search).get('login')) open('login');
})();
