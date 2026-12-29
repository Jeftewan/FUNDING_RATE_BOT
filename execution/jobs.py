"""Jobs de ejecución real en background (open/close, TWAP pareado).

Por qué: la ejecución (ventana maker, TWAP de horas) no cabe en un request
(gunicorn --timeout 120). El request crea un ExecutionJob y devuelve job_id;
un thread por job ejecuta vía trade_executor y persiste progreso/resultado.

Recuperación: al arrancar, los jobs que quedaron 'running' (redeploy de
Railway mata los threads) se RECONCILIAN contra el exchange por clientOrderId
(bsy{job}-…): se re-cubre el perp hasta igualar el spot en manos de la
posición y se guarda/actualiza la posición con lo realmente ejecutado. La pierna
BSC no tiene clientOrderId: se reconstruye con los hashes de progress_json["spot_txs"].
Nunca se reanuda un TWAP a ciegas: el usuario decide lanzar el resto.

Límite: 1 job activo por usuario para las acciones del usuario (submit_exclusive,
atómico frente al doble clic). El vigilante de seguros puede lanzar un cierre
aunque haya otro job: la pierna descubierta no puede esperar a un TWAP ajeno.
"""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from analysis import exit_rule

log = logging.getLogger("bot.jobs")

_ACTIVE = ("queued", "running")
_ARMED = "armed"
ARMED_POLL = 60
# Basis ejecutable al tamaño de cada tramo, en % (reports/exec_study_20261110.md): entrar con
# ≥ 0.25 en hasta 6 h. Umbrales fijos: los relativos al propio token, otras ventanas de entrada y
# "ejecutar ya" no pasan el criterio. Salida: ≥ 0.00 en hasta 48 h (reports/profit_study_20261117.md:
# +0.02 pp por operación frente a −0.15/24 h, 5/5 trimestres; vender basis cuesta más que comprarlo).
PATIENT_ENTRY_WINDOW_S = 6 * 3600
PATIENT_EXIT_WINDOW_S = 48 * 3600
PATIENT_ENTRY_BASIS = 0.25
PATIENT_EXIT_BASIS = 0.0
# Guarda al ir a operar tras una espera: θ − margen. Con pausa de 15 min, θ entre 0 y 0.25 rinde
# casi igual, así que solo se aborta si el basis cayó claramente por debajo de lo evaluado.
FIRE_BASIS_MARGIN = 0.25
# Lecturas de la espera que se guardan (progress_json y, al disparar, params): la primera (al pedir) y
# las últimas N. Miden la caída lectura → llenado (reports/ops_review_20261124.md).
MAX_WAIT_READS = 500
# Reconciliación tras un reinicio: margen para que un contenedor viejo aún vivo vea la cancelación y
# termine él mismo, reintentos ante lecturas fallidas y antigüedad máxima de lo que se reintenta.
RECONCILE_GRACE_S = 30
RECONCILE_TRIES = 3
RECONCILE_MAX_AGE_DAYS = 7
NOT_RECONCILED = "Interrumpido y NO reconciliado"


# Resto de una apertura que se salió de la zona: sigue en espera si aún valen la pena el monto y el tiempo.
REST_MIN_USD, REST_MIN_S = 50.0, 600


def wait_params(side: str, pos: dict = None) -> dict:
    """Espera de basis ejecutable antes del swap: lado, vencimiento y umbral. Con las reglas de zona, `floor` es la
    basis mínima de cada tramo de compra y `zone` cambia el umbral de venta por el precio total ≥ 0 de `pos`."""
    buying = side == "buy"
    out = {"side": side, "deadline": time.time() + (PATIENT_ENTRY_WINDOW_S if buying else PATIENT_EXIT_WINDOW_S),
           "theta": PATIENT_ENTRY_BASIS if buying else PATIENT_EXIT_BASIS}
    if buying and exit_rule.enabled():
        out["floor"] = exit_rule.ENTRY_FLOOR
    if not buying and pos and exit_rule.applies(pos):
        out["zone"] = True
    return out


def zone_theta(pos: dict, read: dict):
    """Basis de venta (%) desde la que cerrar `pos` no pierde en precio, con el perp de la lectura. None sin datos."""
    if not pos or read.get("basis_pct") is None or not read.get("px") or not exit_rule.applies(pos):
        return None
    ask = read["px"] / (1 + read["basis_pct"] / 100)
    need = exit_rule.min_sell_price(pos, ask)
    return None if need is None else round((need / ask - 1) * 100, 4)


def position_token(pos):
    """Token BSC de una posición abierta, para cerrarla o vigilarla. Acepta tokens que
    Binance pasó a offline en Alpha y, si ya no salen en la lista, usa el token guardado
    en el job de apertura (ARIA #56: el cierre tras el SL abortó sin token). Requiere
    app context."""
    from exchanges import onchain_bsc
    t = onchain_bsc.alpha_token(pos.get("symbol", ""), for_exit=True)
    if t:
        return t
    jid = pos.get("job_id")
    if jid:
        from core.db_models import ExecutionJob
        row = ExecutionJob.query.get(int(jid))
        t = dict(((row.params_json or {}).get("token") or {}) if row else {})
        if t.get("address"):
            return t
    return None


class JobRunner:
    def __init__(self, app, scanner_worker, syncer=None):
        self.app = app
        self.worker = scanner_worker
        self.syncer = syncer
        self._started = False
        # Gunicorn corre 1 worker: un lock de proceso basta para que el chequeo
        # "¿hay job activo?" y la creación del job sean atómicos.
        self._submit_lock = threading.Lock()

    def start(self):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._recover, daemon=True, name="jobs-recover").start()
        from execution.protection import ProtectionWatcher
        ProtectionWatcher(self).start()
        from execution.exit_watch import ExitWatcher
        ExitWatcher(self).start()

    # ── API ────────────────────────────────────────────────────────────
    def active_job(self, user_id):
        from core.db_models import ExecutionJob
        return ExecutionJob.query.filter(ExecutionJob.user_id == user_id,
                                         ExecutionJob.status.in_(_ACTIVE)).first()

    def active_job_for_position(self, user_id, position_id, include_armed=False):
        from core.db_models import ExecutionJob
        if position_id is None:
            return None
        statuses = _ACTIVE + (_ARMED,) if include_armed else _ACTIVE
        return ExecutionJob.query.filter(ExecutionJob.user_id == user_id,
                                         ExecutionJob.position_id == int(position_id),
                                         ExecutionJob.status.in_(statuses)).first()

    def armed_jobs(self, user_id):
        from core.db_models import ExecutionJob
        return ExecutionJob.query.filter(ExecutionJob.user_id == user_id,
                                         ExecutionJob.status == _ARMED).order_by(ExecutionJob.id).all()

    def armed_open_for_symbol(self, user_id, symbol):
        return next((j for j in self.armed_jobs(user_id)
                     if j.kind == "open" and (j.params_json or {}).get("symbol") == symbol), None)

    def cancel_armed_for_position(self, user_id, position_id, reason):
        from core.db_models import ExecutionJob
        with self._submit_lock, self.app.app_context():
            jobs = ExecutionJob.query.filter(ExecutionJob.user_id == user_id,
                                             ExecutionJob.position_id == int(position_id),
                                             ExecutionJob.status == _ARMED).all()
            ids = [j.id for j in jobs]
        for jid in ids:
            self._update(jid, status="cancelled", error=reason)

    def submit_exclusive(self, user_id: int, kind: str, params: dict):
        """submit() solo si el usuario no tiene otro job activo (atómico). None si ocupado.
        Una ejecución en espera no ocupa el cupo: horas de espera no bloquean otras operaciones."""
        with self._submit_lock:
            if not params.get("wait") and self.active_job(user_id):
                return None
            return self.submit(user_id, kind, params)

    def submit(self, user_id: int, kind: str, params: dict) -> int:
        """Crea el job (llamar dentro de app context) y lanza su thread."""
        from core.database import db
        from core.db_models import ExecutionJob
        armed = bool(params.get("wait"))
        job = ExecutionJob(user_id=user_id, kind=kind, status=_ARMED if armed else "queued",
                           params_json=params, progress_json={}, result_json={},
                           position_id=params.get("position_id"))
        db.session.add(job)
        db.session.commit()
        jid = job.id
        target = self._watch_armed if armed else self._run
        threading.Thread(target=target, args=(jid,), daemon=True, name=f"job-{jid}").start()
        return jid

    # ── Ejecución en espera de basis ───────────────────────────────────
    def _watch_armed(self, jid):
        probe = None
        reads = first = None
        while True:
            job = self._load(jid)
            if not job or job["status"] != _ARMED:
                return
            if reads is None:
                reads = list(job["params"].get("wait_reads") or [])
                first = job["params"].get("first_read")
            try:
                wait = job["params"]["wait"]
                if self._cancelled(jid):
                    self._update(jid, status="cancelled", error="Cancelado por el usuario")
                    return
                pos = None
                if job["kind"] == "close" or job["params"].get("topup_of"):
                    pos = self._load_pos(job["params"]["position_id"])
                if (job["kind"] == "close" or job["params"].get("topup_of")) and not pos:
                    self._update(jid, status="cancelled", error="La posición ya no está activa")
                    return
                if wait.get("force") and self._fire(job, reads=reads, first=first):
                    return
                if time.time() >= float(wait["deadline"]):
                    self._expire(job)
                    return
                if not wait.get("force"):
                    probe = probe or self._make_probe(job)
                    read = probe.read()
                    theta = zone_theta(pos, read) if wait.get("zone") else None
                    theta = wait["theta"] if theta is None else theta
                    read = {**read, "theta": theta}
                    entry = {"ts": round(time.time()), "basis_pct": read.get("basis_pct"),
                             "px": read.get("px"), "perp": read.get("perp")}
                    first = first or entry
                    reads = (reads + [entry])[-MAX_WAIT_READS:]
                    self._update(jid, progress_json={"phase": "armed", **read, "zone": bool(wait.get("zone")),
                                                     "deadline": wait["deadline"], "first_read": first,
                                                     "reads": reads})
                    if (read["basis_pct"] is not None and read["basis_pct"] >= theta
                            and self._fire(job, read, reads=reads, first=first)):
                        return
            except Exception as e:
                log.warning(f"armed job {jid}: {e}")
                probe = None
            time.sleep(ARMED_POLL)

    def _make_probe(self, job):
        from exchanges import trade_executor as texec
        p, uid = job["params"], job["user_id"]
        factory = self._swap_leg_factory(uid, p["token"])
        if job["kind"] == "open":
            opp = p["opportunity"]
            creds = self._creds(uid, [opp["exchange"]])
            return texec.basis_probe(creds, opp["exchange"], opp["symbol"], factory, "buy",
                                     capital=float(p["capital"]), leverage=int(p["leverage"]))
        pos = self._load_pos(p["position_id"])
        creds = self._creds(uid, [pos["exchange"]])
        return texec.basis_probe(creds, pos["exchange"], pos["symbol"], factory, "sell",
                                 base=float(pos["spot_qty"]))

    def _fire(self, job, read=None, reads=None, first=None) -> bool:
        """Pasa a ejecución si el usuario no tiene otro job corriendo. False → sigue en espera.
        `read`: lectura que disparó; `reads`/`first`: lecturas de la espera. Quedan en params para
        auditar contra lo ejecutado."""
        jid = job["id"]
        with self._submit_lock:
            with self.app.app_context():
                if self.active_job(job["user_id"]):
                    return False
            params = {**job["params"], "fired_at": time.time()}
            if read:
                params["fire_read"] = read
            if reads:
                params["wait_reads"] = reads
            if first:
                params["first_read"] = first
            self._update(jid, status="queued", params_json=params)
        threading.Thread(target=self._run, args=(jid,), daemon=True, name=f"job-{jid}").start()
        return True

    @staticmethod
    def _exec_plan(p):
        """twap para el executor. Tras una espera: los tramos con que se evaluó el basis son el
        mínimo a ejecutar, y el basis debe seguir cerca del umbral al ir a operar."""
        read = p.get("fire_read")
        if not read:
            return p.get("twap") or None
        wait = p["wait"]
        plan = {**(p.get("twap") or {}), "min_slices": int(read.get("slices") or 1),
                "min_basis": float(wait["theta"]) - FIRE_BASIS_MARGIN}
        if wait.get("floor") is not None:
            plan.update(floor=float(wait["floor"]), min_basis=float(wait["floor"]))
        if wait.get("zone"):          # el precio límite de cada tramo es el que manda; la guarda solo evita cancelar seguros
            plan.update(zone=True, min_basis=float(read.get("theta", wait["theta"])))
        return plan

    def _rearm(self, job, res):
        """El basis se fue entre el disparo y el primer tramo: nada se operó, sigue la espera."""
        jid = job["id"]
        params = {k: v for k, v in job["params"].items() if k not in ("fired_at", "fire_read")}
        log.info(f"job {jid}: vuelve a esperar ({res.get('msg')})")
        self._update(jid, status=_ARMED, params_json=params,
                     progress_json={"phase": "armed", "basis_pct": res.get("basis_pct"),
                                    "theta": params["wait"]["theta"], "deadline": params["wait"]["deadline"]})
        timer = threading.Timer(ARMED_POLL, self._watch_armed, args=(jid,))
        timer.daemon = True
        timer.start()

    def _arm_rest(self, job, kind, pos_id, **over):
        """El precio salió de la zona a mitad de la ejecución: lo que falta queda como un job nuevo en espera, con el
        mismo vencimiento. Job nuevo y no `_rearm`: los clientOrderId del anterior ya se usaron."""
        p = {k: v for k, v in job["params"].items() if k not in ("fired_at", "fire_read", "first_read", "wait_reads")}
        if float((p.get("wait") or {}).get("deadline") or 0) - time.time() < REST_MIN_S:
            return None
        with self.app.app_context():
            return self.submit(job["user_id"], kind, {**p, "position_id": int(pos_id), **over})

    def _arm_open_rest(self, job, res, pos_id):
        left = float(job["params"].get("capital") or 0) * (1 - float(res.get("filled_ratio") or 0))
        if not res.get("left_zone") or not pos_id or left < REST_MIN_USD:
            return None
        jid = self._arm_rest(job, "open", pos_id, capital=round(left, 2), topup_of=int(pos_id))
        if jid:
            res["partial_note"] = f"{res.get('partial_note') or 'Ejecución parcial'}; ${left:.0f} siguen en espera (job #{jid})"
        return jid

    def _expire(self, job):
        sym = job["params"].get("symbol", "")
        msg = (f"{sym}: el basis no llegó al umbral en la ventana; no se abrió la posición."
               if job["kind"] == "open" else
               f"{sym}: el precio no llegó al objetivo en la ventana; la posición sigue abierta.")
        self._update(job["id"], status="expired", error=msg)
        action = None
        if job["kind"] == "close":
            # TAC #59: tres cierres vencieron en silencio y la posición siguió abierta hasta el hackeo del puente.
            msg += self._close_cost(job)
            action = {"kind": "WAIT_EXPIRED", "position_id": int(job["params"]["position_id"])}
        self._alert(job["user_id"], sym, msg, severity="WARNING" if action else "INFO", typ="EXEC_WAIT_EXPIRED", action=action)

    def _close_cost(self, job) -> str:
        """Qué deja el precio si se cierra ya, con la última lectura de la espera."""
        read = (job.get("progress") or {})
        pos = self._load_pos(job["params"]["position_id"]) or {}
        if not read.get("px") or read.get("basis_pct") is None:
            return ""
        out = exit_rule.close_now(pos, read["px"], read["px"] / (1 + read["basis_pct"] / 100))
        if not out:
            return ""
        return (f" Cerrar ya deja {out['price_usd']:+.2f} USD de precio, con {float(pos.get('earned_real') or 0):+.2f} USD "
                f"de funding cobrado.")

    def request_fire(self, job):
        """«Ejecutar ya»: la espera termina en el próximo ciclo, con swap."""
        from core.database import db
        params = dict(job.params_json or {})
        params["wait"] = {**params["wait"], "force": True}
        job.params_json = params
        db.session.commit()

    @staticmethod
    def to_dict(job) -> dict:
        return {
            "id": job.id, "kind": job.kind, "status": job.status,
            "params": job.params_json or {}, "progress": job.progress_json or {},
            "result": job.result_json or {}, "error": job.error,
            "position_id": job.position_id, "cancel_requested": bool(job.cancel_requested),
            "created_at": job.created_at.timestamp() if job.created_at else None,
            "updated_at": job.updated_at.timestamp() if job.updated_at else None,
        }

    # ── Persistencia ───────────────────────────────────────────────────
    def _update(self, jid, **fields):
        from core.database import db
        from core.db_models import ExecutionJob
        with self.app.app_context():
            job = ExecutionJob.query.get(jid)
            if not job:
                return
            for k, v in fields.items():
                setattr(job, k, v)
            job.updated_at = datetime.now(timezone.utc)
            db.session.commit()

    def _cancelled(self, jid) -> bool:
        from core.db_models import ExecutionJob
        with self.app.app_context():
            job = ExecutionJob.query.get(jid)
            return bool(job and job.cancel_requested)

    def _load(self, jid):
        from core.db_models import ExecutionJob
        with self.app.app_context():
            job = ExecutionJob.query.get(jid)
            if not job:
                return None
            return {"id": job.id, "user_id": job.user_id, "kind": job.kind,
                    "params": dict(job.params_json or {}), "status": job.status,
                    "created_at": job.created_at, "position_id": job.position_id,
                    "progress": dict(job.progress_json or {})}

    def _alert(self, uid, symbol, msg, severity="CRITICAL", typ="EXEC_FAILURE", action=None):
        if not self.worker or not self.worker.email_notifier:
            return
        ts = int(time.time())
        try:
            self.worker._dispatch_alerts_per_user([{
                "type": typ, "severity": severity, "symbol": symbol, "exchange": "",
                "user_id": uid, "funding_ts": ts,
                "dedup_key": f"{typ}_{symbol}_{uid}_{ts}", "message": msg,
                **({"action": action} if action else {}),
            }])
        except Exception as e:
            log.warning(f"job alert failed: {e}")

    # ── Ejecución ──────────────────────────────────────────────────────
    def _ctx(self, jid):
        from exchanges.trade_executor import ExecContext
        last = {"t": 0, "txs": 0}

        def progress(data):
            # Throttle de escrituras a DB (≥1 s entre updates), salvo un swap nuevo: su hash es lo
            # único que permite reconciliarlo si el proceso muere.
            txs = len(data.get("spot_txs") or [])
            if txs != last["txs"] or time.time() - last["t"] >= 1:
                last.update(t=time.time(), txs=txs)
                self._update(jid, progress_json=data)

        return ExecContext(job_id=jid, progress=progress, cancelled=lambda: self._cancelled(jid))

    def _creds(self, uid, exchanges):
        from core.db_persistence import DBPersistence
        out = {}
        with self.app.app_context():
            dbp = DBPersistence()
            for ex in exchanges:
                c = dbp.load_user_exchange_keys(uid, ex)
                if not c:
                    raise RuntimeError(f"Sin API keys para {ex}")
                out[ex.lower()] = c
        return out

    def _load_wallet(self, uid):
        from core.db_persistence import DBPersistence
        with self.app.app_context():
            return DBPersistence().load_user_wallet(uid, "bsc")

    def _spot_leg_factory(self, uid, params):
        if params.get("spot_venue") != "bsc":
            return None
        return self._swap_leg_factory(uid, params.get("token") or {})

    def _swap_leg_factory(self, uid, token):
        from exchanges import onchain_bsc
        wallet = self._load_wallet(uid)
        if not wallet:
            raise RuntimeError("Configura tu wallet BSC dedicada en la pestaña Cuenta")
        return lambda perp_cli, perp_sym, ctx: onchain_bsc.BscSpotLeg(wallet, token, ctx, perp_cli, perp_sym)

    def _run(self, jid):
        job = self._load(jid)
        if not job:
            return
        self._update(jid, status="running")
        try:
            if job["kind"] == "open":
                self._run_open(job)
            elif job["kind"] == "rebalance":
                from execution import rebalance
                rebalance.run(self, job)
            else:
                self._run_close(job)
        except Exception as e:
            log.exception(f"job {jid} crashed: {e}")
            self._update(jid, status="failed", error=f"{type(e).__name__}: {e}")
            self._alert(job["user_id"], job["params"].get("symbol", ""),
                        f"Job de ejecución #{jid} falló: {e}. Revisa tu cuenta en el exchange.")
        finally:
            if self.syncer:
                self.syncer.request()

    def _run_open(self, job):
        from exchanges import trade_executor as texec
        jid, uid, p = job["id"], job["user_id"], job["params"]
        opp = p["opportunity"]
        mode = opp.get("mode", "spot_perp")
        topup_of = p.get("topup_of")
        if topup_of and not self._load_pos(topup_of):
            self._update(jid, status="cancelled", error="La posición ya no está activa")
            return
        creds = self._creds(uid, [opp.get("exchange", "")])
        ctx = self._ctx(jid)
        res = texec.execute_open(creds, opp, float(p["capital"]), int(p["leverage"]),
                                 dry_run=False,
                                 ctx=ctx, twap=self._exec_plan(p),
                                 spot_leg_factory=self._spot_leg_factory(uid, p))
        if res.get("code") == "BASIS_GONE":
            return self._rearm(job, res)
        fill = res if res.get("ok") else res.get("partial")
        if topup_of:
            return self._finish_topup(job, res, fill, creds, ctx)
        pos_id = None
        if fill and (fill.get("perp_qty") or 0) > 0:
            # entry_time = inicio de la ejecución: el funding cobrado durante un TWAP largo
            # también pertenece a esta posición; las horas en espera de basis, no.
            pos_id = self._save_open_position(uid, jid, opp, p, fill, entry_ms=self._entry_ms(job))
        prot = None
        # También una apertura parcial (falló la cobertura del resto) queda con seguros.
        if pos_id and mode == "spot_perp":
            prot = self._protect(uid, pos_id, creds, ctx, token=p.get("token"))
            res["protection"] = prot
        status = "done" if res.get("ok") else "failed"
        self._update(jid, status=status, result_json=_jsonable(res), position_id=pos_id,
                     error=None if res.get("ok") else res.get("msg"))
        self._arm_open_rest(job, res, pos_id)
        sym = opp.get("symbol", "")
        if res.get("ok"):
            sl_txt = f". Seguros: SL {prot['sl_price']:g}" if prot and prot.get("ok") else ""
            self._alert(uid, sym, f"Posición abierta: spot {res.get('spot_qty') or 0:g} / short "
                        f"{res.get('perp_qty') or 0:g}. Fees ${res.get('entry_fees_usd', 0):.2f}"
                        + sl_txt
                        + (f". {res['partial_note']}" if res.get("partial_note") else ""),
                        severity="INFO", typ="EXEC_DONE")
        elif "unwound" in res or res.get("code") == "HEDGE_FAILED":
            self._alert(uid, sym, f"Fallo al abrir {sym} (auto): {res.get('msg', '')}")

    @staticmethod
    def _entry_ms(job):
        if job["params"].get("fired_at"):
            return int(float(job["params"]["fired_at"]) * 1000)
        started = job.get("created_at")
        return int(started.replace(tzinfo=timezone.utc).timestamp() * 1000) if started else None

    # ── «Completar apertura»: suma a una posición auto existente ──────
    def _finish_topup(self, job, res, fill, creds, ctx):
        """Las piernas nuevas se suman a la posición (BULLA #60: la apertura quedó en 1 de 3
        tramos) y los seguros se re-colocan sobre el total: la venta límite spot solo cubría
        la cantidad anterior y el SL se recalcula con la liquidación nueva."""
        jid, uid, p = job["id"], job["user_id"], job["params"]
        pos_id = int(p["topup_of"])
        sym = p.get("symbol", "")
        added = bool(fill and (fill.get("perp_qty") or 0) > 0)
        if added:
            self._merge_topup(pos_id, jid, fill)
            prot = self._replace_protection(uid, pos_id, creds, ctx, p.get("token"))
            if prot:
                res["protection"] = prot
        status = "done" if res.get("ok") else "failed"
        self._update(jid, status=status, result_json=_jsonable(res), position_id=pos_id,
                     error=None if res.get("ok") else res.get("msg"))
        self._arm_open_rest(job, res, pos_id)
        if res.get("ok"):
            pos = self._load_pos(pos_id) or {}
            self._alert(uid, sym, f"Apertura completada: +spot {res.get('spot_qty') or 0:g} / +short "
                        f"{res.get('perp_qty') or 0:g} → total spot {pos.get('spot_qty') or 0:g} / short "
                        f"{pos.get('perp_qty') or 0:g}. Fees ${res.get('entry_fees_usd', 0):.2f}"
                        + (f". {res['partial_note']}" if res.get("partial_note") else ""),
                        severity="INFO", typ="EXEC_DONE")
        elif "unwound" in res or res.get("code") == "HEDGE_FAILED":
            self._alert(uid, sym, f"Fallo al completar {sym} (auto): {res.get('msg', '')}"
                        + (" Lo cubierto se sumó a la posición." if added else ""))

    def _merge_topup(self, pos_id, jid, fill):
        """Cantidades, capital y fees se suman; precios y basis de entrada se promedian por
        cantidad (el PnL de precio del cierre usa spot_entry_price·qty y entry_price·qty)."""
        from core.database import db
        from core.db_models import UserPosition

        def wavg(q0, p0, q1, p1):
            if p0 is None or p1 is None or q0 + q1 <= 0:
                return p0
            return (q0 * float(p0) + q1 * float(p1)) / (q0 + q1)

        with self.app.app_context():
            row = UserPosition.query.get(int(pos_id))
            sq0, pq0 = float(row.spot_qty or 0), float(row.perp_qty or 0)
            sq1, pq1 = float(fill.get("spot_qty") or 0), float(fill.get("perp_qty") or 0)
            exp0 = float(row.exposure or 0)
            row.spot_entry_price = wavg(sq0, row.spot_entry_price, sq1,
                                        fill.get("spot_avg_price_gross") or fill.get("spot_avg_price"))
            row.entry_price = wavg(pq0, row.entry_price, pq1, fill.get("entry_price"))
            row.entry_basis_pct = wavg(pq0, row.entry_basis_pct, pq1, fill.get("basis_pct"))
            row.spot_qty, row.perp_qty = sq0 + sq1, pq0 + pq1
            row.capital_used = round(float(row.capital_used or 0) + float(fill.get("capital_used") or 0), 4)
            row.exposure = round(exp0 + float(fill.get("exposure") or 0), 4)
            if exp0 > 0 and row.exit_fees_est:
                row.exit_fees_est = float(row.exit_fees_est) * row.exposure / exp0
            row.entry_fees_real = float(row.entry_fees_real or 0) + float(fill.get("entry_fees_usd") or 0)
            slip = (fill.get("entry_slippage") or {}).get("total")
            if slip is not None:
                row.entry_slippage_usd = float(row.entry_slippage_usd or 0) + float(slip)
            pj = list(row.payments_json or [])
            pj.append({"ts": time.time(), "kind": "topup", "job_id": jid,
                       "spot_qty": sq1, "perp_qty": pq1, "basis_pct": fill.get("basis_pct"),
                       "order_ids": fill.get("order_ids", []), "legs": fill.get("legs", []),
                       "note": "Apertura completada" + (f" — {fill['partial_note']}"
                                                        if fill.get("partial_note") else "")})
            row.payments_json = pj
            db.session.commit()

    # ── Seguros (SL del short + venta límite del spot) ─────────────────
    def _save_protection(self, pos_id, prot):
        from core.database import db
        from core.db_models import UserPosition
        with self.app.app_context():
            row = UserPosition.query.get(int(pos_id))
            if row:
                row.protection_json = _jsonable(prot)
                db.session.commit()

    def _load_pos(self, pos_id):
        from core.db_models import UserPosition
        from core.db_persistence import DBPersistence
        with self.app.app_context():
            row = UserPosition.query.get(int(pos_id))
            return DBPersistence()._pos_to_dict(row) if row and row.status == "active" else None

    def _bsc_args(self, uid, pos, token=None):
        if pos.get("spot_venue") != "bsc":
            return None, None
        if not token:
            with self.app.app_context():
                token = position_token(pos)
        return self._load_wallet(uid), token

    def _protect(self, uid, pos_id, creds, ctx=None, token=None, anchor=None):
        """Coloca los seguros de una posición spot_perp recién abierta y los
        persiste. Un fallo nunca deshace la posición: alerta para ponerlos a mano.
        `anchor`: precio del último rebalanceo spot→margen (re-ancla el SL)."""
        from exchanges import trade_executor as texec
        pos = self._load_pos(pos_id)
        if not pos:
            return None
        sym = pos.get("symbol", "")
        try:
            wallet, token = self._bsc_args(uid, pos, token)
            prot = texec.place_protection(creds, pos, ctx=ctx, wallet=wallet, token=token, anchor=anchor)
        except Exception as e:
            log.exception(f"place_protection pos={pos_id}: {e}")
            prot = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
        if not prot.get("ok"):
            prot = {**prot, "status": "failed"}
            self._alert(uid, sym, f"Seguros NO colocados en {sym}: {prot.get('msg')}. "
                                  f"Pon el SL del short y la venta del spot manualmente.")
        elif prot.get("errors"):
            self._alert(uid, sym, f"Seguros incompletos en {sym} (SL {prot['sl_price']:g}): "
                                  + "; ".join(prot["errors"]))
        self._save_protection(pos_id, prot)
        return prot

    def _replace_protection(self, uid, pos_id, creds, ctx=None, token=None):
        """Cambió la cantidad de la posición: cancela los seguros previos y los coloca sobre lo que
        hay ahora. None si no se re-colocaron (no se pudieron cancelar o alguno ya se llenó)."""
        from exchanges import trade_executor as texec
        pos = self._load_pos(pos_id)
        if not pos:
            return None
        sym = pos.get("symbol", "")
        if pos.get("protection"):
            try:
                wallet, _ = self._bsc_args(uid, pos, token)
                hit = texec.cancel_protection(creds, pos, wallet)
            except Exception as e:
                log.exception(f"cancelar seguros pos={pos_id}: {e}")
                self._alert(uid, sym, f"La cantidad de {sym} cambió, pero los seguros previos no se "
                                      f"pudieron reemplazar ({e}): cubren solo la cantidad anterior. "
                                      f"Revisa los seguros.", severity="WARNING")
                return None
            if any(float(hit.get(k) or 0) > 0 for k in ("perp_filled", "spot_filled")):
                # Un seguro se llenó durante la ejecución: el vigilante cierra la otra pierna.
                self._alert(uid, sym, f"Un seguro de {sym} se llenó durante la ejecución; no se "
                                      f"re-colocan. Revisa la posición.")
                return None
        return self._protect(uid, pos_id, creds, ctx, token=token)

    def _restore_protection(self, uid, pos, creds, token=None):
        """Tras un cierre fallido/parcial: si los seguros se cancelaron, se vuelven
        a poner sobre lo que queda abierto."""
        from exchanges import trade_executor as texec
        prot = pos.get("protection") or {}
        if prot.get("status") not in ("active", "runner") or (pos.get("exchange") or "").lower()                 not in texec.PROTECTION_EXCHANGES:
            return
        try:
            wallet, _ = self._bsc_args(uid, pos, token)
            st = texec.protection_status(creds, pos, wallet)
            if "open" in (st["perp"], st["spot"], st.get("tp")):
                return
        except Exception as e:
            log.warning(f"protection status pos={pos.get('id')}: {e}")
        self._protect(uid, pos["id"], creds, token=token, anchor=prot.get("anchor"))

    def _save_open_position(self, uid, jid, opp, p, fill, entry_ms=None) -> int:
        from core.db_persistence import DBPersistence
        from portfolio.manager import open_position
        # Estimaciones (fees est., steps) del camino bookkeeping, sin validar
        # capital: ya se validó al crear el job y las órdenes ya se ejecutaron.
        ok, result = open_position({"total_capital": 1e15, "max_positions": 10 ** 9,
                                    "positions": []}, opp, float(p["capital"]), int(p["leverage"]))
        pos = result["position"] if ok else {
            "symbol": opp.get("symbol"), "exchange": opp.get("exchange", ""),
            "mode": opp.get("mode", "spot_perp"), "entry_time": int(time.time() * 1000),
            "ih": opp.get("interval_hours", 8),
            "entry_fr": opp.get("funding_rate", opp.get("rate_differential", 0)),
        }
        is_binance = (opp.get("exchange") or "").lower() == "binance" and pos.get("mode") == "spot_perp"
        if entry_ms:
            pos["entry_time"] = entry_ms
        pos.update({
            "entry_price": fill.get("entry_price") or pos.get("entry_price"),
            "entry_fees_real": fill.get("entry_fees_usd"),
            "capital_used": round(fill.get("capital_used") or float(p["capital"]), 4),
            "exposure": round(fill.get("exposure") or pos.get("exposure", 0), 4),
            "leverage": int(p["leverage"]),
            "auto_executed": True, "source": "auto", "job_id": jid,
            "spot_qty": fill.get("spot_qty"), "perp_qty": fill.get("perp_qty"),
            "spot_venue": fill.get("spot_venue", ""),
            "entry_basis_pct": fill.get("basis_pct"),
            "spot_entry_price": fill.get("spot_avg_price_gross") or fill.get("spot_avg_price"),
            "entry_slippage_usd": (fill.get("entry_slippage") or {}).get("total"),
            "entry_mode": fill.get("entry_mode", ""),
            "earnings_source": "real" if is_binance else "estimated",
            "payments_json": [{
                "ts": time.time(), "kind": "auto_open", "job_id": jid,
                # Qué esperaba el bot al entrar: permite atribuir el PnL realizado
                # al modelo vs heurístico (user_history no lo guardaba).
                "entry_model_prediction": opp.get("model_prediction"),
                "entry_score": opp.get("score"), "entry_score_heuristic": opp.get("score_heuristic"),
                "entry_confidence": opp.get("confidence"),
                "entry_consensus": opp.get("consensus"),
                "entry_apr_p10": opp.get("apr_p10"), "entry_apr_p90": opp.get("apr_p90"),
                "order_ids": fill.get("order_ids", []), "legs": fill.get("legs", []),
                "note": "Auto-ejecutado" + (f" — {fill['partial_note']}" if fill.get("partial_note") else ""),
            }],
        })
        try:
            with self.app.app_context():
                return DBPersistence().save_position(uid, pos)
        except Exception as e:
            log.exception(f"save position after fills FAILED job={jid}: {e}")
            self._alert(uid, opp.get("symbol", ""),
                        f"Órdenes ejecutadas pero NO se pudo guardar la posición (job #{jid}): {e}. "
                        f"Impórtala desde Cuenta → Binance.")
            return None

    def _run_close(self, job):
        from core.db_models import UserPosition
        from core.db_persistence import DBPersistence
        from exchanges import trade_executor as texec
        jid, uid, p = job["id"], job["user_id"], job["params"]
        with self.app.app_context():
            row = UserPosition.query.filter_by(id=int(p["position_id"]), user_id=uid,
                                               status="active").first()
            if not row:
                self._update(jid, status="failed", error="Posición no encontrada")
                return
            pos = DBPersistence()._pos_to_dict(row)
            token = p.get("token") or (position_token(pos) if pos.get("spot_venue") == "bsc" else None) or {}
        creds = self._creds(uid, [pos.get("exchange", "")])
        res = texec.execute_close(creds, pos, dry_run=False, ctx=self._ctx(jid),
                                  twap=self._exec_plan(p),
                                  spot_leg_factory=self._spot_leg_factory(
                                      uid, {**p, "spot_venue": pos.get("spot_venue"), "token": token}))
        if res.get("code") == "BASIS_GONE":
            return self._rearm(job, res)
        sym = pos.get("symbol", "")
        if res.get("price_pnl_unknown"):
            self._alert(uid, sym, f"{sym}: el short se cerró fuera de basyo y su recompra no se pudo "
                                  f"leer ({res['price_pnl_unknown']}). El PnL de precio queda sin "
                                  f"calcular; revísalo y corrígelo a mano.", severity="WARNING")
        if not res.get("ok"):
            self._update(jid, status="failed", result_json=_jsonable(res), error=res.get("msg"))
            self._alert(uid, sym, f"Fallo al cerrar {sym} (auto): {res.get('msg', '')}")
            # Si algo se ejecutó, ajustar cantidades registradas (y sus fees reales).
            if res.get("spot_sold") or res.get("perp_closed") or _protection_qty(res):
                self._apply_partial_close(pos, res, add_fees=float(res.get("exit_fees_usd") or 0))
            self._restore_protection(uid, self._load_pos(pos["id"]) or pos, creds, p.get("token"))
            return

        exit_fees = float(res.get("exit_fees_usd") or 0)
        if res.get("left_zone") and not res.get("spot_sold") and not res.get("perp_closed") and not _protection_qty(res):
            # La zona se fue entre la guarda y el primer tramo: los seguros ya se habían cancelado.
            self._restore_protection(uid, pos, creds, p.get("token"))
            return self._rearm(job, {"msg": res.get("partial_note")})
        if not res.get("spot_sold") and not res.get("perp_closed") and \
                (res.get("partial_note") or not res.get("complete", True)):
            # Nada se ejecutó: es un fallo, no un cierre parcial (antes quedaba 'done' sin alerta).
            msg = res.get("partial_note") or "No se ejecutó ninguna orden"
            self._update(jid, status="failed", result_json=_jsonable(res), error=msg)
            self._alert(uid, sym, f"Fallo al cerrar {sym} (auto): {msg}. La posición sigue abierta.")
            if _protection_qty(res):
                # Los seguros sí cerraron una pierna (p. ej. el SL): registrarla, o el
                # reintento la daría por abierta y perdería su PnL (AGT #44, 2026-10-23).
                self._apply_partial_close(pos, res, add_fees=exit_fees)
            self._restore_protection(uid, pos, creds, p.get("token"))
            return
        if res.get("complete", True) and not res.get("partial_note"):
            # Último income real antes de cerrar (captura el pago más reciente).
            self._final_income(uid, pos)
            self._finalize_close(uid, pos, exit_fees, res, jid)
            pp = res.get("price_pnl")
            self._alert(uid, sym, f"Posición cerrada. Fees salida ${exit_fees:.2f}"
                        + (f". PnL de precio (basis+slippage) ${pp:+.2f}" if pp is not None else ""),
                        severity="INFO", typ="EXEC_DONE")
            self._update(jid, status="done", result_json=_jsonable(res))
        else:
            self._apply_partial_close(pos, res, add_fees=exit_fees)
            self._update(jid, status="done", result_json=_jsonable(res),
                         error=res.get("partial_note"))
            remaining = self._load_pos(pos["id"])
            if remaining:
                self._restore_protection(uid, remaining, creds, p.get("token"))
                if res.get("left_zone") and not _protection_qty(res):
                    rest = self._arm_rest(job, "close", pos["id"])
                    self._alert(uid, sym, f"Cierre a medias: vendidos {res.get('spot_sold') or 0:g} en zona favorable. El precio "
                                f"salió de la zona; quedan {remaining.get('spot_qty') or 0:g} con sus seguros"
                                + (f", en espera (job #{rest})." if rest else ". La espera venció: vuelve a pedir el cierre."),
                                severity="INFO", typ="EXEC_DONE")

    def _apply_partial_close(self, pos, res, add_fees=0.0):
        from core.database import db
        from core.db_models import UserPosition
        with self.app.app_context():
            row = UserPosition.query.get(int(pos["id"]))
            if not row:
                return
            pf = res.get("protection_filled") or {}
            if row.spot_qty is not None:
                row.spot_qty = max(0.0, (row.spot_qty or 0) - float(res.get("spot_sold") or 0)
                                   - float(pf.get("spot_filled") or 0))
            if row.perp_qty is not None:
                # El short cerrado fuera de basyo ya no existe aunque su recompra no se encuentre.
                row.perp_qty = max(0.0, (row.perp_qty or 0) - float(res.get("perp_closed") or 0)
                                   - float(pf.get("perp_filled") or 0)
                                   - float((res.get("perp_external") or {}).get("missing") or 0))
            if res.get("protection_filled") is not None and row.protection_json:
                # El cierre ya canceló (o vio llenados) los seguros: que un reintento no
                # intente cancelarlos otra vez. _restore_protection los repone si aplica.
                prot = dict(row.protection_json)
                tp_filled = float(pf.get("tp_filled") or 0)
                for leg, filled in (("perp", float(pf.get("perp_filled") or 0) - tp_filled),
                                    ("tp", tp_filled), ("spot", float(pf.get("spot_filled") or 0))):
                    if (prot.get(leg) or {}).get("status") == "open":
                        prot[leg] = {**prot[leg], "status": "filled" if filled > 1e-12 else "canceled"}
                row.protection_json = prot
            if add_fees:
                row.exit_fees_real = (row.exit_fees_real or 0) + add_fees
            if res.get("price_pnl") is not None:
                row.realized_price_pnl = (row.realized_price_pnl or 0) + float(res["price_pnl"])
            pj = list(row.payments_json or [])
            pj.append({"ts": time.time(), "kind": "auto_close_partial",
                       "order_ids": res.get("order_ids", []), "legs": res.get("legs", []),
                       "price_pnl": res.get("price_pnl"), "exec": res.get("exec"),
                       "price_pnl_unknown": res.get("price_pnl_unknown"),
                       "note": res.get("partial_note") or res.get("msg", "")})
            row.payments_json = pj
            db.session.commit()

    def _final_income(self, uid, pos):
        if not self.syncer or (pos.get("exchange") or "").lower() != "binance" \
                or pos.get("source") not in ("auto", "imported"):
            return
        try:
            from exchanges.binance_account import BinanceAccount
            creds = self._creds(uid, [pos["exchange"]])[pos["exchange"].lower()]
            self.syncer.update_real_earnings(BinanceAccount(creds), pos)
        except Exception as e:
            log.warning(f"final income sync failed: {e}")

    def _finalize_close(self, uid, pos, exit_fees, res, jid):
        from core.database import db
        from core.db_models import UserPosition, UserHistory
        from core.db_persistence import DBPersistence
        from portfolio.manager import position_fees
        with self.app.app_context():
            row = UserPosition.query.get(int(pos["id"]))
            if not row or row.status != "active":
                return
            symbol = row.symbol
            row.exit_fees_real = (row.exit_fees_real or 0) + exit_fees
            if row.protection_json:
                row.protection_json = {**row.protection_json, "status": "closed",
                                       "closed_at": time.time()}
            db.session.commit()
            el_h = (time.time() - (row.entry_time or 0) / 1000) / 3600
            _e, _x, fees, _ = position_fees({
                "entry_fees": row.entry_fees or 0, "exit_fees_est": row.exit_fees_est or 0,
                "entry_fees_real": row.entry_fees_real, "exit_fees_real": row.exit_fees_real,
            })
            earned = row.earned_real or 0
            pnl = real_net_breakdown(row, res)
            DBPersistence().close_position(row.id, {
                "reason": "auto", "hours": el_h, "fees": fees,
                "net_earned": earned + (pnl["price_pnl"] or 0) - fees, **pnl,
            })
            hist = (UserHistory.query.filter_by(user_id=uid, symbol=symbol)
                    .order_by(UserHistory.id.desc()).first())
            if hist:
                ids = ", ".join(str(i) for i in res.get("order_ids", []))
                px = ""
                if res.get("spot_exit_price") and res.get("perp_exit_price"):
                    px = f" spot@{res['spot_exit_price']:.6g} perp@{res['perp_exit_price']:.6g}"
                hist.notes = (hist.notes or "") + (
                    f"Auto-cierre job #{jid} orders=[{ids}]{px} @ {datetime.now().isoformat()}\n")
                db.session.commit()
        for k in [k for k in list(self.worker._notified_alerts) if symbol in k]:
            self.worker._notified_alerts.pop(k, None)

    # ── Recuperación tras reinicio ─────────────────────────────────────
    def _recover(self):
        time.sleep(10)
        from core.db_models import ExecutionJob
        try:
            with self.app.app_context():
                stale = [(j.id, j.status, j.kind) for j in
                         ExecutionJob.query.filter(ExecutionJob.status.in_(_ACTIVE + (_ARMED,))).all()]
                # Aperturas que un arranque anterior no pudo reconciliar (FOLKS, job #84): las piernas
                # existen sin posición ni seguros. Solo aperturas nuevas: no llegaron a registrarse.
                since = datetime.now(timezone.utc) - timedelta(days=RECONCILE_MAX_AGE_DAYS)
                stale += [(j.id, j.status, j.kind) for j in ExecutionJob.query.filter(
                    ExecutionJob.status == "interrupted", ExecutionJob.kind == "open",
                    ExecutionJob.position_id.is_(None), ExecutionJob.created_at >= since,
                    ExecutionJob.error.like(NOT_RECONCILED + "%")).all()
                    if not self._active_symbol(j.user_id, (j.params_json or {}).get("symbol"))]
        except Exception as e:
            log.warning(f"job recovery query failed: {e}")
            return
        for jid, status, kind in stale:
            if kind == "rebalance":
                # Fracción y mark eran del momento del disparo: no se repite a ciegas. Si ya
                # había operado, el estado de cada etapa está en payments_json de la posición.
                self._update(jid, status="cancelled" if status == "queued" else "interrupted",
                             error="Rebalanceo interrumpido por reinicio; el vigilante lo re-evalúa")
                if status != "queued":
                    job = self._load(jid)
                    self._alert(job["user_id"], job["params"].get("symbol", ""),
                                f"Rebalanceo #{jid} interrumpido por reinicio: revisa cantidades, USDT en "
                                f"tránsito y margen aislado de la posición.", severity="WARNING")
                continue
            if status == _ARMED:
                # Sin órdenes vivas: la espera continúa donde iba.
                threading.Thread(target=self._watch_armed, args=(jid,), daemon=True).start()
                continue
            if status == "queued":
                threading.Thread(target=self._run, args=(jid,), daemon=True).start()
                continue
            try:
                self._reconcile(jid)
            except Exception as e:
                log.exception(f"reconcile job {jid} failed: {e}")
                self._update(jid, status="interrupted",
                             error=f"{NOT_RECONCILED}: {e} — revisa el exchange")
                job = self._load(jid)
                if job:
                    self._alert(job["user_id"], job["params"].get("symbol", ""),
                                f"Job #{jid} interrumpido por reinicio y no se pudo reconciliar: "
                                f"{e}. Revisa tu cuenta.")

    def _reconcile(self, jid):
        from core.database import db
        from core.db_models import UserPosition
        from core.db_persistence import DBPersistence
        from exchanges import trade_executor as texec
        # Un contenedor viejo aún vivo deja de operar y, si termina él mismo, ya guardó el resultado.
        retry = self._load(jid)["status"] == "interrupted"
        self._update(jid, cancel_requested=True, status="running")
        if not retry:
            time.sleep(RECONCILE_GRACE_S)
        job = self._load(jid)
        if job["status"] != "running":
            return
        uid, p = job["user_id"], job["params"]
        if (p.get("spot_venue") == "bsc" or (job["kind"] != "open" and
                                             (self._load_pos(p["position_id"]) or {}).get("spot_venue") == "bsc")):
            return self._reconcile_onchain(job)
        if job["kind"] == "open":
            opp = p["opportunity"]
            symbol, exchange = opp.get("symbol", ""), opp.get("exchange", "")
            pos = None
        else:
            with self.app.app_context():
                row = UserPosition.query.get(int(p["position_id"]))
                pos = DBPersistence()._pos_to_dict(row) if row else {}
            symbol, exchange = pos.get("symbol", ""), pos.get("exchange", "")
            opp = None
        mode = (opp or pos or {}).get("mode", "spot_perp")
        if mode != "spot_perp":
            raise RuntimeError("reconciliación automática solo para spot_perp")
        if p.get("topup_of"):
            # Guardaría una posición nueva en vez de sumar a la existente.
            raise RuntimeError("reconciliación automática no soporta «Completar apertura»")
        creds = self._creds(uid, [exchange])[exchange.lower()]
        since_ms = int(job["created_at"].replace(tzinfo=timezone.utc).timestamp() * 1000) - 60_000 \
            if job["created_at"] else int((time.time() - 86400) * 1000)
        rec = texec.reconcile_spot_perp(creds, exchange, symbol, f"bsy{jid}-", since_ms,
                                        job["kind"], pos)
        pos_id = None
        if job["kind"] == "open":
            if rec["perp_qty"] > 0:
                mark = texec._mid_price(texec._build_client(exchange, creds, "swap"),
                                        texec.to_ccxt_symbol(symbol, "swap"), opp.get("price", 0))
                pos_id = self._save_open_position(uid, jid, opp, p, {
                    "spot_qty": rec["spot_qty"], "perp_qty": rec["perp_qty"],
                    "entry_price": mark, "entry_fees_usd": rec["fees_usd"],
                    "exposure": rec["perp_qty"] * mark, "spot_venue": exchange.lower(),
                    "capital_used": rec["spot_qty"] * mark + rec["perp_qty"] * mark / max(1, int(p["leverage"])),
                    "entry_mode": "reconciled", "partial_note": rec["msg"],
                }, entry_ms=self._entry_ms(job))
                if pos_id:
                    self._protect(uid, pos_id, {exchange.lower(): creds})
        else:
            with self.app.app_context():
                row = UserPosition.query.get(int(p["position_id"]))
                if row:
                    row.spot_qty, row.perp_qty = rec["spot_qty"], rec["perp_qty"]
                    db.session.commit()
            if rec["perp_qty"] <= 0 and rec["spot_qty"] <= 0:
                self._finalize_close(uid, pos, rec["fees_usd"], {"order_ids": []}, jid)
        self._update(jid, status="interrupted", position_id=pos_id or job.get("position_id"),
                     result_json={"reconciled": rec}, error=f"Interrumpido por reinicio. {rec['msg']}")
        self._alert(uid, symbol, f"Job #{jid} interrumpido por reinicio. {rec['msg']}",
                    severity="WARNING")


    def _active_symbol(self, uid, symbol):
        """Posición activa del usuario en el símbolo (requiere app context)."""
        from core.db_models import UserPosition
        return UserPosition.query.filter_by(user_id=uid, symbol=symbol, status="active").first()

    def _reconcile_onchain(self, job):
        """Job con pierna spot en BSC: registra lo ejecutado y repone los seguros. No sigue
        comprando ni vendiendo el resto: lo decide el usuario («Completar apertura» o cerrar)."""
        from core.db_models import UserPosition
        from exchanges import trade_executor as texec
        jid, uid, p, opening = job["id"], job["user_id"], job["params"], job["kind"] == "open"
        sym = p.get("symbol") or (p.get("opportunity") or {}).get("symbol", "")
        base_id = p.get("topup_of") if opening else p["position_id"]
        pos = self._load_pos(base_id) if base_id else None
        if base_id and not pos:
            raise RuntimeError(f"la posición {base_id} ya no está activa")
        sym = sym or pos["symbol"]
        exchange = (pos or p["opportunity"]).get("exchange", "")
        with self.app.app_context():
            prev = None if base_id else self._active_symbol(uid, sym)
            prev = (prev.id, prev.job_id) if prev else None
            other = sum(float(r.spot_qty or 0) for r in UserPosition.query.filter_by(
                user_id=uid, symbol=sym, status="active", spot_venue="bsc") if r.id != int(base_id or 0))
            token = p.get("token") or (position_token(pos) if pos else None)
        if prev and prev[1] != jid:
            raise RuntimeError(f"ya hay otra posición activa de {sym} (#{prev[0]})")
        creds = self._creds(uid, [exchange])
        if prev:
            # Murió entre guardar la posición y cerrar el job.
            if not (self._load_pos(prev[0]) or {}).get("protection"):
                self._protect(uid, prev[0], creds, token=token)
            self._update(jid, status="interrupted", position_id=prev[0],
                         error="Interrumpido por reinicio; la posición ya estaba registrada")
            return
        if not token:
            raise RuntimeError(f"sin datos del token BSC de {sym}")
        since_ms = int(job["created_at"].replace(tzinfo=timezone.utc).timestamp() * 1000) - 60_000
        for attempt in range(RECONCILE_TRIES):
            try:
                rec = texec.reconcile_onchain(
                    creds[exchange.lower()], exchange, sym, f"bsy{jid}-", since_ms, job["kind"],
                    self._swap_leg_factory(uid, token), progress=job["progress"], position=pos,
                    other_spot=other, basis_pct=(p.get("fire_read") or {}).get("basis_pct"))
                break
            except Exception as e:
                if attempt == RECONCILE_TRIES - 1:
                    raise
                log.warning(f"reconcile job {jid} intento {attempt + 1}: {e}")
                time.sleep(RECONCILE_GRACE_S)

        note = f"Interrumpido por reinicio. {rec['msg']}"
        pos_id = int(base_id) if base_id else None
        ids = rec["spot_txs"] + rec["perp_ids"]
        legs = [{"side": "buy" if opening else "sell", "kind": "spot", "exchange": "BSC",
                 "amount": rec["spot_qty"], "price": rec["spot_px"], "order_ids": rec["spot_txs"]},
                {"side": "sell" if opening else "buy", "kind": "perp", "exchange": exchange,
                 "amount": rec["perp_qty"], "price": rec["perp_px"], "order_ids": rec["perp_ids"]}]
        if opening and rec["perp_qty"] > 0:
            exposure = rec["perp_qty"] * rec["perp_px"]
            fill = {"spot_qty": rec["spot_qty"], "perp_qty": rec["perp_qty"], "entry_price": rec["perp_px"],
                    "spot_avg_price_gross": rec["spot_px"], "entry_fees_usd": rec["fees_usd"],
                    "exposure": exposure, "spot_venue": "bsc", "entry_mode": "reconciled",
                    "capital_used": rec["spot_usdt"] + exposure / max(1, int(p["leverage"])),
                    "basis_pct": round((rec["perp_px"] / rec["spot_px"] - 1) * 100, 4) if rec["spot_px"] else None,
                    "partial_note": note, "order_ids": ids, "legs": legs}
            if pos_id:
                self._merge_topup(pos_id, jid, fill)
                self._replace_protection(uid, pos_id, creds, token=token)
            else:
                pos_id = self._save_open_position(uid, jid, p["opportunity"], p, fill, entry_ms=self._entry_ms(job))
                if pos_id:
                    self._protect(uid, pos_id, creds, token=token)
            note += f". Van {fill['capital_used']:.0f} de {float(p['capital']):.0f} USD; el resto, con «Completar apertura»"
        elif not opening:
            self._reconcile_close(uid, jid, pos, rec, ids, legs, note, creds, token)
            note += ". Posición cerrada" if rec["flat"] else ". El resto sigue abierto: vuelve a cerrarla si quieres"
        self._update(jid, status="interrupted", position_id=pos_id, error=note,
                     result_json={"reconciled": _jsonable(rec)})
        self._alert(uid, sym, f"Job #{jid}: {note}",
                    severity="CRITICAL" if "FALLIDO" in str(rec["adjusted"]) else "WARNING")

    def _reconcile_close(self, uid, jid, pos, rec, ids, legs, note, creds, token):
        sold, bought = rec["spot_qty"], rec["perp_qty"]
        unknown = ("el job no guardó sus swaps" if rec["estimated"] else
                   "el short se cerró fuera del job interrumpido" if rec["short_missing"] else None)
        spot_in, perp_in = pos.get("spot_entry_price"), pos.get("entry_price")
        pnl = None
        if not unknown and spot_in and perp_in:
            pnl = round(rec["spot_usdt"] - spot_in * sold + perp_in * bought - rec["perp_cost"], 6)
        res = {"spot_sold": sold, "perp_closed": bought, "price_pnl": pnl, "price_pnl_unknown": unknown,
               "spot_exit_price": rec["spot_px"], "perp_exit_price": rec["perp_px"], "order_ids": ids,
               "legs": legs, "partial_note": note,
               "exec": {"spot_entry": spot_in, "perp_entry": perp_in, "spot_exit": rec["spot_px"],
                        "perp_exit": rec["perp_px"], "spot_qty_out": sold, "perp_qty_out": bought}}
        if rec["flat"]:
            self._final_income(uid, pos)
            self._finalize_close(uid, pos, rec["fees_usd"], res, jid)
            return
        if sold or bought:
            self._apply_partial_close(pos, res, add_fees=rec["fees_usd"])
        if not rec["short_missing"]:
            # El cierre los cancela al empezar: lo que queda abierto estaba sin seguros.
            self._replace_protection(uid, pos["id"], creds, token=token)


def real_net_breakdown(row, res) -> dict:
    """PnL de precio total (parciales + este cierre), slippage entrada+salida y el
    detalle de ejecución para user_history. Neto real = funding + price_pnl − fees.

    price_pnl None (falta precio de entrada) → el neto queda funding − fees como antes.
    Si alguna ejecución no pudo leer la recompra de un short cerrado fuera de basyo
    (`price_pnl_unknown`), el total es None: sumar solo la otra pierna lo inflaría.
    """
    partial = getattr(row, "realized_price_pnl", None)
    this = res.get("price_pnl")
    price_pnl = None if this is None and partial is None else round((partial or 0) + (this or 0), 6)
    if res.get("price_pnl_unknown") or any(
            isinstance(p, dict) and p.get("price_pnl_unknown")
            for p in (getattr(row, "payments_json", None) or [])):
        price_pnl = None
    exit_slip = (res.get("exit_slippage") or {}).get("total")
    entry_slip = getattr(row, "entry_slippage_usd", None)
    slip = None if exit_slip is None and entry_slip is None else round((entry_slip or 0) + (exit_slip or 0), 6)
    ex = dict(res.get("exec") or {})
    ex.update({"entry_basis_pct": getattr(row, "entry_basis_pct", None),
               "entry_slippage_usd": entry_slip, "partial_price_pnl": partial})
    return {"price_pnl": price_pnl, "slippage_usd": slip, "exec": _jsonable(ex)}


def _protection_qty(res) -> float:
    """Cantidad cerrada sin órdenes de este cierre: lo que llenaron los seguros (SL /
    venta límite) y el short cerrado fuera de basyo."""
    pf = res.get("protection_filled") or {}
    return (float(pf.get("perp_filled") or 0) + float(pf.get("spot_filled") or 0)
            + float((res.get("perp_external") or {}).get("missing") or 0))


def _jsonable(obj):
    """Copia JSON-safe (floats/None/str) del resultado del executor."""
    import json
    try:
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"repr": str(obj)}
