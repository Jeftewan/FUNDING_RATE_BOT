---
paths:
  - "frontend/**"
---
# Frontend

Detalle: `docs/arquitectura/sistema.md` (rutas, landing, legales).

- Dashboard (`frontend/site/app.html`, `static/app.js`, `style.css`): vanilla JS, sin frameworks; gate de login
  en cliente (`loadMe()` → `/auth/me`).
- Marco del hub: `hub.js` (rutas `#módulo/sección`, tema, gráfico, diálogos) y `yield.js`. Colores y letras solo en `tokens.css`; reglas en `DESIGN.md`.
- Portada: `landing.html` + `landing.css` + `landing.js`. `/terms` y `/privacy`: bundle Vite en `static/landing/assets/`, no editar a mano.
- Caddy (`frontend/Caddyfile`) sirve estáticos y hace proxy de `/api`, `/auth`, `/health`; Flask no sirve HTML.
- Filtros de oportunidades: client-side en `sortAndFilter()`; `/api/opportunities` devuelve la lista completa.
