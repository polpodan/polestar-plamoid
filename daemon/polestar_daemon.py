#!/usr/bin/env python3
"""
Polestar KDE Plasmoid Daemon v2.1
- Une seule session pypolestar, gardée ouverte (le jeton est renouvelé, pas le login)
- Données riches via gRPC (puissance, ampères, SOC cible, type de charge)
- Serveur HTTP local sur 127.0.0.1:47268 :
    GET  /data     dernières données connues + état
    POST /refresh  interroge Polestar maintenant
    POST /config   change les identifiants
  Les POST exigent l'en-tête X-Polestar-Plasmoid : un site web ne peut pas l'envoyer
  sans une autorisation CORS, que ce serveur n'accorde jamais.
"""

import asyncio
import contextlib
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

REFRESH_INTERVAL   = 300   # 5 minutes
MIN_MANUAL_REFRESH = 30    # délai minimal entre deux rafraîchissements manuels
HTTP_TIMEOUT       = 30
MAX_BODY           = 8192
CLIENT_HEADER      = "X-Polestar-Plasmoid"

# Attente après un échec : (première attente, maximum), doublée à chaque échec.
BACKOFF = {
    "network":     (60, 900),
    "credentials": (900, 21600),  # ne pas risquer de faire bloquer le compte
    "other":       (300, 3600),
}

# ─── Logging (journald seulement : journalctl --user -u polestar-plasmoid) ────
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s", stream=sys.stdout)
for _name in ("httpx", "httpcore", "gql", "backoff"):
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


def update_config(changes: dict):
    """Fusionne username/password/vin. Un VIN vide redemande l'auto-détection."""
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
    with _config_lock:
        try:
            current = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                current = {}
        except (FileNotFoundError, json.JSONDecodeError):
            current = {}
        current.update(clean)
        write_private(CONFIG_FILE, json.dumps(current, indent=2, ensure_ascii=False))


# ─── État partagé avec le widget ──────────────────────────────────────────────
class State:
    """Dernières données connues + état. Une erreur n'efface jamais les données."""

    def __init__(self):
        self._lock = threading.Lock()
        self._payload = {"status": "connecting", "refreshing": False}
        with contextlib.suppress(OSError, ValueError):
            old = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(old, dict) and old.get("battery"):
                old.pop("error", None)
                self._payload = {**old, "status": "connecting", "refreshing": False}

    def body(self) -> bytes:
        with self._lock:
            return json.dumps(self._payload, default=str).encode()

    def _save(self):
        try:
            write_private(DATA_FILE, json.dumps(self._payload, indent=2, default=str))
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

    def forget(self):
        """Compte ou véhicule changé : les anciennes données ne valent plus."""
        with self._lock:
            self._payload = {"status": "connecting", "refreshing": True}


def _safe_str(val) -> str | None:
    """Convertit une valeur enum ou None en chaîne lisible."""
    if val is None:
        return None
    s = str(val)
    # Les enums pypolestar 1.x retournent directement la valeur lisible
    return s


def build_data(car_info, telematics, grpc_battery, grpc_target_soc, username: str) -> dict:
    battery  = telematics.battery   if telematics else None
    odometer = telematics.odometer  if telematics else None
    health   = telematics.health    if telematics else None

    # ── Fusion GraphQL + gRPC pour la batterie ──────────────────────────────
    # gRPC est plus riche (puissance, ampères, connexion) ; on l'utilise en priorité
    if grpc_battery is not None:
        level_pct              = grpc_battery.battery_charge_level_percentage
        range_km               = grpc_battery.estimated_distance_to_empty_km
        charging_status        = _safe_str(grpc_battery.charging_status)
        charger_connected      = _safe_str(grpc_battery.charger_connection_status)
        charging_power_w       = grpc_battery.charging_power_watts
        charging_current_a     = grpc_battery.charging_current_amps
        time_to_full_min       = grpc_battery.estimated_charging_time_to_full_minutes
        avg_consumption        = grpc_battery.average_energy_consumption_kwh_per_100km
        charging_type          = _safe_str(grpc_battery.charging_type)
        battery_updated        = grpc_battery.timestamp.isoformat() if grpc_battery.timestamp else None
    elif battery is not None:
        level_pct              = battery.battery_charge_level_percentage
        range_km               = battery.estimated_distance_to_empty_km
        charging_status        = _safe_str(battery.charging_status)
        charger_connected      = _safe_str(battery.charger_connection_status)
        charging_power_w       = battery.charging_power_watts
        charging_current_a     = battery.charging_current_amps
        time_to_full_min       = battery.estimated_charging_time_to_full_minutes
        avg_consumption        = battery.average_energy_consumption_kwh_per_100km
        charging_type          = None
        battery_updated        = battery.event_updated_timestamp.isoformat() \
                                 if battery and battery.event_updated_timestamp else None
    else:
        level_pct = range_km = charging_status = charger_connected = None
        charging_power_w = charging_current_a = time_to_full_min = avg_consumption = None
        charging_type = battery_updated = None

    # Estimation plein à 100% (calcul local)
    estimated_full_range_km = None
    if level_pct and range_km and 0 < level_pct <= 100:
        estimated_full_range_km = round(range_km / level_pct * 100, 1)

    # ── Limite de charge (SOC cible) ─────────────────────────────────────────
    charge_limit_pct = None
    if grpc_target_soc is not None:
        charge_limit_pct = grpc_target_soc.battery_charge_target_level

    data = {
        "car": {
            "vin":              getattr(car_info, "vin", None),
            "username":         username,
            "model":            getattr(car_info, "model_name", "Polestar"),
            "model_year":       getattr(car_info, "model_year", None),
            "software_version": getattr(car_info, "software_version", None),
        },
        "battery": {
            "level_pct":              level_pct,
            "range_km":               range_km,
            "charging_status":        charging_status,
            "charger_connected":      charger_connected,
            "charging_power_w":       charging_power_w,
            "charging_current_a":     charging_current_a,
            "charging_type":          charging_type,
            "time_to_full_min":       time_to_full_min,
            "avg_consumption_kwh100": avg_consumption,
            "estimated_full_range_km": estimated_full_range_km,
            "charge_limit_pct":       charge_limit_pct,
            "updated": battery_updated,
        },
        "odometer": {
            "km": round(odometer.odometer_meters / 1000, 1)
                  if odometer and odometer.odometer_meters is not None else None,
            "trip_auto_km":  getattr(odometer, "trip_meter_automatic_km", None),
            "trip_manual_km": getattr(odometer, "trip_meter_manual_km", None),
            "avg_speed_kmh": getattr(odometer, "average_speed_km_per_hour", None),
            "updated": odometer.event_updated_timestamp.isoformat()
                       if odometer and odometer.event_updated_timestamp else None,
        },
        # safety non exposé par l'API non-officielle actuelle
        "safety": None,
        "health": {
            "service_warning":        _safe_str(getattr(health, "service_warning", None)),
            "days_to_service":        getattr(health, "days_to_service", None),
            "distance_to_service_km": getattr(health, "distance_to_service_km", None),
            "brake_fluid":            _safe_str(getattr(health, "brake_fluid_level_warning", None)),
            "coolant":                _safe_str(getattr(health, "engine_coolant_level_warning", None)),
            "oil":                    _safe_str(getattr(health, "oil_level_warning", None)),
            "updated": health.event_updated_timestamp.isoformat()
                       if health and health.event_updated_timestamp else None,
        } if health else None,
    }
    log.info(
        f"✅ Données OK — {data['car']['model']} | "
        f"Batterie: {level_pct}% | "
        f"Autonomie: {range_km} km"
        + (f" | Charge: {charging_power_w/1000:.1f} kW" if charging_power_w else "")
    )
    return data


# ─── Serveur HTTP local ───────────────────────────────────────────────────────
def start_http_server(state: State, request_refresh, config_changed) -> ThreadingHTTPServer:
    """request_refresh() -> bool et config_changed() sont appelés depuis le thread HTTP."""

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
            elif self.path == "/car.jpg":
                self._car_image()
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
            else:
                self._json(404, {"status": "not found"})

        def _config(self):
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= MAX_BODY:
                    raise ValueError("taille invalide")
                changes = json.loads(self.rfile.read(length))
                if not isinstance(changes, dict):
                    raise ValueError("objet JSON attendu")
                update_config(changes)
            except ValueError as e:
                self._json(400, {"status": "error", "error": str(e)})
                return
            except OSError as e:
                log.error(f"Erreur mise à jour config: {e}")
                self._json(500, {"status": "error", "error": str(e)})
                return
            log.info("Configuration mise à jour via le plasmoid.")
            config_changed()
            self._json(200, {"status": "ok"})

        def _car_image(self):
            for p in (
                Path.home() / ".local/share/plasma/plasmoids/com.polestar.plasmoid/contents/images/polestar_car.jpg",
                DATA_DIR / "polestar_car.jpg",
            ):
                with contextlib.suppress(OSError):
                    self._respond(200, p.read_bytes(), "image/jpeg")
                    return
            self._respond(404, b"", "image/jpeg")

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
    """Garde un PolestarApi ouvert d'un cycle à l'autre et le ferme proprement."""

    def __init__(self):
        self.api = None
        self._client = None

    async def fetch(self, conf: dict) -> dict:
        import httpx
        from pypolestar import PolestarApi
        from pypolestar.const import GRPC_BATTERY_DATA, GRPC_TARGET_SOC_DATA

        if self.api is None:
            log.info(f"Connexion à Polestar (VIN: {mask_vin(clean_vin(conf.get('vin')))})")
            self._client = httpx.AsyncClient(timeout=HTTP_TIMEOUT)
            api = PolestarApi(conf["username"], conf["password"], client_session=self._client)
            self.api = api
            await api.async_init()
        api = self.api

        vin = self._pick_vin(api, conf)

        # gRPC est facultatif à la connexion : le rétablir s'il manquait.
        if api.grpc_client and not api.grpc_client.c3_channel:
            try:
                await api.grpc_client.connect()
            except Exception as e:
                log.warning(f"gRPC indisponible: {e!r}")

        # pypolestar garde l'ancienne valeur si une lecture gRPC échoue : la retirer
        # pour ne pas présenter une vieille charge comme actuelle.
        for key in (GRPC_BATTERY_DATA, GRPC_TARGET_SOC_DATA):
            api.data_by_vin[vin].pop(key, None)

        await api.update_latest_data(vin=vin, update_telematics=True, update_grpc=True)

        telematics = api.get_car_telematics(vin)
        battery = api.get_grpc_battery(vin)
        if telematics is None and battery is None:
            raise NoVehicle(f"Pas de données pour le VIN {mask_vin(vin)}.")
        return build_data(api.get_car_information(vin), telematics, battery,
                          api.get_grpc_target_soc(vin), conf["username"])

    @staticmethod
    def _pick_vin(api, conf: dict) -> str:
        available = sorted(api.get_available_vins())
        if not available:
            raise NoVehicle("Aucun véhicule trouvé dans le compte.")
        vin = clean_vin(conf.get("vin"))
        if vin in available:
            return vin
        if vin:
            log.warning(f"VIN {mask_vin(vin)} absent du compte, utilisation de {mask_vin(available[0])}.")
        return available[0]

    async def close(self):
        api, client, self.api, self._client = self.api, self._client, None, None
        if api is not None:
            # async_logout() ne ferme ni les sessions GraphQL ni le client HTTP.
            for step in (api.gql_client_private.close_async, api.gql_client_public.close_async, api.async_logout):
                with contextlib.suppress(Exception):
                    await step()
        if client is not None:
            with contextlib.suppress(Exception):
                await client.aclose()


def classify(exc: BaseException) -> tuple[str, str]:
    """(type d'échec pour BACKOFF, message pour le widget)."""
    import httpx
    from pypolestar.exceptions import PolestarAuthFailedException

    chain, e = [], exc
    while e is not None and e not in chain:
        chain.append(e)
        e = e.__cause__ or e.__context__
    if any(isinstance(e, PolestarAuthFailedException) for e in chain):
        return "credentials", "Connexion refusée par Polestar : vérifiez le courriel et le mot de passe."
    if any(isinstance(e, (httpx.TransportError, OSError, TimeoutError)) for e in chain):
        return "network", "Polestar est injoignable pour le moment (réseau ou serveur)."
    return "other", str(exc) or type(exc).__name__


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

    # Appelés depuis le thread HTTP
    def request_refresh(self) -> bool:
        with self._manual_lock:
            if time.monotonic() - self._last_manual < MIN_MANUAL_REFRESH:
                return False
            self._last_manual = time.monotonic()
        self.state.refreshing(True)
        self.loop.call_soon_threadsafe(self.wake.set)
        return True

    def config_changed(self):
        self.new_config = True  # avant forget() : un cycle en cours ne doit plus publier
        self.state.forget()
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
            data = await self.session.fetch(conf)
        except Exception as e:
            failures += 1
            kind, message = classify(e)
            delay = backoff_delay(kind, failures)
            log.error(f"Échec n° {failures} ({kind}): {e!r} — nouvel essai dans {delay}s")
            if not self.new_config:
                self.state.error(message)
            if kind != "network" or not self.session.api or not self.session.api.get_available_vins():
                await self.session.close()
            return failures, delay
        # Identifiants changés pendant la requête : ces données sont périmées.
        if not self.new_config:
            self.state.success(data)
        return 0, REFRESH_INTERVAL

    async def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            self.loop.add_signal_handler(sig, self.stop)
        server = start_http_server(self.state, self.request_refresh, self.config_changed)
        log.info("Daemon Polestar v2.1 démarré.")
        failures = 0
        try:
            while not self.stopping.is_set():
                self.wake.clear()
                if self.new_config:
                    self.new_config = False
                    failures = 0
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
        import pypolestar  # noqa: F401
    except ImportError:
        State().error("pypolestar n'est pas installé dans le venv : relancez install.sh.")
        return 1
    if sys.argv[1:] == ["once"]:
        return await run_once()
    await Daemon().run()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
