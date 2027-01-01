"""Rutas del hub y del módulo Yield. Ninguna ejecuta órdenes: dejan el pedido en la base y el motor (`yieldfarm/worker.py`) lo atiende."""
import time

from flask import jsonify, request

DAY = 86400


def init_yield_routes(app, auth_required, get_uid, get_persist, worker=None):
    from core.database import db
    from core.db_models import (UserCapitalDaily, UserExchangeKey, UserPosition, UserWallet, YieldAccount, YieldEquity, YieldLedger, YieldPool, YieldPosition, YieldPrediction,
                                YieldSnapshot)
    from yieldfarm import policy as pol
    from yieldfarm.engine import DEFAULTS, LIMITS, LIVE, REASONS, capital, config
    from yieldfarm.worker import mode, real_enabled

    def bad(msg, code=400):
        return jsonify({"ok": False, "msg": msg}), code

    def real_acc(uid, create=False):
        a = YieldAccount.query.filter_by(user_id=uid, kind="real").first()
        if not a and create:
            a = YieldAccount(user_id=uid, kind="real", rule="C1", status="off", config={}, state={})
            db.session.add(a)
            db.session.commit()
        return a

    def scope(uid):
        """Cartera pedida: `real` (la del usuario) o una de papel (`C1`, `R6`)."""
        s = request.args.get("scope", "real")
        if s in pol.RULES:
            return YieldAccount.query.filter_by(user_id=None, kind="paper", rule=s).first()
        return real_acc(uid)

    def open_pnl(ps):
        return sum(float((p.live or {}).get("pnl") or 0) for p in ps)

    def acc_dict(a, days=30):
        ps = YieldPosition.query.filter(YieldPosition.account_id == a.id, YieldPosition.status.in_(LIVE)).all()
        n, won, closed = 0, 0, 0.0
        for (x,) in db.session.query(YieldPosition.pnl).filter_by(account_id=a.id, status="closed"):
            n, won, closed = n + 1, won + ((x or 0) > 0), closed + (x or 0)
        failed = db.session.query(db.func.coalesce(db.func.sum(YieldPosition.pnl), 0)).filter_by(account_id=a.id, status="failed").scalar()
        lend = db.session.query(db.func.coalesce(db.func.sum(YieldLedger.usd), 0)).filter(YieldLedger.account_id == a.id, YieldLedger.position_id.is_(None)).scalar()
        pnl = closed + float(failed) + float(lend) + open_pnl(ps)
        since = int(time.time()) - days * DAY
        eq = YieldEquity.query.filter(YieldEquity.account_id == a.id, YieldEquity.ts >= since).order_by(YieldEquity.ts).all()
        first = db.session.query(db.func.min(YieldEquity.ts)).filter_by(account_id=a.id).scalar()
        k = max(1, len(eq) // 180)
        pts = [[e.ts, round(e.pnl, 4)] for e in eq[::-1][::k][::-1]]
        ref = next((e.pnl for e in eq if e.ts >= time.time() - DAY), pnl)
        cap, age = capital(a), (time.time() - first) / DAY if first else 0
        st = a.state or {}
        return {"kind": a.kind, "rule": a.rule, "status": a.status, "config": config(a), "capital": cap, "pnl": pnl, "pnl_day": pnl - ref, "lend": float(lend), "used": sum(p.capital_usd or 0 for p in ps),
                "open": len(ps), "closed": n, "won": won, "days": age, "apr": pnl / cap * 365 / age if age >= 7 and cap else None, "series": pts, "reason": st.get("reason") if a.status == "paused" else None,
                "funds": st.get("funds"), "looked": st.get("looked")}

    def pos_dict(p, full=False):
        lv, en = p.live or {}, p.entry or {}
        out = {"id": p.id, "sym": p.sym, "perp": p.perp, "venue": p.venue, "pool": p.pool_id, "status": p.status, "opened_at": p.opened_at, "closed_at": p.closed_at, "size": p.size_usd,
               "capital": p.capital_usd, "leverage": p.leverage, "width": p.width, "px0": p.px0, "px": lv.get("px"), "x": lv.get("x"), "pnl": p.pnl if p.status in ("closed", "failed") else lv.get("pnl"),
               "parts": lv.get("parts"), "short": p.short_qty, "at": lv.get("at"), "error": lv.get("error"), "reason": REASONS.get(p.exit_reason, p.exit_reason), "expected": en.get("net"),
               "stop": (lv.get("stop") or {}).get("price"), "steps": [{"key": s["key"], "state": s["state"]} for s in p.steps or [] if not s["key"].startswith("rh")],
               "rehedges": sum(s["key"].startswith("rh") for s in p.steps or [])}
        if full:
            out["entry"] = en
            out["refs"] = [{"key": s["key"], "ref": s["ref"], "chain": not s.get("perp"), "at": s.get("at")} for s in p.steps or [] if s.get("ref")]
        return out

    def ready(uid):
        """Qué falta para operar con dinero real."""
        keys = UserExchangeKey.query.filter(UserExchangeKey.user_id == uid, db.func.lower(UserExchangeKey.exchange_name) == "binance").first()
        w = UserWallet.query.filter_by(user_id=uid, chain="solana").first()
        return {"binance": bool(keys and keys.api_key_encrypted), "wallet": w.address if w else None, "enabled": real_enabled(), "worker": mode() != "off"}

    # ── Lectura ───────────────────────────────────────────────────
    @app.route("/api/hub/summary")
    @auth_required
    def api_hub_summary():
        uid, d = get_uid(), get_persist()
        active = UserPosition.query.filter_by(user_id=uid, status="active").all()
        earn = d.aggregate_daily_earnings(uid, days=30)
        total = UserCapitalDaily.query.filter_by(user_id=uid).order_by(UserCapitalDaily.date.desc()).first()
        snap = (d.get_account_snapshot(uid, "binance") or {}).get("data") or {}
        bal = snap.get("balances") or {}
        a = real_acc(uid)
        fund = {"open": len(active), "capital": sum(float(p.capital_used or 0) for p in active), "today": (earn["today"] or {}).get("net", 0), "net_30d": (earn["last_30d"] or {}).get("net", 0),
                "series": [{"date": x.get("date"), "net": x.get("net")} for x in earn["series"]], "total": total.total_capital if total and (active or ready(uid)["binance"]) else None,      # sin llaves ni posiciones es solo el valor por defecto
                "binance_usdt": (bal.get("spot_usdt_free") or 0) + (bal.get("futures_available") or 0) if bal else None}
        y = acc_dict(a) if a else None
        paper = YieldAccount.query.filter_by(user_id=None, kind="paper", rule="C1").first()
        return jsonify({"ok": True, "funding": fund, "yield": y, "paper": acc_dict(paper) if paper else None})

    @app.route("/api/yield/summary")
    @auth_required
    def api_yield_summary():
        uid = get_uid()
        a = real_acc(uid)
        papers = YieldAccount.query.filter_by(user_id=None, kind="paper").order_by(YieldAccount.id).all()
        m = worker.market if worker else None
        last = db.session.query(db.func.max(YieldSnapshot.ts)).scalar()
        n, ok = YieldPool.query.filter_by(active=True).count(), YieldPool.query.filter_by(active=True, signal_day=int(time.time()) // DAY * DAY).count()
        return jsonify({"ok": True, "real": acc_dict(a) if a else None, "paper": [acc_dict(p) for p in papers], "ready": ready(uid), "lend_apy": m.apy if m else None,
                        "data": {"pools": n, "signals": ok, "last": last}, "limits": LIMITS, "defaults": DEFAULTS})

    @app.route("/api/yield/pools")
    @auth_required
    def api_yield_pools():
        uid = get_uid()
        a = real_acc(uid)
        paper = YieldAccount.query.filter_by(user_id=None, kind="paper", rule="C1").first()
        src = a if a and a.status == "on" and (a.state or {}).get("why") else paper
        why = ((src.state or {}).get("why") or {}) if src else {}
        out = []
        for r in YieldPool.query.filter_by(active=True):
            m, sg, lv = r.meta or {}, r.signal or {}, r.live or {}
            w, g = why.get(r.id) or {}, sg.get("g") or [None] * 9
            tvl, fee = m.get("tvl") or 0, sg.get("fee_day")
            out.append({"id": r.id, "sym": r.sym, "name": m.get("name"), "venue": r.venue, "perp": r.perp, "px": lv.get("px"), "density": lv.get("density"), "tvl": tvl, "fee": m.get("fee"),
                        "margin": g[6], "sigma": g[1], "funding": g[3], "swap": r.swap_cost, "net": w.get("net"), "width": w.get("width"), "why": w.get("why", "sin evaluar todavía"),
                        "ok": bool(w) and w.get("why") is None, "apr_pool": fee * 365 / tvl if fee and tvl else None})
        out.sort(key=lambda z: (not z["ok"], -(z["net"] if z["net"] is not None else -9)))
        return jsonify({"ok": True, "pools": out, "looked": (src.state or {}).get("looked") if src else None})

    @app.route("/api/yield/pools/<pid>")
    @auth_required
    def api_yield_pool(pid):
        r = db.session.get(YieldPool, pid)
        if not r:
            return bad("Pool no encontrado", 404)
        rows = YieldSnapshot.query.filter(YieldSnapshot.pool_id == pid, YieldSnapshot.ts >= time.time() - 7 * DAY).order_by(YieldSnapshot.ts).all()
        pr = YieldPrediction.query.filter_by(pool_id=pid).order_by(YieldPrediction.day.desc()).limit(30).all()
        return jsonify({"ok": True, "signal": r.signal, "meta": {k: (r.meta or {}).get(k) for k in ("name", "fee", "lp", "tvl", "dyn")},
                        "px": [[s.ts, s.px, s.perp_px] for s in rows], "density": [[s.ts, s.density] for s in rows],
                        "shadow": [{"day": p.day, "predicted": p.predicted, "actual": p.actual} for p in pr]})

    @app.route("/api/yield/positions")
    @auth_required
    def api_yield_positions():
        a = scope(get_uid())
        if not a:
            return jsonify({"ok": True, "open": [], "closed": []})
        q = YieldPosition.query.filter_by(account_id=a.id)
        return jsonify({"ok": True, "open": [pos_dict(p) for p in q.filter(YieldPosition.status.in_(LIVE)).order_by(YieldPosition.id)],
                        "closed": [pos_dict(p) for p in q.filter(YieldPosition.status.in_(("closed", "failed"))).order_by(YieldPosition.id.desc()).limit(60)]})

    def own(pid):
        """Posición real del usuario, o de papel solo para leer."""
        p = db.session.get(YieldPosition, pid)
        a = p and db.session.get(YieldAccount, p.account_id)
        return (p, a) if a and a.user_id in (None, get_uid()) else (None, None)

    @app.route("/api/yield/positions/<int:pid>")
    @auth_required
    def api_yield_position(pid):
        p, _ = own(pid)
        if not p:
            return bad("Posición no encontrada", 404)
        rows = YieldLedger.query.filter_by(position_id=pid).order_by(YieldLedger.id).all()
        r = db.session.get(YieldPool, p.pool_id)
        lv, sw = p.live or {}, (r.swap_cost if r and r.swap_cost is not None else .002)
        tok = (p.short_qty or 0) * (lv.get("pp") or 0)
        return jsonify({"ok": True, "position": pos_dict(p, True), "close_cost": tok * (sw + .0005) + .05,
                        "ledger": [{"ts": x.ts, "kind": x.kind, "usd": x.usd, "qty": x.qty, "ref": x.ref} for x in rows]})

    @app.route("/api/yield/ledger")
    @auth_required
    def api_yield_ledger():
        a = scope(get_uid())
        if not a:
            return jsonify({"ok": True, "rows": []})
        rows = db.session.query(YieldLedger, YieldPosition.sym).outerjoin(YieldPosition, YieldPosition.id == YieldLedger.position_id).filter(YieldLedger.account_id == a.id) \
            .order_by(YieldLedger.id.desc()).limit(200).all()
        return jsonify({"ok": True, "rows": [{"ts": x.ts, "kind": x.kind, "usd": x.usd, "ref": x.ref, "position": x.position_id, "sym": s} for x, s in rows]})

    # ── Acciones ──────────────────────────────────────────────────
    @app.route("/api/yield/config", methods=["POST"])
    @auth_required
    def api_yield_config():
        a, d = real_acc(get_uid(), True), request.get_json() or {}
        c = dict(a.config or {})
        for k, (lo, hi) in LIMITS.items():
            if k in d:
                try:
                    v = float(d[k])
                except (TypeError, ValueError):
                    return bad("Valor no válido")
                if not lo <= v <= hi:
                    return bad(f"Debe estar entre {lo:g} y {hi:g}")
                c[k] = int(v) if k == "max_positions" else v
        if "lend" in d:
            c["lend"] = d["lend"] is True
        a.config = c
        db.session.commit()
        return jsonify({"ok": True, "msg": "Ajustes guardados", "real": acc_dict(a)})

    @app.route("/api/yield/activate", methods=["POST"])
    @auth_required
    def api_yield_activate():
        uid, d = get_uid(), request.get_json() or {}
        a, r = real_acc(uid, True), ready(uid)
        if not r["enabled"] or not r["worker"]:
            return bad("La operación real está apagada en el servidor")
        if not r["binance"]:
            return bad("Faltan las llaves de Binance")
        if not r["wallet"]:
            return bad("Falta la wallet de Solana")
        if a.status == "off" and (d.get("confirm") or "").strip().upper() != "ACTIVAR":
            return bad("Escribe ACTIVAR para confirmar")
        a.status, a.config = "on", {**(a.config or {}), "resumed": int(time.time())}
        db.session.commit()
        return jsonify({"ok": True, "msg": "Yield activo: busca oportunidades en menos de un minuto", "real": acc_dict(a)})

    @app.route("/api/yield/pause", methods=["POST"])
    @auth_required
    def api_yield_pause():
        a = real_acc(get_uid())
        if not a or a.status == "off":
            return bad("Yield no está activo")
        a.status = "paused"
        n = 0
        if (request.get_json(silent=True) or {}).get("close_all") is True:
            for p in YieldPosition.query.filter_by(account_id=a.id, status="open"):
                p.status, p.exit_reason, n = "closing", "manual", n + 1
        db.session.commit()
        return jsonify({"ok": True, "msg": f"En pausa. Cerrando {n} posiciones." if n else "En pausa. Las posiciones abiertas se siguen vigilando.", "real": acc_dict(a)})

    @app.route("/api/yield/positions/<int:pid>/close", methods=["POST"])
    @auth_required
    def api_yield_close(pid):
        p, a = own(pid)
        if not p or a.kind != "real":
            return bad("Posición no encontrada", 404)
        if p.status != "open":
            return bad("La posición no está abierta: ya se está abriendo o cerrando")
        p.status, p.exit_reason = "closing", "manual"
        db.session.commit()
        return jsonify({"ok": True, "msg": "Cierre en marcha: retira el LP, vende el token y recompra el short"})

    @app.route("/api/yield/wallet", methods=["POST", "DELETE"])
    @auth_required
    def api_yield_wallet():
        from core.encryption import EncryptionUnavailable, encrypt_value
        from yieldfarm.solana import Wallet
        uid = get_uid()
        row, a = UserWallet.query.filter_by(user_id=uid, chain="solana").first(), real_acc(uid)
        if a and YieldPosition.query.filter(YieldPosition.account_id == a.id, YieldPosition.status.in_(LIVE)).count():
            return bad("Hay posiciones abiertas con esta wallet. Ciérralas antes de cambiarla.")
        if request.method == "DELETE":
            if row:
                db.session.delete(row)
            if a:
                a.status = "off"
            db.session.commit()
            return jsonify({"ok": True, "msg": "Wallet eliminada de basyo. Los fondos siguen en la wallet."})
        d = request.get_json() or {}
        if d.get("accept_risk") is not True:
            return bad("Debes aceptar el aviso de riesgo")
        try:
            address = str(Wallet(d.get("private_key", "")).pubkey)
        except ValueError:
            return bad("Llave privada inválida: pega la que exporta Phantom o Solflare")
        try:
            enc = encrypt_value(d["private_key"].strip(), required=True)
        except EncryptionUnavailable as e:
            return bad(str(e), 500)
        if len(enc) > 512:
            return bad("Usa la llave en formato base58, no el arreglo de números")
        if not row:
            row = UserWallet(user_id=uid, chain="solana")
            db.session.add(row)
        row.address, row.pk_encrypted = address, enc
        db.session.commit()
        return jsonify({"ok": True, "msg": "Wallet de Solana guardada", "address": address})
