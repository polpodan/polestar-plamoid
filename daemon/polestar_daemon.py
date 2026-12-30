#!/usr/bin/env python3
"""
Polestar KDE Plasmoid Daemon v2.4
- Lecture seule, sauf la climatisation (« climate_control »), le verrouillage (« lock_control »)
  et la limite de charge (« charge_control ») si l'utilisateur les active ; tout est désactivé par défaut
- Bibliothèque unofficial-polestar-api (mêmes services que l'application mobile)
- Une seule session gardée ouverte ; le jeton reste en mémoire
- Position de la voiture : désactivée par défaut, jamais écrite sur le disque
- Serveur HTTP local sur 127.0.0.1:47268 :
    GET  /data     dernières données connues + état
    POST /refresh  interroge Polestar maintenant
    POST /config   change les réglages
    POST /climate  démarre ou arrête la climatisation (si activé)
    POST /lock     verrouille ou déverrouille les portières (si activé)
    POST /charge   change la limite de charge (si activé)
  Les POST exigent l'en-tête X-Polestar-Plasmoid : un site web ne peut pas l'envoyer
  sans une autorisation CORS, que ce serveur n'accorde jamais.
"""

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
import signal
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ─── Chemins et réglages ──────────────────────────────────────────────────────
CONFIG_DIR  = Path(os.environ.get("POLESTAR_CONFIG_DIR", Path.home() / ".config" / "polestar-plasmoid"))
DATA_DIR    = Path(os.environ.get("POLESTAR_DATA_DIR", Path.home() / ".local" / "share" / "polestar-plasmoid"))
CONFIG_FILE = CONFIG_DIR / "config.json"
DATA_FILE   = DATA_DIR / "data.json"
PORT        = int(os.environ.get("POLESTAR_PORT", "47268"))

# Des lectures trop fréquentes auraient fait bloquer des comptes environ 48 h, même
# dans l'application officielle : ne pas descendre sous 15 minutes.
REFRESH_INTERVAL   = 900
MIN_MANUAL_REFRESH = 60    # délai minimal entre deux rafraîchissements manuels
SLOW_EVERY         = 6 * 3600  # version logicielle, limite d'ampérage
CALL_TIMEOUT       = 20
MIN_COMMAND_DELAY  = 15    # délai minimal entre deux commandes
COMMAND_WAIT       = 60    # au-delà, une commande en attente est abandonnée plutôt qu'envoyée en retard
COMMAND_TIMEOUT    = 60
STATE_CHECKS       = (5, 20)  # relectures de l'état après une commande
CLIMATE_TEMP       = (16, 28)  # °C
CHARGE_LIMITS      = range(50, 101, 5)  # %
# action : (réglage qui l'autorise, lecture qui montre son effet)
COMMANDS = {
    "start":  ("climate_control", "climate"),
    "stop":   ("climate_control", "climate"),
    "lock":   ("lock_control", "exterior"),
    "unlock": ("lock_control", "exterior"),
    "limit":  ("charge_control", "target_soc"),
}
CONTROLS = ("climate_control", "lock_control", "charge_control")
LOGIN_TIMEOUT      = 90
MAX_BODY           = 8192
CLIENT_HEADER      = "X-Polestar-Plasmoid"
SCHEMA             = 2     # format de /data et de data.json

# Attente après un échec : (première attente, maximum), doublée à chaque échec.
BACKOFF = {
    "network":     (60, 900),
    "credentials": (900, 21600),  # ne pas risquer de faire bloquer le compte
    "limited":     (3600, 43200),  # Polestar demande de ralentir
    "other":       (300, 3600),
}

# ─── Logging (journald seulement : journalctl --user -u polestar-plasmoid) ────
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s", stream=sys.stdout)
for _name in ("httpx", "httpcore", "hpack", "h2", "grpclib"):
    logging.getLogger(_name).setLevel(logging.WARNING)
log = logging.getLogger("polestar-daemon")


# ─── Helpers ──────────────────────────────────────────────────────────────────
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def mask_vin(vin: str | None) -> str:
    return f"…{vin[-6:]}" if vin else "auto-détection"


def write_private(path: Path, text: str):
    """Écriture atomique, lisible par l'utilisateur seulement (0600)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # créé en 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def clean_vin(value) -> str | None:
    vin = (value or "").strip().upper()
    return None if vin in ("", "NULL", "NONE") else vin


_config_lock = threading.Lock()


def read_config() -> dict | None:
    """Retourne la config, ou None si elle est absente ou incomplète."""
    try:
        conf = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(conf, dict) or not conf.get("username") or not conf.get("password"):
        return None
    return conf


def update_config(changes: dict) -> set[str]:
    """Fusionne les réglages et retourne les clés modifiées.

    Un VIN vide redemande l'auto-détection.
    """
    clean = {}
    for key in ("username", "password", "vin"):
        if key in changes:
            value = changes[key]
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{key} doit être une chaîne")
            if key == "vin":
                clean[key] = clean_vin(value)
            elif value:
                clean[key] = value
    for key in ("show_location", *CONTROLS):
        if key in changes:
            if not isinstance(changes[key], bool):
                raise ValueError(f"{key} doit être un booléen")
            clean[key] = changes[key]
    with _config_lock:
        try:
            current = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                current = {}
        except (FileNotFoundError, json.JSONDecodeError):
            current = {}
        changed = {k for k, v in clean.items() if current.get(k) != v}
        current.update(clean)
        write_private(CONFIG_FILE, json.dumps(current, indent=2, ensure_ascii=False))
    return changed


def allowed(control: str) -> bool:
    try:
        return (read_config() or {}).get(control) is True
    except (OSError, ValueError):
        return False


# ─── État partagé avec le widget ──────────────────────────────────────────────
class State:
    """Dernières données connues + état. Une erreur n'efface jamais les données."""

    def __init__(self):
        self._lock = threading.Lock()
        self._payload = {"status": "connecting", "refreshing": False}
        # Jamais écrits dans data.json
        self._live = {**{c: allowed(c) for c in CONTROLS}, "command": None}
        with contextlib.suppress(OSError, ValueError):
            old = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(old, dict) and old.get("schema") == SCHEMA and old.get("battery"):
                old.pop("error", None)
                self._payload = {**old, "status": "connecting", "refreshing": False}

    def body(self) -> bytes:
        with self._lock:
            return json.dumps({**self._payload, **self._live}, default=str).encode()

    def _save(self):
        try:
            # La position reste en mémoire seulement.
            saved = {k: v for k, v in self._payload.items() if k != "location"}
            write_private(DATA_FILE, json.dumps(saved, indent=2, default=str))
        except OSError as e:
            log.error(f"Écriture de {DATA_FILE} impossible: {e}")

    def refreshing(self, value: bool):
        with self._lock:
            self._payload["refreshing"] = value

    def success(self, data: dict):
        with self._lock:
            self._payload = {**data, "status": "ok", "refreshing": False,
                             "last_update": now_iso(), "last_attempt": now_iso()}
            self._save()

    def error(self, message: str):
        with self._lock:
            self._payload.update(status="error", error=message, refreshing=False, last_attempt=now_iso())
            self._save()

    def control(self, name: str, value: bool):
        with self._lock:
            self._live[name] = value

    def command(self, action: str, state: str, message: str, value: float | None = None):
        """state : pending, ok (confirmée), sent (sans confirmation) ou error."""
        with self._lock:
            self._live["command"] = {"action": action, "state": state, "message": message,
                                     "value": value, "at": now_iso()}

    def part(self, what: str) -> dict | None:
        with self._lock:
            return self._payload.get(PARTS.get(what, what))

    def update_part(self, what: str, value: dict):
        with self._lock:
            if self._payload.get("battery"):
                key = PARTS.get(what, what)
                self._payload[key] = {**(self._payload.get(key) or {}), **value}

    def drop_location(self):
        with self._lock:
            self._payload["location"] = None
            self._payload["show_location"] = False

    def forget(self):
        """Compte ou véhicule changé : les anciennes données ne valent plus."""
        with self._lock:
            self._payload = {"status": "connecting", "refreshing": True}
            self._live["command"] = None


# ─── Conversion des données ───────────────────────────────────────────────────
UNKNOWN = {None, "UNSPECIFIED", "UNDEFINED", "UNKNOWN"}


def name(value) -> str | None:
    """Nom d'une valeur enum, ou None si la voiture ne la fournit pas."""
    n = getattr(value, "name", value)
    return None if n in UNKNOWN else n


def iso(ts) -> str | None:
    if ts is None or not getattr(ts, "seconds", 0):
        return None
    return datetime.fromtimestamp(ts.seconds, timezone.utc).isoformat()


def rounded(value, digits=1):
    return None if value is None else round(value, digits)


def build_battery(b, target_soc, amp_limit) -> dict:
    level, range_km = b.charge_level, b.range_km
    full = round(range_km / level * 100, 1) if level and range_km and 0 < level <= 100 else None
    return {
        "level_pct": level,
        "range_km": range_km,
        "estimated_full_range_km": full,
        "charging_status": name(b.charging_status),
        "charger_connected": name(b.charger_connection_status),
        "charging_power_w": b.power_watts,
        "charging_current_a": b.current_amps,
        "charging_voltage_v": b.voltage_volts,
        "charging_type": name(b.charging_type),
        "time_to_full_min": b.time_to_full,
        "time_to_target_min": b.time_to_target,
        "avg_consumption_kwh100": b.avg_consumption or None,
        # 0 = non fourni
        "charge_limit_pct": (target_soc.target_level or None) if target_soc else None,
        "amp_limit_a": (amp_limit.amperage_limit or None) if amp_limit else None,
        "updated": iso(b.timestamp),
    }


CORNERS = ("front_left", "front_right", "rear_left", "rear_right")


def build_exterior(e) -> dict | None:
    if e is None:
        return None
    parts = {f"door_{c}": getattr(e.doors, c, None) for c in CORNERS}
    parts |= {f"window_{c}": getattr(e.windows, c, None) for c in CORNERS}
    parts |= {
        "hood": getattr(e.hood, "status", None),
        "tailgate": getattr(e.tailgate, "status", None),
        "charge_port": e.tank_lid,
        "sunroof": e.sunroof,
    }
    states = {k: name(getattr(v, "open_status", None)) for k, v in parts.items()}
    known = {k: v for k, v in states.items() if v}
    return {
        "lock": name(getattr(e.central_lock, "lock_status", None)),
        "known": len(known),
        "open": [k for k, v in known.items() if v in ("OPEN", "AJAR")],
    }


def build_health(h) -> dict | None:
    if h is None:
        return None
    # FAILURE n'existe que pour les feux extérieurs.
    lights = [f.name.removesuffix("_warning") for f in dataclasses.fields(h) if name(getattr(h, f.name)) == "FAILURE"]
    return {
        "service_warning": name(h.service_warning),
        "days_to_service": h.days_to_service,
        "distance_to_service_km": h.distance_to_service_km,
        "brake_fluid": name(h.brake_fluid_level_warning),
        "coolant": name(h.engine_coolant_level_warning),
        "washer_fluid": name(h.washer_fluid_level_warning),
        "battery_12v": name(h.low_voltage_battery_warning),
        "failed_lights": lights,
        "updated": iso(h.timestamp),
    }


def build_climate(c) -> dict | None:
    if c is None:
        return None
    status = name(c.running_status)
    return {
        "status": status,
        "active": status in ("ACTIVE", "ACTIVE_WITH_PRECLEANING", "HEATER_ACTIVE"),
        "action": name(c.heat_or_cool_action),
        "time_remaining_min": c.time_remaining,
        "target_c": c.target_temperature_celsius,
    }


def build_limit(target_soc) -> dict | None:
    level = getattr(target_soc, "target_level", 0)  # 0 = non fourni
    return {"charge_limit_pct": level} if level else None


# Lectures refaites après une commande, et leur place dans /data si elle diffère
BUILDERS = {"climate": build_climate, "exterior": build_exterior, "target_soc": build_limit}
PARTS = {"target_soc": "battery"}


def build_software(mycars, info) -> dict | None:
    details = getattr(mycars, "details", None)
    installed = getattr(details, "installed_software_version", None) or None
    state = name(getattr(info, "state", None))
    new = getattr(info, "new_sw_version", None) or None
    pending = bool(new and new != installed and state not in (None, "INSTALLATION_COMPLETED", "INSTALLATION_UNKNOWN"))
    if not installed and not pending:
        return None
    return {"installed": installed, "available": new if pending else None, "state": state if pending else None}


def build_location(loc) -> dict | None:
    c = getattr(loc, "coordinate", None)
    if c is None or (not c.latitude and not c.longitude):
        return None
    return {"lat": round(c.latitude, 6), "lon": round(c.longitude, 6), "updated": iso(loc.timestamp)}


def build_data(car, got: dict, username: str, show_location: bool) -> dict:
    odo, avail, weather = got.get("odometer"), got.get("availability"), got.get("weather")
    details = getattr(got.get("mycars"), "details", None)
    data = {
        "schema": SCHEMA,
        "car": {
            "vin": car.vin,
            "username": username,
            "model": car.model_name or getattr(details, "model_name", None) or "Polestar",
            "model_year": car.model_year or getattr(details, "model_year", None),
        },
        "battery": build_battery(got["battery"], got.get("target_soc"), got.get("amp_limit")),
        "odometer": {
            "km": rounded(odo.odometer_meters / 1000) if odo and odo.odometer_meters else None,
            "trip_auto_km": rounded(odo.trip_meter_automatic_km) if odo else None,
            "trip_manual_km": rounded(odo.trip_meter_manual_km) if odo else None,
            "updated": iso(odo.timestamp) if odo else None,
        },
        "exterior": build_exterior(got.get("exterior")),
        "climate": build_climate(got.get("climate")),
        "health": build_health(got.get("health")),
        "software": build_software(got.get("mycars"), got.get("software_info")),
        "outside_temp_c": rounded(weather.temperature_celsius) if weather else None,
        "availability": {
            "status": name(avail.availability_status),
            "reason": name(avail.unavailable_reason),
            "usage": name(avail.usage_mode),
        } if avail else None,
        "show_location": show_location,
        "location": build_location(got.get("location")) if show_location else None,
    }
    b = data["battery"]
    log.info(f"✅ Données OK — {data['car']['model']} | Batterie: {b['level_pct']}% | Autonomie: {b['range_km']} km")
    return data


# ─── Serveur HTTP local ───────────────────────────────────────────────────────
def start_http_server(state: State, request_refresh, config_changed, request_command) -> ThreadingHTTPServer:
    """request_refresh() -> bool, config_changed(clés) et request_command(action, °C ou %) -> code HTTP
    sont appelés depuis le thread HTTP."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass  # silencieux

        def _allowed(self) -> bool:
            port = self.server.server_address[1]
            # Host : bloque le « DNS rebinding ». Origin : seul un navigateur l'envoie.
            return (self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
                    and self.headers.get("Origin") is None
                    and self.headers.get("Sec-Fetch-Site", "none") == "none")

        def do_GET(self):
            if not self._allowed():
                self._json(403, {"status": "forbidden"})
            elif self.path == "/data":
                self._respond(200, state.body(), "application/json")
            else:
                self._json(404, {"status": "not found"})

        def do_POST(self):
            if not self._allowed() or self.headers.get(CLIENT_HEADER) is None:
                self._json(403, {"status": "forbidden"})
            elif self.path == "/refresh":
                if request_refresh():
                    self._json(202, {"status": "ok"})
                else:
                    self._json(429, {"status": "too soon"})
            elif self.path == "/config":
                self._config()
            elif self.path == "/climate":
                self._command("start", "stop")
            elif self.path == "/lock":
                self._command("lock", "unlock")
            elif self.path == "/charge":
                self._command("limit")
            else:
                self._json(404, {"status": "not found"})

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError("taille invalide")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("objet JSON attendu")
            return body

        def _command(self, *actions):
            try:
                body = self._body()
                action, value = body.get("action"), None
                if action not in actions:
                    raise ValueError("action inconnue")
                if action == "start":
                    value = body.get("temperature")
                    if type(value) not in (int, float) or not CLIMATE_TEMP[0] <= value <= CLIMATE_TEMP[1]:
                        raise ValueError("température invalide")
                elif action == "limit":
                    value = body.get("level")
                    if type(value) is not int or value not in CHARGE_LIMITS:
                        raise ValueError("limite invalide")
            except ValueError as e:
                self._json(400, {"status": "error", "error": str(e)})
                return
            code = request_command(action, value)
            self._json(code, {"status": "ok" if code == 202 else "refused"})

        def _config(self):
            try:
                changed = update_config(self._body())
            except ValueError as e:
                self._json(400, {"status": "error", "error": str(e)})
                return
            except OSError as e:
                log.error(f"Erreur mise à jour config: {e}")
                self._json(500, {"status": "error", "error": str(e)})
                return
            log.info("Configuration mise à jour via le plasmoid.")
            config_changed(changed)
            self._json(200, {"status": "ok"})

        def _json(self, code, payload):
            self._respond(code, json.dumps(payload).encode(), "application/json")

        def _respond(self, code, body, content_type):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info(f"Serveur HTTP démarré → http://127.0.0.1:{server.server_address[1]}/data")
    return server


# ─── Session Polestar ─────────────────────────────────────────────────────────
class NoVehicle(Exception):
    pass


class Session:
    """Garde une connexion ouverte d'un cycle à l'autre et la ferme proprement.

    Seules les méthodes get_* de la voiture sont appelées, plus celles de command(),
    à la demande de l'utilisateur.
    """

    FAST = ("exterior", "odometer", "climate", "availability", "health", "target_soc", "weather")
    SLOW = ("mycars", "software_info", "amp_limit")

    def __init__(self):
        self.api = None
        self.car = None
        self._unsupported: set[str] = set()
        self._slow: dict = {}
        self._slow_at = float("-inf")

    async def fetch(self, conf: dict) -> dict:
        if self.car is None:
            await self._connect(conf)

        # D'abord seule : elle renouvelle au besoin le jeton, que la bibliothèque
        # ne protège pas contre plusieurs renouvellements simultanés.
        async with asyncio.timeout(CALL_TIMEOUT + LOGIN_TIMEOUT):
            battery = await self.car.get_battery()
        if battery is None:
            raise NoVehicle(f"Pas de données pour le VIN {mask_vin(self.car.vin)}.")

        show_location = conf.get("show_location") is True
        names = list(self.FAST) + (["location"] if show_location else [])
        slow_due = time.monotonic() - self._slow_at >= SLOW_EVERY
        if slow_due:
            names += self.SLOW
        limit = asyncio.Semaphore(3)
        results = await asyncio.gather(*(self._optional(n, limit) for n in names))
        got = dict(zip(names, results))
        if slow_due:
            self._slow = {n: got[n] for n in self.SLOW}
            self._slow_at = time.monotonic()
        return build_data(self.car, {**self._slow, **got, "battery": battery}, conf["username"], show_location)

    async def command(self, action: str, value: float | None) -> str:
        """Envoie la commande une fois et retourne le nom du dernier état reçu."""
        async with asyncio.timeout(COMMAND_TIMEOUT):
            if action == "start":
                result = await self.car.start_climate(temperature=float(value))
            elif action == "stop":
                result = await self.car.stop_climate()
            elif action == "lock":
                result = await self.car.lock()
            elif action == "unlock":
                result = await self.car.unlock()
            elif action == "limit":
                from polestar_api.models.common import ChronosStatus
                result = await self.car.set_target_soc(value)
                try:
                    return ChronosStatus(result.response_status.status_code).name
                except ValueError:
                    return "UNKNOWN_ERROR"
            else:
                raise ValueError(f"action inconnue : {action}")
        return getattr(getattr(result.response, "status", None), "name", "UNKNOWN_ERROR")

    async def _connect(self, conf: dict):
        from polestar_api import PolestarApi

        log.info(f"Connexion à Polestar (VIN: {mask_vin(clean_vin(conf.get('vin')))})")
        self.api = PolestarApi(conf["username"], conf["password"])
        async with asyncio.timeout(LOGIN_TIMEOUT):
            await self.api.async_init()
            cars = await self.api.get_vehicles()
        self.car = self._pick(cars, clean_vin(conf.get("vin")))

    async def _optional(self, what: str, limit: asyncio.Semaphore):
        """Une information secondaire : son absence ne doit pas cacher les autres."""
        if what in self._unsupported:
            return None
        async with limit:
            try:
                async with asyncio.timeout(CALL_TIMEOUT):
                    return await getattr(self.car, f"get_{what}")()
            except Exception as e:
                status = getattr(getattr(e, "status", None), "name", None)
                if status == "RESOURCE_EXHAUSTED":
                    raise
                if status in ("UNIMPLEMENTED", "PERMISSION_DENIED", "NOT_FOUND"):
                    self._unsupported.add(what)
                    log.info(f"{what}: non offert pour cette voiture ({status})")
                else:
                    log.warning(f"{what}: lecture impossible ({e!r})")
                return None

    @staticmethod
    def _pick(cars: list, vin: str | None):
        if not cars:
            raise NoVehicle("Aucun véhicule trouvé dans le compte.")
        for car in cars:
            if car.vin == vin:
                return car
        first = min(cars, key=lambda c: c.vin)
        if vin:
            log.warning(f"VIN {mask_vin(vin)} absent du compte, utilisation de {mask_vin(first.vin)}.")
        return first

    async def close(self):
        api, self.api, self.car = self.api, None, None
        self._unsupported.clear()
        self._slow, self._slow_at = {}, float("-inf")
        if api is not None:
            with contextlib.suppress(Exception):
                await api.close()


def classify(exc: BaseException) -> tuple[str, str]:
    """(type d'échec pour BACKOFF, message pour le widget)."""
    import httpx
    from grpclib.exceptions import GRPCError, ProtocolError, StreamTerminatedError
    from polestar_api.exceptions import AuthError, MfaRequiredError

    chain, e = [], exc
    while e is not None and e not in chain:
        chain.append(e)
        e = e.__cause__ or e.__context__
    for e in chain:
        if isinstance(e, MfaRequiredError):
            return "credentials", ("Polestar demande un code de vérification : connectez-vous une fois "
                                   "sur polestar.com, puis cliquez sur Rafraîchir.")
        if isinstance(e, AuthError) and "Invalid username or password" in str(e):
            return "credentials", "Connexion refusée par Polestar : vérifiez le courriel et le mot de passe."
        code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
        if code == 429 or isinstance(e, GRPCError) and e.status.name == "RESOURCE_EXHAUSTED":
            return "limited", "Polestar demande de ralentir : prochain essai dans une heure ou plus."
    if any(isinstance(e, (httpx.TransportError, OSError, StreamTerminatedError, ProtocolError))
           or isinstance(e, GRPCError) and e.status.name in ("UNAVAILABLE", "DEADLINE_EXCEEDED") for e in chain):
        return "network", "Polestar est injoignable pour le moment (réseau ou serveur)."
    if isinstance(exc, GRPCError):
        return "other", f"Polestar a refusé la lecture ({exc.status.name})."
    return "other", str(exc) or type(exc).__name__


COMMAND_ERRORS = {
    "CAR_OFFLINE": "La voiture est hors ligne.",
    "DELIVERY_TIMEOUT": "La voiture n'a pas reçu la commande à temps.",
    "RESPONSE_TIMEOUT": "La voiture n'a pas répondu à temps : vérifiez son état dans l'app Polestar.",
    "NOT_ALLOWED_PRIVACY_ENABLED": "Refusée : le mode confidentialité de la voiture est activé.",
    "NOT_ALLOWED_WRONG_USAGE_MODE": "Refusée : la voiture est en cours d'utilisation.",
    "REPLACED": "Remplacée par une autre demande.",
    "NOT_ALLOWED_CONFLICTING_INVOCATION": "Refusée : une autre commande est en cours.",
}


def command_result(status: str, action: str) -> tuple[str, str]:
    """(état, message) pour le widget."""
    if status in ("SUCCESS", "SYNCED"):
        return "ok", "Confirmée par la voiture."
    if status in ("SENT", "DELIVERED"):
        return "sent", "Envoyée, mais la voiture n'a pas encore confirmé."
    if status == "INVOCATION_SPECIFIC_ERROR" and action == "lock":
        return "error", "La voiture a refusé : vérifiez que les portières et le coffre sont fermés."
    return "error", COMMAND_ERRORS.get(status, f"La voiture a refusé la commande ({status}).")


def effect_seen(action: str, value: float | None, part: dict | None) -> bool:
    """La lecture correspond-elle à l'état demandé ?"""
    if not part:
        return False
    if action in ("start", "stop"):
        return part["active"] == (action == "start")
    if action == "limit":
        return part.get("charge_limit_pct") == value
    return part["lock"] == ("LOCKED" if action == "lock" else "UNLOCKED")


def backoff_delay(kind: str, failures: int) -> int:
    first, maximum = BACKOFF[kind]
    return min(first * 2 ** min(failures - 1, 10), maximum)


# ─── Boucle principale ────────────────────────────────────────────────────────
class Daemon:
    def __init__(self):
        self.state = State()
        self.session = Session()
        self.loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.stopping = asyncio.Event()
        self.new_config = False
        self._last_manual = float("-inf")
        self._manual_lock = threading.Lock()
        # Lectures et commandes passent une à la fois : la bibliothèque ne protège pas
        # le jeton contre plusieurs renouvellements simultanés.
        self._session_lock = asyncio.Lock()
        self._last_command = float("-inf")
        self._command_busy = False
        self._command_tasks: set[asyncio.Task] = set()

    # Appelés depuis le thread HTTP
    def request_refresh(self) -> bool:
        with self._manual_lock:
            if time.monotonic() - self._last_manual < MIN_MANUAL_REFRESH:
                return False
            self._last_manual = time.monotonic()
        self.state.refreshing(True)
        self.loop.call_soon_threadsafe(self.wake.set)
        return True

    def request_command(self, action: str, value: float | None = None) -> int:
        """Code HTTP : 202 acceptée, 403 désactivée, 409 pas connecté, 429 trop tôt."""
        if not allowed(COMMANDS[action][0]):
            return 403
        car = self.session.car
        if car is None or self.new_config:
            return 409
        with self._manual_lock:
            if self._command_busy or time.monotonic() - self._last_command < MIN_COMMAND_DELAY:
                return 429
            self._command_busy = True
            self._last_command = time.monotonic()
        self.state.command(action, "pending", "Envoi à la voiture…", value)
        self.loop.call_soon_threadsafe(self._spawn_command, car, action, value)
        return 202

    def _spawn_command(self, car, action, value):
        task = asyncio.create_task(self._command(car, action, value))
        self._command_tasks.add(task)
        task.add_done_callback(self._command_tasks.discard)

    def _same_car(self, car) -> bool:
        return self.session.car is car and not self.new_config

    async def _command(self, car, action: str, value: float | None):
        what = COMMANDS[action][1]
        stamp = self._last_command
        already = effect_seen(action, value, self.state.part(what))
        try:
            state, message = await self._send(car, action, value)
        finally:
            self._command_busy = False
        if self.new_config:
            return  # compte changé : ce résultat ne concerne plus la voiture affichée
        log.info(f"Commande {action} : {state} — {message}")
        self.state.command(action, state, message, value)
        if state == "error":
            return
        for delay in STATE_CHECKS:
            await asyncio.sleep(delay)
            async with self._session_lock:
                if not self._same_car(car):
                    return
                try:
                    async with asyncio.timeout(CALL_TIMEOUT):
                        part = BUILDERS[what](await getattr(car, f"get_{what}")())
                except Exception as e:
                    log.warning(f"{what}: relecture impossible ({e!r})")
                    return
            if part:
                self.state.update_part(what, part)
            if effect_seen(action, value, part):
                # Le serveur ferme parfois la connexion avant la confirmation : l'état qui
                # vient de changer en tient lieu, sauf si une autre commande a suivi.
                if state == "sent" and not already and self._last_command == stamp:
                    self.state.command(action, "ok", "Confirmée par l'état de la voiture.", value)
                return

    async def _send(self, car, action, value) -> tuple[str, str]:
        try:
            await asyncio.wait_for(self._session_lock.acquire(), COMMAND_WAIT)
        except TimeoutError:
            return "error", "Non envoyée : la connexion à Polestar est occupée. Réessayez."
        try:
            # La voiture, la connexion ou l'autorisation ont pu changer pendant l'attente.
            if not self._same_car(car) or not allowed(COMMANDS[action][0]):
                return "error", "Non envoyée : la connexion ou les réglages ont changé. Réessayez."
            return command_result(await self.session.command(action, value), action)
        except Exception as e:
            kind, message = classify(e)
            log.error(f"Commande {action} : {e!r}")
            if kind == "network":
                message = "Résultat inconnu (réseau) : vérifiez l'état dans l'app Polestar."
            return "error", message
        finally:
            self._session_lock.release()

    def config_changed(self, keys: set[str]):
        for control in keys & set(CONTROLS):
            self.state.control(control, allowed(control))
        if keys & {"username", "password", "vin"}:
            self.new_config = True  # avant forget() : un cycle en cours ne doit plus publier
            self.state.forget()
        elif "show_location" in keys:
            self.state.drop_location()  # effacée tout de suite ; relue si activée
        else:
            return
        self.loop.call_soon_threadsafe(self.wake.set)

    def stop(self):
        self.stopping.set()
        self.wake.set()

    async def _wait(self, delay: float | None):
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.wake.wait(), delay)

    async def cycle(self, failures: int) -> tuple[int, float | None]:
        """Un essai. Retourne (échecs consécutifs, attente ; None = attendre un réveil)."""
        try:
            conf = read_config()
        except (OSError, ValueError) as e:
            log.error(f"Config illisible: {e}")
            conf = None
        if conf is None:
            self.state.error("Aucun identifiant valide : ouvrez les réglages du widget.")
            return 0, None

        self.state.refreshing(True)
        try:
            async with self._session_lock:
                try:
                    data = await self.session.fetch(conf)
                except Exception as e:
                    if classify(e)[0] not in ("network", "limited") or self.session.car is None:
                        await self.session.close()
                    raise
        except Exception as e:
            failures += 1
            kind, message = classify(e)
            delay = backoff_delay(kind, failures)
            log.error(f"Échec n° {failures} ({kind}): {e!r} — nouvel essai dans {delay}s")
            if not self.new_config:
                self.state.error(message)
            return failures, delay
        # Identifiants changés pendant la requête : ces données sont périmées.
        if not self.new_config:
            self.state.success(data)
            # Position désactivée pendant la lecture
            with contextlib.suppress(OSError, ValueError):
                if data["show_location"] and not (read_config() or {}).get("show_location"):
                    self.state.drop_location()
        return 0, REFRESH_INTERVAL

    async def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            self.loop.add_signal_handler(sig, self.stop)
        server = start_http_server(self.state, self.request_refresh, self.config_changed, self.request_command)
        log.info("Daemon Polestar v2.4 démarré.")
        failures = 0
        try:
            while not self.stopping.is_set():
                self.wake.clear()
                if self.new_config:
                    self.new_config = False
                    failures = 0
                    async with self._session_lock:
                        await self.session.close()
                task = asyncio.create_task(self.cycle(failures))
                stopper = asyncio.create_task(self.stopping.wait())
                await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
                stopper.cancel()
                if not task.done():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    break
                failures, delay = task.result()
                if not self.wake.is_set():
                    await self._wait(delay)
        finally:
            server.shutdown()
            server.server_close()
            for t in list(self._command_tasks):
                t.cancel()
            await asyncio.gather(*self._command_tasks, return_exceptions=True)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.session.close(), 5)
            log.info("Daemon arrêté.")


# ─── Mode "once" (test des identifiants) ──────────────────────────────────────
async def run_once() -> int:
    conf = read_config()
    if conf is None:
        log.error(f"Config absente ou incomplète: {CONFIG_FILE}")
        return 1
    state, session = State(), Session()
    try:
        state.success(await session.fetch(conf))
        return 0
    except Exception as e:
        _, message = classify(e)
        log.error(f"{message} ({e!r})")
        state.error(message)
        return 1
    finally:
        await session.close()


async def main() -> int:
    try:
        import polestar_api  # noqa: F401
    except ImportError:
        State().error("unofficial-polestar-api n'est pas installé dans le venv : relancez install.sh.")
        return 1
    if sys.argv[1:] == ["once"]:
        return await run_once()
    await Daemon().run()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
