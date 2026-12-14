---
paths:
  - "frontend/**"
---
# Frontend

Detalle: `docs/arquitectura/sistema.md` (rutas, landing, legales).

- Dashboard (`frontend/site/app.html`, `static/app.js`, `style.css`): vanilla JS, sin frameworks; gate de login
  en cliente (`loadMe()` → `/auth/me`).
- Landing: bundle Vite compilado en `static/landing/assets/` — no editar a mano; se recompila desde el source React.
- Caddy (`frontend/Caddyfile`) sirve estáticos y hace proxy de `/api`, `/auth`, `/health`; Flask no sirve HTML.
- Filtros de oportunidades: client-side en `sortAndFilter()`; `/api/opportunities` devuelve la lista completa.
