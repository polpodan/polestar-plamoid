"""Tests hors ligne du daemon, avec un faux PolestarApi.

~/.local/share/polestar-plasmoid/venv/bin/python3 -m unittest discover tests
"""
import asyncio
import http.client
import importlib
import json
import logging
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import httpx
from grpclib.const import Status
from grpclib.exceptions import GRPCError, StreamTerminatedError
from polestar_api.exceptions import ApiError, AuthError, MfaRequiredError
from polestar_api.models.battery import Battery, ChargerConnectionStatus, ChargingStatus
from polestar_api.models.common import ChronosStatus, Timestamp
from polestar_api.models.exterior import (CentralLockStatus, DoorsStatus, DoorStatus, ExteriorStatus, LockStatus,
                                          OpenStatus, TailgateStatus)
from polestar_api.models.climate import ClimatizationInfo, ClimatizationRunningStatus
from polestar_api.models.invocation import InvocationStatus
from polestar_api.models.health import ExteriorLightWarning, Health, LowVoltageBatteryWarning, ServiceWarning

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))
VIN, VIN2 = "YSMTEST0000000001", "YSMTEST0000000002"
H = {"X-Polestar-Plasmoid": "1"}
LAT = 46.812345


class FakeCar:
    """N'accepte que les lectures, les commandes offertes : toute autre méthode fait échouer le test."""

    def __init__(self, vin):
        self.vin, self.model_name, self.model_year = vin, "Polestar 2", 2023

    async def start_climate(self, **kw):
        return await self._command("start", kw)

    async def stop_climate(self):
        return await self._command("stop", {})

    async def lock(self):
        return await self._command("lock", {})

    async def unlock(self):
        return await self._command("unlock", {})

    async def set_target_soc(self, level):
        await self._command("limit", {"level": level})
        return NS(response_status=NS(status_code=FakeApi.command_status))

    async def _command(self, action, kw):
        FakeApi.commands.append((action, kw))
        if FakeApi.command_gate:
            await FakeApi.command_gate.wait()
        if isinstance(FakeApi.command_status, Exception):
            raise FakeApi.command_status
        return NS(response=NS(status=FakeApi.command_status))

    def __getattr__(self, attr):
        if not attr.startswith("get_"):
            raise AssertionError(f"commande interdite : {attr}")

        async def read():
            FakeApi.calls.append(attr)
            err = FakeApi.errors.get(attr)
            if err:
                raise err
            return FakeApi.values.get(attr)
        return read


class FakeApi:
    made, calls, errors, values = [], [], {}, {}
    init_fail = None
    commands, command_status, command_gate = [], InvocationStatus.SUCCESS, None
    vins = [VIN]

    def __init__(self, email, password):
        self.closed = False
        FakeApi.made.append(self)

    async def async_init(self):
        if self.init_fail:
            raise self.init_fail

    async def get_vehicles(self):
        return [FakeCar(v) for v in self.vins]

    async def close(self):
        self.closed = True


def values():
    return {
        "get_battery": Battery(charge_level=80.0, range_km=320, charging_status=ChargingStatus.IDLE,
                               charger_connection_status=ChargerConnectionStatus.CONNECTED,
                               timestamp=Timestamp(seconds=1798064411)),
        "get_target_soc": NS(target_level=90),
        "get_amp_limit": NS(amperage_limit=48),
        "get_odometer": NS(odometer_meters=62205500, trip_meter_automatic_km=35.200001,
                           trip_meter_manual_km=1429.4, timestamp=None),
        "get_exterior": ExteriorStatus(
            central_lock=CentralLockStatus(lock_status=LockStatus.UNLOCKED),
            doors=DoorsStatus(front_left=DoorStatus(open_status=OpenStatus.AJAR),
                              rear_right=DoorStatus(open_status=OpenStatus.CLOSED)),
            tailgate=TailgateStatus(status=DoorStatus(open_status=OpenStatus.OPEN))),
        "get_health": Health(service_warning=ServiceWarning.NO_WARNING,
                             low_voltage_battery_warning=LowVoltageBatteryWarning.TOO_LOW,
                             low_beam_left_warning=ExteriorLightWarning.FAILURE),
        "get_weather": NS(temperature_celsius=-12.34),
        "get_mycars": NS(details=NS(installed_software_version="5.0.10", model_name="Polestar 2", model_year="2023")),
        "get_software_info": NS(new_sw_version="5.0.10", state=NS(name="INSTALLATION_COMPLETED")),
        "get_location": NS(coordinate=NS(latitude=LAT, longitude=-71.2), timestamp=None),
    }


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {"POLESTAR_CONFIG_DIR": f"{self.tmp.name}/c", "POLESTAR_DATA_DIR": f"{self.tmp.name}/d",
               "POLESTAR_PORT": "0"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        import polestar_daemon
        self.d = importlib.reload(polestar_daemon)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        for k, v in dict(made=[], calls=[], errors={}, values=values(), init_fail=None, vins=[VIN],
                         commands=[], command_status=InvocationStatus.SUCCESS, command_gate=None).items():
            setattr(FakeApi, k, v)
        p = mock.patch("polestar_api.PolestarApi", FakeApi)
        p.start()
        self.addCleanup(p.stop)

    def conf(self, **kw):
        self.d.write_private(self.d.CONFIG_FILE, json.dumps({"username": "a@b.c", "password": "p", "vin": VIN, **kw}))

    def data(self, daemon):
        return json.loads(daemon.state.body())


class Cycles(Base):
    async def test_one_login_for_many_cycles(self):
        self.conf()
        dm = self.d.Daemon()
        for _ in range(5):
            self.assertEqual(await dm.cycle(0), (0, 900))
        self.assertEqual((len(FakeApi.made), FakeApi.calls.count("get_battery")), (1, 5))
        self.assertEqual(FakeApi.calls.count("get_mycars"), 1)  # lecture lente
        self.assertEqual(self.data(dm)["software"]["installed"], "5.0.10")
        await dm.session.close()
        self.assertTrue(FakeApi.made[0].closed)

    async def test_conversion(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        d = self.data(dm)
        self.assertEqual(d["exterior"], {"lock": "UNLOCKED", "known": 3, "open": ["door_front_left", "tailgate"]})
        self.assertEqual((d["health"]["failed_lights"], d["health"]["battery_12v"]), (["low_beam_left"], "TOO_LOW"))
        self.assertEqual((d["battery"]["charger_connected"], d["battery"]["charge_limit_pct"]), ("CONNECTED", 90))
        self.assertEqual(d["odometer"]["trip_auto_km"], 35.2)
        self.assertEqual(d["outside_temp_c"], -12.3)
        self.assertEqual(d["software"], {"installed": "5.0.10", "available": None, "state": None})
        self.assertIsNone(d["climate"])

    async def test_location_is_opt_in_and_never_saved(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        self.assertNotIn("get_location", FakeApi.calls)
        self.conf(show_location=True)
        await dm.cycle(0)
        self.assertEqual(self.data(dm)["location"]["lat"], LAT)
        dm.state.error("x")
        self.assertNotIn(str(LAT), self.d.DATA_FILE.read_text())
        dm.config_changed({"show_location"})
        self.assertIsNone(self.data(dm)["location"])
        self.assertFalse(dm.new_config)  # pas de nouvelle connexion

    async def test_optional_failures_do_not_hide_the_rest(self):
        self.conf()
        FakeApi.errors = {"get_health": GRPCError(Status.UNIMPLEMENTED), "get_exterior": GRPCError(Status.INTERNAL)}
        dm = self.d.Daemon()
        for _ in range(2):
            self.assertEqual(await dm.cycle(0), (0, 900))
        d = self.data(dm)
        self.assertEqual((d["status"], d["health"], d["exterior"], d["battery"]["level_pct"]), ("ok", None, None, 80.0))
        self.assertEqual((FakeApi.calls.count("get_health"), FakeApi.calls.count("get_exterior")), (1, 2))

    async def test_network_error_keeps_data_and_session(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        before = self.data(dm)["last_update"]
        FakeApi.errors = {"get_battery": OSError("x")}
        self.assertEqual(await dm.cycle(0), (1, 60))
        self.assertEqual(await dm.cycle(1), (2, 120))
        got = self.data(dm)
        self.assertEqual((got["status"], got["battery"]["level_pct"], got["last_update"]), ("error", 80.0, before))
        FakeApi.errors = {}
        await dm.cycle(2)
        got = self.data(dm)
        self.assertEqual((got["status"], len(FakeApi.made)), ("ok", 1))
        self.assertNotIn("error", got)

    async def test_classify(self):
        for exc, kind in (
            (httpx.ConnectError("x"), "network"), (StreamTerminatedError("x"), "network"), (TimeoutError(), "network"),
            (GRPCError(Status.UNAVAILABLE), "network"), (GRPCError(Status.RESOURCE_EXHAUSTED), "limited"),
            (ApiError("x", 429), "limited"), (MfaRequiredError("x"), "credentials"),
            (AuthError("Invalid username or password"), "credentials"), (AuthError("Keycloak login failed"), "other"),
            (GRPCError(Status.UNAUTHENTICATED), "other"),
        ):
            self.assertEqual(self.d.classify(exc)[0], kind, repr(exc))

    async def test_rate_limit_slows_down(self):
        self.conf()
        FakeApi.errors = {"get_weather": GRPCError(Status.RESOURCE_EXHAUSTED)}
        self.assertEqual(await self.d.Daemon().cycle(0), (1, 3600))

    async def test_bad_password_backs_off(self):
        self.conf()
        FakeApi.init_fail = AuthError("Invalid username or password")
        dm = self.d.Daemon()
        waits, n = [], 0
        for _ in range(7):
            n, w = await dm.cycle(n)
            waits.append(w)
        self.assertEqual(waits, [900, 1800, 3600, 7200, 14400, 21600, 21600])
        self.assertIsNone(dm.session.api)

    async def test_other_error_reconnects(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        FakeApi.errors = {"get_battery": GRPCError(Status.UNAUTHENTICATED)}
        await dm.cycle(0)
        FakeApi.errors = {}
        await dm.cycle(1)
        self.assertEqual(len(FakeApi.made), 2)

    async def test_old_format_is_ignored(self):
        self.d.write_private(self.d.DATA_FILE, json.dumps({"status": "ok", "battery": {"charging_status": "Idle"}}))
        self.assertNotIn("battery", self.data(self.d.Daemon()))

    async def test_vin_choice(self):
        FakeApi.vins = [VIN2, VIN]
        for vin, want in ((VIN2, VIN2), (None, VIN), ("INCONNU", VIN)):
            self.conf(vin=vin)
            dm = self.d.Daemon()
            await dm.cycle(0)
            self.assertEqual(self.data(dm)["car"]["vin"], want)

    async def test_no_config_waits(self):
        dm = self.d.Daemon()
        self.assertEqual(await dm.cycle(0), (0, None))
        self.assertEqual(self.data(dm)["status"], "error")

    async def test_data_survives_restart(self):
        self.conf()
        await self.d.Daemon().cycle(0)
        self.assertEqual(self.data(self.d.Daemon())["battery"]["level_pct"], 80.0)
        self.assertEqual(stat.S_IMODE(self.d.DATA_FILE.stat().st_mode), 0o600)


class Http(Base):
    async def asyncSetUp(self):
        self.dm = self.d.Daemon()
        self.srv = self.d.start_http_server(self.dm.state, self.dm.request_refresh, self.dm.config_changed,
                                            self.dm.request_command)
        self.port = self.srv.server_address[1]

    async def asyncTearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    async def req(self, method, path, body=None, headers=None):
        def go():
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            out = r.status, dict(r.getheaders()), r.read()
            c.close()
            return out
        return await asyncio.to_thread(go)

    async def test_web_pages_are_refused(self):
        body = json.dumps({"username": "pirate"})
        for method, path, h in (
            ("GET", "/data", {"Origin": "https://site.example"}),
            ("GET", "/data", {"Sec-Fetch-Site": "cross-site"}),
            ("GET", "/data", {"Host": f"site.example:{self.port}"}),
            ("POST", "/config", {"Content-Type": "text/plain"}),
            ("POST", "/config", {**H, "Origin": "null"}),
            ("POST", "/config", {**H, "Host": "site.example"}),
            ("POST", "/refresh", {}),
            ("POST", "/climate", {}),
            ("POST", "/lock", {}),
            ("POST", "/charge", {}),
            ("POST", "/lock", {**H, "Origin": "https://site.example"}),
            ("POST", "/climate", {**H, "Origin": "https://site.example"}),
        ):
            code, hdr, _ = await self.req(method, path, body if method == "POST" else None, h)
            self.assertEqual(code, 403, (method, path, h))
            self.assertNotIn("Access-Control-Allow-Origin", hdr)
        self.assertGreaterEqual((await self.req("OPTIONS", "/config", None, {"Origin": "https://x"}))[0], 400)
        self.assertFalse(self.d.CONFIG_FILE.exists())

    async def test_widget_is_served(self):
        code, hdr, body = await self.req("GET", "/data")
        self.assertEqual((code, json.loads(body)["status"]), (200, "connecting"))
        self.assertNotIn("Access-Control-Allow-Origin", hdr)

    async def test_refresh_is_limited(self):
        codes = [(await self.req("POST", "/refresh", None, H))[0] for _ in range(2)]
        self.assertEqual(codes, [202, 429])
        await asyncio.wait_for(self.dm.wake.wait(), 1)

    async def test_config_update(self):
        self.conf()
        pw = 'é"\\ $x'
        code, _, _ = await self.req("POST", "/config", json.dumps({"password": pw, "vin": ""}), H)
        self.assertEqual(code, 200)
        self.assertEqual(self.d.read_config(), {"username": "a@b.c", "password": pw, "vin": None})
        self.assertEqual(stat.S_IMODE(self.d.CONFIG_FILE.stat().st_mode), 0o600)
        self.assertTrue(self.dm.new_config)
        for bad in ("[]", "{", json.dumps({"username": 5}), '{"show_location": 1}', '{"climate_control": 1}',
                    '{"lock_control": "oui"}', "x" * 9000):
            self.assertEqual((await self.req("POST", "/config", bad, H))[0], 400)


class Climate(Http):
    """Hérite du serveur ; les tests de Http ne sont pas rejoués."""
    START = {"action": "start", "temperature": 21}

    async def asyncSetUp(self):
        self.d.STATE_CHECKS = (0, 0)
        self.conf(climate_control=True)
        await super().asyncSetUp()
        await self.dm.cycle(0)

    async def asyncTearDown(self):
        for t in list(self.dm._command_tasks):
            t.cancel()
        await super().asyncTearDown()

    async def post(self, body, path="/climate"):
        return (await self.req("POST", path, json.dumps(body), H))[0]

    async def done(self):
        for _ in range(200):
            if (self.data(self.dm)["command"] or {}).get("state") != "pending" and not self.dm._command_tasks:
                return self.data(self.dm)["command"]
            await asyncio.sleep(0.01)
        self.fail("délai dépassé")

    async def test_start_then_stop(self):
        FakeApi.values["get_climate"] = ClimatizationInfo(running_status=ClimatizationRunningStatus.ACTIVE, time_remaining=30)
        self.assertEqual(await self.post(self.START), 202)
        self.assertEqual((await self.done())["state"], "ok")
        self.assertTrue(self.data(self.dm)["climate"]["active"])
        self.assertEqual(await self.post({"action": "stop"}), 429)  # trop tôt
        self.dm._last_command = float("-inf")
        self.assertEqual(await self.post({"action": "stop"}), 202)
        await self.done()
        self.assertEqual(FakeApi.commands, [("start", {"temperature": 21.0}), ("stop", {})])
        self.assertNotIn('"command"', self.d.DATA_FILE.read_text())

    async def test_disabled_by_default(self):
        self.conf()
        self.assertEqual(await self.post(self.START), 403)
        self.assertFalse(self.data(self.d.Daemon())["climate_control"])
        self.assertEqual(FakeApi.commands, [])

    async def test_setting_is_live_without_reconnecting(self):
        for value in (False, True):
            await self.req("POST", "/config", json.dumps({"climate_control": value}), H)
            self.assertIs(self.data(self.dm)["climate_control"], value)
        self.assertFalse(self.dm.new_config)

    async def test_bad_requests(self):
        for bad in ({}, {"action": "unlock"}, {"action": "start"}, {"action": ["stop"]}, *({"action": "start", "temperature": t}
                    for t in (15, 29, "21", True, None, float("nan")))):
            self.assertEqual(await self.post(bad), 400, bad)
        self.assertEqual(FakeApi.commands, [])

    async def test_not_connected(self):
        await self.dm.session.close()
        self.assertEqual(await self.post(self.START), 409)

    async def test_results_are_reported_and_never_resent(self):
        for status, state, word in ((InvocationStatus.DELIVERED, "sent", "pas encore"),
                                    (InvocationStatus.CAR_OFFLINE, "error", "hors ligne"),
                                    (InvocationStatus.UNKNOWN_CAR_ERROR, "error", "UNKNOWN_CAR_ERROR"),
                                    (TimeoutError(), "error", "inconnu"),
                                    (GRPCError(Status.PERMISSION_DENIED), "error", "PERMISSION_DENIED")):
            FakeApi.command_status, FakeApi.commands = status, []
            self.dm._last_command = float("-inf")
            self.assertEqual(await self.post(self.START), 202)
            got = await self.done()
            self.assertEqual(got["state"], state)
            self.assertIn(word, got["message"])
            self.assertEqual(len(FakeApi.commands), 1)

    async def test_one_at_a_time_with_reads(self):
        FakeApi.command_gate = asyncio.Event()
        await self.post(self.START)
        while not FakeApi.commands:
            await asyncio.sleep(0.01)
        self.dm._last_command = float("-inf")
        self.assertEqual(await self.post({"action": "stop"}), 429)
        n = len(FakeApi.calls)
        read = asyncio.create_task(self.dm.cycle(0))
        await asyncio.sleep(0.05)
        self.assertEqual(len(FakeApi.calls), n)
        FakeApi.command_gate.set()
        self.assertEqual(await read, (0, 900))

    async def test_late_or_outdated_command_is_dropped(self):
        for change in ("late", "disabled", "reconnected", "account"):
            self.conf(climate_control=True)
            self.dm.new_config = False
            await self.dm.cycle(0)
            self.dm._last_command = float("-inf")
            self.d.COMMAND_WAIT = 0.05 if change == "late" else 5
            await self.dm._session_lock.acquire()
            self.assertEqual(await self.post(self.START), 202, change)
            if change == "late":
                await asyncio.sleep(0.1)
            elif change == "disabled":
                self.conf()
            elif change == "reconnected":
                await self.dm.session.close()
            else:
                self.dm.config_changed({"username"})
            self.dm._session_lock.release()
            got = await self.done()
            if change == "account":
                self.assertIsNone(got)
            else:
                self.assertIn("Non envoyée", got["message"])
        self.assertEqual(FakeApi.commands, [])


class Lock(Climate):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.conf(lock_control=True)

    async def press(self, action):
        self.dm._last_command = float("-inf")
        return await self.post({"action": action}, "/lock")

    @staticmethod
    def car_is(status):
        FakeApi.values["get_exterior"] = ExteriorStatus(central_lock=CentralLockStatus(lock_status=status))

    async def test_lock_then_unlock(self):
        for action, status in (("lock", LockStatus.LOCKED), ("unlock", LockStatus.UNLOCKED)):
            self.car_is(status)
            self.assertEqual(await self.press(action), 202)
            self.assertEqual((await self.done())["state"], "ok")
            self.assertEqual(self.data(self.dm)["exterior"]["lock"], status.name)
        self.assertEqual(FakeApi.commands, [("lock", {}), ("unlock", {})])

    async def test_each_control_has_its_own_setting(self):
        self.assertEqual(await self.post(self.START), 403)
        self.conf(climate_control=True)
        for action in ("lock", "unlock"):
            self.assertEqual(await self.press(action), 403)
        self.assertFalse(self.data(self.d.Daemon())["lock_control"])
        self.assertEqual(FakeApi.commands, [])

    async def test_bad_lock_requests(self):
        for bad in ({}, {"action": "start", "temperature": 21}, {"action": "trunk"}, {"action": True}):
            self.assertEqual(await self.post(bad, "/lock"), 400, bad)
        self.assertEqual(FakeApi.commands, [])

    async def test_state_replaces_a_missing_confirmation(self):
        FakeApi.command_status = InvocationStatus.SENT
        await self.press("unlock")  # déjà déverrouillée : l'état ne prouve rien
        self.assertEqual((await self.done())["state"], "sent")
        await self.press("lock")    # l'état ne change pas
        self.assertEqual((await self.done())["state"], "sent")
        self.car_is(LockStatus.LOCKED)
        await self.press("lock")
        self.assertEqual((await self.done())["state"], "ok")

    async def test_refusal_and_disabled_while_waiting(self):
        FakeApi.command_status = InvocationStatus.INVOCATION_SPECIFIC_ERROR
        await self.press("lock")
        self.assertIn("coffre", (await self.done())["message"])
        FakeApi.commands = []
        await self.dm._session_lock.acquire()
        self.assertEqual(await self.press("unlock"), 202)
        self.conf()
        self.dm._session_lock.release()
        self.assertIn("Non envoyée", (await self.done())["message"])
        self.assertEqual(FakeApi.commands, [])


class Charge(Climate):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.conf(charge_control=True)
        FakeApi.command_status = ChronosStatus.SENT

    async def limit(self, level):
        self.dm._last_command = float("-inf")
        return await self.post({"action": "limit", "level": level}, "/charge")

    async def test_limit_is_sent_once_and_read_back(self):
        FakeApi.values["get_target_soc"] = NS(target_level=80)
        self.assertEqual(await self.limit(80), 202)
        got = await self.done()
        self.assertEqual((got["state"], got["value"]), ("ok", 80))
        battery = self.data(self.dm)["battery"]
        self.assertEqual((battery["charge_limit_pct"], battery["level_pct"], battery["amp_limit_a"]), (80, 80.0, 48))
        self.assertEqual(FakeApi.commands, [("limit", {"level": 80})])

    async def test_unchanged_limit_is_not_confirmed(self):
        for reading in (NS(target_level=90), NS(target_level=0), None):
            FakeApi.values["get_target_soc"] = reading
            await self.limit(70)
            self.assertEqual((await self.done())["state"], "sent")
            self.assertEqual(self.data(self.dm)["battery"]["charge_limit_pct"], 90)

    async def test_statuses(self):
        for status, state, word in ((ChronosStatus.SYNCED, "ok", "Confirmée"), (ChronosStatus.CAR_OFFLINE, "error", "hors ligne"),
                                    (ChronosStatus.REPLACED, "error", "Remplacée"), (99, "error", "UNKNOWN_ERROR")):
            FakeApi.command_status = status
            await self.limit(70)
            got = await self.done()
            self.assertEqual(got["state"], state)
            self.assertIn(word, got["message"])

    async def test_bad_limits_and_setting(self):
        for bad in (None, 0, 45, 82, 105, 80.0, "80", True):
            self.assertEqual(await self.limit(bad), 400, bad)
        self.conf(climate_control=True, lock_control=True)
        self.assertEqual(await self.limit(80), 403)
        self.assertFalse(self.data(self.d.Daemon())["charge_control"])
        self.assertEqual(FakeApi.commands, [])


for _child, _parent in ((Lock, Climate), (Charge, Climate), (Climate, Http)):
    for _name in [n for n in dir(_parent) if n.startswith("test_")]:
        if _name not in vars(_child):
            setattr(_child, _name, None)


class CarImages(unittest.TestCase):
    def test_widget_script_and_images_agree(self):
        root = Path(__file__).resolve().parent.parent
        qml = (root / "plasmoid/contents/ui/main.qml").read_text(encoding="utf-8")
        script = (root / "tools/make_car_images.py").read_text(encoding="utf-8")

        def table(text, start, end):
            return text.split(start, 1)[1].split(end, 1)[0]
        colors = dict(re.findall(r'key: "(\w+)".*?swatch: "(#\w+)"', table(qml, "var allColors: [", "\n    ]")))
        self.assertEqual(colors, dict(re.findall(r'"(\w+)":\s+"(#\w+)"', table(script, "COLORS = {", "\n}"))))
        palettes = json.loads("{" + table(qml, "var carPalettes: ({", "})") + "}")
        self.assertEqual(palettes, json.loads("{" + table(script, "PALETTES = {", "\n}").rstrip(",") + "}"))
        self.assertEqual({c for p in palettes.values() for c in p}, set(colors))
        self.assertTrue(all("magnesium" in p for p in palettes.values()))  # couleur de repli
        self.assertEqual({p.name for p in (root / "plasmoid/contents/images/cars").iterdir()},
                         {f"{m}_{c}.png" for m, p in palettes.items() for c in p})


class Run(Base):
    async def until(self, cond):
        for _ in range(200):
            if cond():
                return
            await asyncio.sleep(0.01)
        self.fail("délai dépassé")

    async def test_configure_then_change_then_stop(self):
        dm = self.d.Daemon()
        run = asyncio.create_task(dm.run())
        await self.until(lambda: self.data(dm)["status"] == "error")  # pas de config
        dm.config_changed(self.d.update_config({"username": "u1", "password": "p1"}))
        await self.until(lambda: self.data(dm)["status"] == "ok")
        dm.config_changed(self.d.update_config({"username": "u2"}))
        await self.until(lambda: len(FakeApi.made) == 2 and self.data(dm)["status"] == "ok")
        self.assertEqual(self.data(dm)["car"]["username"], "u2")
        self.assertTrue(FakeApi.made[0].closed)
        n = FakeApi.calls.count("get_battery")
        dm.request_refresh()
        await self.until(lambda: FakeApi.calls.count("get_battery") == n + 1)
        dm.stop()
        await asyncio.wait_for(run, 3)
        self.assertTrue(FakeApi.made[1].closed)


if __name__ == "__main__":
    unittest.main()
