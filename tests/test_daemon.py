"""Tests hors ligne du daemon, avec un faux PolestarApi.

~/.local/share/polestar-plasmoid/venv/bin/python3 -m unittest discover tests
"""
import asyncio
import http.client
import importlib
import json
import logging
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import httpx
from pypolestar.exceptions import PolestarAuthException, PolestarAuthFailedException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))
VIN, VIN2 = "YSMTEST0000000001", "YSMTEST0000000002"
H = {"X-Polestar-Plasmoid": "1"}


class FakeApi:
    made = []
    fail = None        # exception levée par update_latest_data
    init_fail = None   # exception levée par async_init
    vins = [VIN]
    grpc_ok = True

    def __init__(self, username, password, client_session=None, **kw):
        self.username, self.password, self.client = username, password, client_session
        self.closed, self.updates, self.avail = [], 0, []
        self.data_by_vin = {v: {} for v in self.vins}
        self.grpc_client = NS(c3_channel=object())
        self.gql_client_private = NS(close_async=self._closer("private"))
        self.gql_client_public = NS(close_async=self._closer("public"))
        FakeApi.made.append(self)

    def _closer(self, name):
        async def close():
            self.closed.append(name)
        return close

    async def async_init(self):
        if self.init_fail:
            raise self.init_fail
        self.avail = list(self.vins)

    async def async_logout(self):
        self.closed.append("logout")

    def get_available_vins(self):
        return self.avail

    async def update_latest_data(self, vin, **kw):
        self.updates += 1
        if self.fail:
            raise self.fail
        if self.grpc_ok:
            self.data_by_vin[vin]["grpc_battery"] = NS(
                battery_charge_level_percentage=80.0, estimated_distance_to_empty_km=320,
                charging_status="Idle", charger_connection_status="Disconnected",
                charging_power_watts=0, charging_current_amps=0, charging_type="None",
                estimated_charging_time_to_full_minutes=0,
                average_energy_consumption_kwh_per_100km=20.1, timestamp=None)

    def get_car_information(self, vin):
        return NS(vin=vin, model_name="Polestar 2", model_year="2024")

    def get_car_telematics(self, vin):
        return NS(battery=None, odometer=None, health=None)

    def get_grpc_battery(self, vin):
        return self.data_by_vin[vin].get("grpc_battery")

    def get_grpc_target_soc(self, vin):
        return None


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
        for k, v in dict(made=[], fail=None, init_fail=None, vins=[VIN], grpc_ok=True).items():
            setattr(FakeApi, k, v)
        p = mock.patch("pypolestar.PolestarApi", FakeApi)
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
            self.assertEqual(await dm.cycle(0), (0, 300))
        self.assertEqual((len(FakeApi.made), FakeApi.made[0].updates), (1, 5))
        self.assertEqual(self.data(dm)["battery"]["level_pct"], 80.0)
        api = FakeApi.made[0]
        await dm.session.close()
        self.assertEqual(api.closed, ["private", "public", "logout"])
        self.assertTrue(api.client.is_closed)

    async def test_network_error_keeps_data_and_session(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        before = self.data(dm)["last_update"]
        FakeApi.fail = httpx.ConnectTimeout("")
        self.assertEqual(await dm.cycle(0), (1, 60))
        self.assertEqual(await dm.cycle(1), (2, 120))
        got = self.data(dm)
        self.assertEqual((got["status"], got["battery"]["level_pct"], got["last_update"]), ("error", 80.0, before))
        self.assertTrue(got["error"])
        FakeApi.fail = None
        await dm.cycle(2)
        got = self.data(dm)
        self.assertEqual((got["status"], len(FakeApi.made)), ("ok", 1))
        self.assertNotIn("error", got)

    async def test_wrapped_network_error(self):
        e = PolestarAuthException("Unable to acquire initial token")
        e.__cause__ = httpx.ConnectError("x")
        self.assertEqual(self.d.classify(e)[0], "network")

    async def test_bad_password_backs_off(self):
        self.conf()
        FakeApi.init_fail = PolestarAuthFailedException("bad")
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
        FakeApi.fail = RuntimeError("x")
        await dm.cycle(0)
        FakeApi.fail = None
        await dm.cycle(1)
        self.assertEqual(len(FakeApi.made), 2)

    async def test_stale_grpc_is_not_reused(self):
        self.conf()
        dm = self.d.Daemon()
        await dm.cycle(0)
        FakeApi.grpc_ok = False
        await dm.cycle(0)
        self.assertIsNone(self.data(dm)["battery"]["level_pct"])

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
        self.srv = self.d.start_http_server(self.dm.state, self.dm.request_refresh, self.dm.config_changed)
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
        for bad in ("[]", "{", json.dumps({"username": 5}), "x" * 9000):
            self.assertEqual((await self.req("POST", "/config", bad, H))[0], 400)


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
        self.d.update_config({"username": "u1", "password": "p1"})
        dm.config_changed()
        await self.until(lambda: self.data(dm)["status"] == "ok")
        self.d.update_config({"username": "u2"})
        dm.config_changed()
        await self.until(lambda: len(FakeApi.made) == 2 and self.data(dm)["status"] == "ok")
        self.assertEqual(self.data(dm)["car"]["username"], "u2")
        self.assertIn("logout", FakeApi.made[0].closed)
        dm.request_refresh()
        await self.until(lambda: FakeApi.made[1].updates == 2)
        dm.stop()
        await asyncio.wait_for(run, 3)
        self.assertIn("logout", FakeApi.made[1].closed)


if __name__ == "__main__":
    unittest.main()
