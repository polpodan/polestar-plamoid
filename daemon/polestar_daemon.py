#!/usr/bin/env python3
"""
Polestar KDE Plasmoid Daemon v2.0
- Compatible pypolestar 1.x (API moderne — pas de monkey-patching)
- Données riches via gRPC (puissance, ampères, SOC cible, type de charge)
- Serveur HTTP local sur port 47268 (GET /data, POST /config)
"""

import asyncio
import json
import logging
import sys
import signal
import threading
from datetime import datetime, timezone
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

# ─── Chemins ──────────────────────────────────────────────────────────────────
CONFIG_FILE = Path.home() / ".config"  / "polestar-plasmoid" / "config.json"
DATA_FILE   = Path.home() / ".local"   / "share" / "polestar-plasmoid" / "data.json"
LOG_FILE    = Path.home() / ".local"   / "share" / "polestar-plasmoid" / "daemon.log"

REFRESH_INTERVAL = 300  # 5 minutes

# ─── Logging ──────────────────────────────────────────────────────────────────
DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("polestar-daemon")


# ─── Helpers JSON ─────────────────────────────────────────────────────────────
def write_status(status: str, error: str = ""):
    payload = {"status": status, "last_update": datetime.now(timezone.utc).isoformat()}
    if error:
        payload["error"] = error
    DATA_FILE.write_text(json.dumps(payload, indent=2))


def _safe_str(val) -> str | None:
    """Convertit une valeur enum ou None en chaîne lisible."""
    if val is None:
        return None
    s = str(val)
    # Les enums pypolestar 1.x retournent directement la valeur lisible
    return s


def write_data(car_info, telematics, grpc_battery, grpc_target_soc, username: str):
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
        "status": "ok",
        "last_update": datetime.now(timezone.utc).isoformat(),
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
    DATA_FILE.write_text(json.dumps(data, indent=2, default=str))
    log.info(
        f"✅ Données OK — {data['car']['model']} | "
        f"Batterie: {level_pct}% | "
        f"Autonomie: {range_km} km"
        + (f" | Charge: {charging_power_w/1000:.1f} kW" if charging_power_w else "")
    )


# ─── Serveur HTTP local ───────────────────────────────────────────────────────
def start_http_server():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # silencieux

        def do_GET(self):
            if self.path == "/data":
                try:
                    body = DATA_FILE.read_bytes() if DATA_FILE.exists() \
                           else b'{"status":"loading"}'
                except Exception:
                    body = b'{"status":"error","error":"read failed"}'
                self._respond(200, body, "application/json")
            elif self.path == "/car.jpg":
                img_paths = [
                    Path.home() / ".local/share/plasma/plasmoids/com.polestar.plasmoid/contents/images/polestar_car.jpg",
                    Path.home() / ".local/share/polestar-plasmoid/polestar_car.jpg",
                ]
                img_data = None
                for p in img_paths:
                    if p.exists():
                        img_data = p.read_bytes()
                        break
                if img_data:
                    self._respond(200, img_data, "image/jpeg")
                else:
                    self._respond(404, b"", "image/jpeg")
            else:
                self._respond(404, b'{"status":"not found"}', "application/json")

        def do_POST(self):
            if self.path == "/config":
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                try:
                    new_conf = json.loads(post_data)
                    current = json.loads(CONFIG_FILE.read_text()) if CONFIG_FILE.exists() else {}
                    current.update({
                        "username": new_conf.get("username", current.get("username")),
                        "password": new_conf.get("password", current.get("password")),
                        "vin":      new_conf.get("vin", current.get("vin"))
                    })
                    CONFIG_FILE.write_text(json.dumps(current, indent=2))
                    log.info("Configuration mise à jour via le plasmoid.")
                    self._respond(200, b'{"status":"ok"}', "application/json")
                except Exception as e:
                    log.error(f"Erreur mise à jour config: {e}")
                    self._respond(500, json.dumps({"status":"error", "error": str(e)}).encode(), "application/json")
            else:
                self._respond(404, b'{"status":"not found"}', "application/json")

        def _respond(self, code, body, content_type):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 47268), Handler)
    log.info("Serveur HTTP démarré → http://127.0.0.1:47268/data")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()


# ─── Boucle principale ────────────────────────────────────────────────────────
async def fetch_loop():
    try:
        from pypolestar import PolestarApi
    except ImportError:
        write_status("error", "pypolestar non installé dans le venv")
        sys.exit(1)

    if not CONFIG_FILE.exists():
        write_status("error", f"Config introuvable: {CONFIG_FILE}")
        sys.exit(1)

    start_http_server()
    write_status("connecting")
    log.info("Daemon Polestar v2.0 démarré (pypolestar 1.x).")

    while True:
        api = None
        try:
            # Relire la config à chaque cycle
            raw = json.loads(CONFIG_FILE.read_text())
            username = raw["username"]
            password = raw["password"]
            vin = (raw.get("vin") or "").strip() or None
            if vin and vin.lower() in ("null", "none"):
                vin = None

            log.info(f"Connexion API (VIN configuré: {vin or 'aucun — auto-détection'})")

            api = PolestarApi(
                username=username,
                password=password,
                vins=[vin] if vin else None,
            )
            await api.async_init()

            # Récupérer le VIN si absent
            available = api.get_available_vins()
            if not available:
                write_status("error", "Aucun véhicule trouvé dans le compte.")
                await asyncio.sleep(REFRESH_INTERVAL)
                continue

            if not vin:
                vin = available[0]
                raw["vin"] = vin
                CONFIG_FILE.write_text(json.dumps(raw, indent=2))
                log.info(f"VIN auto-détecté et sauvegardé: {vin}")
            elif vin not in available:
                log.warning(f"VIN {vin} non trouvé. VINs disponibles: {available}. Utilisation du premier.")
                vin = available[0]

            log.info(f"Récupération télémétrie pour VIN {vin}…")
            await api.update_latest_data(
                vin=vin,
                update_telematics=True,
                update_grpc=True,
            )

            car_info     = api.get_car_information(vin=vin)
            telematics   = api.get_car_telematics(vin=vin)
            grpc_battery = api.get_grpc_battery(vin=vin)
            grpc_soc     = api.get_grpc_target_soc(vin=vin)

            if car_info is None:
                write_status("error", f"VIN '{vin}' non reconnu.")
                await asyncio.sleep(REFRESH_INTERVAL)
                continue

            if telematics is None and grpc_battery is None:
                write_status("error", f"Pas de données pour VIN {vin}.")
                await asyncio.sleep(REFRESH_INTERVAL)
                continue

            write_data(car_info, telematics, grpc_battery, grpc_soc, username)

        except Exception as e:
            log.error(f"Erreur: {e}", exc_info=True)
            write_status("error", str(e))
        finally:
            if api is not None:
                try:
                    await api.async_logout()
                except Exception:
                    pass

        log.info(f"Prochain rafraîchissement dans {REFRESH_INTERVAL}s…")
        await asyncio.sleep(REFRESH_INTERVAL)


# ─── Mode "once" (test / rafraîchissement manuel) ─────────────────────────────
async def run_once():
    try:
        from pypolestar import PolestarApi
    except ImportError:
        write_status("error", "pypolestar non installé dans le venv")
        return

    try:
        raw = json.loads(CONFIG_FILE.read_text())
        vin = (raw.get("vin") or "").strip() or None
        username = raw["username"]
        password = raw["password"]

        api = PolestarApi(username=username, password=password, vins=[vin] if vin else None)
        await api.async_init()

        available = api.get_available_vins()
        if not available:
            write_status("error", "Aucun véhicule trouvé.")
            return

        if not vin:
            vin = available[0]
            raw["vin"] = vin
            CONFIG_FILE.write_text(json.dumps(raw, indent=2))

        await api.update_latest_data(vin=vin, update_telematics=True, update_grpc=True)

        write_data(
            api.get_car_information(vin=vin),
            api.get_car_telematics(vin=vin),
            api.get_grpc_battery(vin=vin),
            api.get_grpc_target_soc(vin=vin),
            username,
        )
    except Exception as e:
        write_status("error", str(e))
        log.error(str(e), exc_info=True)
    finally:
        try:
            await api.async_logout()
        except Exception:
            pass


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGINT,  lambda *_: sys.exit(0))

    if len(sys.argv) > 1 and sys.argv[1] == "once":
        asyncio.run(run_once())
    else:
        asyncio.run(fetch_loop())
