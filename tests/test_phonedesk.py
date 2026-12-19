"""Tests that need no screen: python -m unittest discover tests"""
import io
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("WAYLAND_DISPLAY", None)  # the tests use a made-up picture on every system
os.environ["XDG_SESSION_TYPE"] = "x11"
for name in ("mss", "pynput", "pynput.keyboard", "pynput.mouse"):
    sys.modules[name] = mock.MagicMock()

import devices  # noqa: E402
import pc  # noqa: E402
import server  # noqa: E402
import unlock  # noqa: E402

A, B = "a" * 48, "b" * 48


class Phones(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "devices.json"
        self.d = devices.Devices(self.path)
        self.addCleanup(self.dir.cleanup)

    def test_only_the_first_phone_gets_in_by_itself(self):
        self.assertEqual(self.d.knock(A, "one", "ip")["status"], devices.ALLOWED)
        self.assertEqual(self.d.knock(B, "two", "ip")["status"], devices.PENDING)
        self.assertTrue(self.d.allowed(A))
        self.assertIsNone(self.d.allowed(B))
        self.assertIsNone(self.d.allowed(""))

    def test_removing_everyone_does_not_open_the_door_again(self):
        self.d.remove(self.d.knock(A, "one", "ip")["id"])
        self.assertEqual(self.d.knock(B, "two", "ip")["status"], devices.PENDING)

    def test_denied_phone_stays_out(self):
        self.d.knock(A, "one", "ip")
        self.d.set(self.d.knock(B, "two", "ip")["id"], devices.BLOCKED)
        self.assertIsNone(self.d.knock(B, "two", "ip"))

    def test_open_requests_are_limited(self):
        self.d.knock(A, "one", "ip")
        answers = [self.d.knock(str(n) * 48, "x", "ip") for n in range(5)]
        self.assertEqual(sum(a is not None for a in answers), devices.MAX_PENDING)

    def test_change_from_the_command_line_is_seen(self):
        self.d.knock(A, "one", "ip")
        dev = self.d.knock(B, "two", "ip")
        devices.Devices(self.path).set(dev["id"], devices.ALLOWED)
        self.assertTrue(self.d.allowed(B))

    def test_secret_is_not_stored(self):
        self.d.knock(A, "one", "ip")
        self.assertNotIn(A, self.path.read_text())


class Picture(unittest.TestCase):
    """Plays the phone: whatever the encoder sends must add up to the picture on the PC."""

    def setUp(self):
        self.screen = Image.new("RGB", (700, 400), "white")
        draw = ImageDraw.Draw(self.screen)
        for y in range(0, 400, 12):
            draw.text((5, y), "Small text has to stay readable 0123456789" * 2, fill="black")
        self.phone = None
        self.stamp = 0
        patch = mock.patch.object(server, "grab", self.grab)
        patch.start()
        self.addCleanup(patch.stop)

    def grab(self, _idx):
        self.stamp += 1
        w, h = self.screen.size
        return (w, h, w * 4, self.screen.convert("RGBA").tobytes("raw", "BGRA")), self.stamp

    def show(self, data):
        w, h, n = struct.unpack_from("<HHB", data)
        if self.phone is None:
            self.phone = Image.new("RGB", (w, h))
        at = 5 + 12 * n
        for i in range(n):
            x, y, pw, ph, size = struct.unpack_from("<HHHHI", data, 5 + 12 * i)
            part = Image.open(io.BytesIO(data[at:at + size])).convert("RGB")
            self.phone.paste(part.resize((pw, ph)), (x, y))
            at += size

    def test_still_picture_becomes_exact(self):
        enc = server.Encoder()
        self.show(enc.update(1, 1.0, 0, 85, True))
        ImageDraw.Draw(self.screen).rectangle((300, 200, 420, 260), fill="red")
        self.show(enc.update(1, 1.0, 0, 85, False))
        self.assertIsNone(enc.update(1, 1.0, 0, 85, False))  # nothing changed
        self.assertIsNone(enc.sharpen(85, 1e6))  # not settled yet
        time.sleep(server.SETTLE + 0.05)
        while data := enc.sharpen(85, 1000):
            self.show(data)
        self.assertEqual(self.phone.tobytes(), self.screen.tobytes())


class Files(unittest.TestCase):
    def test_only_visible_files_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "home"
            (root / "docs").mkdir(parents=True)
            (root / ".ssh").mkdir()
            (root / ".ssh" / "key").write_text("secret")
            (root / "docs" / "a.txt").write_text("hello")
            (Path(tmp) / "outside.txt").write_text("no")
            with mock.patch.dict(server.CONFIG, files_dir=root):
                self.assertEqual([i["n"] for i in server.list_folder("")["items"]], ["docs"])
                self.assertEqual(server.make_ticket("docs/a.txt")["t"], "ticket")
                self.assertEqual(server.make_ticket("docs")["name"], "docs.zip")  # a folder comes as a zip
                for bad in (".ssh/key", "../outside.txt", "docs/../.ssh/key", ".ssh", "..", "missing"):
                    self.assertEqual(server.make_ticket(bad)["t"], "error", bad)
                self.assertIn("error", server.list_folder(".."))


class FolderDownload(unittest.IsolatedAsyncioTestCase):
    async def test_zip_has_the_visible_files_only(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "home"
            (root / "pics" / "2024").mkdir(parents=True)
            (root / "pics" / ".cache").mkdir()
            (root / "pics" / ".cache" / "x").write_text("hidden")
            (root / "pics" / ".hidden.txt").write_text("hidden")
            (root / "pics" / "a.txt").write_text("A")
            big = os.urandom(3 << 20)  # bigger than one piece of the stream
            (root / "pics" / "2024" / "b.bin").write_bytes(big)
            (Path(tmp) / "secret.txt").write_text("outside")
            try:
                (root / "pics" / "link.txt").symlink_to(Path(tmp) / "secret.txt")
            except OSError:
                pass  # Windows without the right to make links
            with mock.patch.dict(server.CONFIG, files_dir=root):
                ticket = server.make_ticket("pics")
                app = web.Application()
                app.router.add_get("/download/{ticket}", server.download_handler)
                async with TestClient(TestServer(app)) as client:
                    res = await client.get("/download/" + ticket["id"])
                    self.assertEqual(res.status, 200)
                    data = await res.read()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertEqual(sorted(zf.namelist()), ["2024/b.bin", "a.txt"])
            self.assertEqual(zf.read("2024/b.bin"), big)


class Upload(unittest.TestCase):
    def test_folders_are_kept_and_nothing_leaves_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "Photos").mkdir()  # already there: the new one gets its own name
            tops = {}
            a = server.upload_target(dest, "Photos/2024/a.jpg", tops)
            b = server.upload_target(dest, "Photos/b.jpg", tops)
            c = server.upload_target(dest, "../../etc/passwd", tops)
            d = server.upload_target(dest, "/", tops)
            self.assertEqual(a, dest / "Photos (1)" / "2024" / "a.jpg")
            self.assertEqual(b, dest / "Photos (1)" / "b.jpg")
            self.assertEqual(c, dest / "etc" / "passwd")
            self.assertEqual(d, dest / "file")


class Settings(unittest.TestCase):
    def test_saving_keeps_the_other_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# my notes\nPHONEDESK_KEY=abcdefghijkl\nPHONEDESK_TERMINAL=true\n")
            with mock.patch.object(server, "ENV_FILE", env):
                server.save_env({"PHONEDESK_TERMINAL": "false", "PHONEDESK_IDLE_MINUTES": "15"})
            self.assertEqual(env.read_text(), "# my notes\nPHONEDESK_KEY=abcdefghijkl\nPHONEDESK_TERMINAL=false\n"
                                              "PHONEDESK_IDLE_MINUTES=15\n")


class PcState(unittest.TestCase):
    def test_speeds_from_the_second_look(self):
        pc._last.clear()
        server._own.clear()
        self.assertNotIn("netDown", pc.status())
        server.own_usage()
        time.sleep(0.6)
        server.SENT[0] += 3000
        state = {**pc.status(), **server.own_usage()}
        for key in ("netDown", "netUp", "pktIn", "pktOut", "diskRead", "diskWrite", "pdCpu", "pdMem"):
            self.assertIn(key, state)
            self.assertGreaterEqual(state[key], 0)
        self.assertGreater(state["pdSent"], 0)


@unittest.skipUnless(sys.platform.startswith("linux"), "PAM is a Linux thing")
class Password(unittest.TestCase):
    def test_pam_gets_the_password_and_its_answer_counts(self):
        with tempfile.TemporaryDirectory() as d:
            check = Path(d) / "check.sh"
            check.write_text('#!/bin/sh\n[ "$(tr -d "\\0")" = "r1ght pass" ]\n')
            check.chmod(0o755)
            (Path(d) / "phonedesk-test").write_text(
                f"auth required pam_exec.so quiet expose_authtok {check}\n")
            self.assertTrue(unlock.right_password("r1ght pass", "phonedesk-test", d))
            self.assertFalse(unlock.right_password("wrong", "phonedesk-test", d))
            self.assertFalse(unlock.right_password("", "phonedesk-test", d))


class Unlock(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        known = devices.Devices(Path(self.tmp.name) / "devices.json")
        known.knock(A, "one", "ip")
        self.opened, self.tried = [], []

        def right(password):
            self.tried.append(password)
            return password == "good"

        for target, name, value in (
                (server, "WAYLAND", True), (server, "known", known), (server, "guesses", server.Guesses()),
                (unlock, "right_password", right), (unlock, "unlock", lambda: self.opened.append(1))):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(server.CONFIG, {"token": "t" * 20, "view_only": False})
        p.start()
        self.addCleanup(p.stop)

    async def post(self, password, token="t" * 20, device=A, remote="127.0.0.1"):
        async def body():
            return {"password": password}
        request = mock.Mock(headers={"X-Token": token, "X-Device": device}, remote=remote, json=body)
        return (await server.unlock_handler(request)).status

    async def test_only_an_allowed_phone_with_the_right_password(self):
        self.assertEqual(await self.post("good", token="x"), 403)
        self.assertEqual(await self.post("good", device=B), 403)
        self.assertEqual(await self.post("good", remote="192.168.0.7"), 403)  # not encrypted
        with mock.patch.dict(server.CONFIG, {"view_only": True}):
            self.assertEqual(await self.post("good"), 403)
        self.assertEqual(self.tried, [])
        self.assertEqual(await self.post("bad"), 401)
        self.assertEqual(self.opened, [])
        self.assertEqual(await self.post("good"), 200)
        self.assertEqual(self.opened, [1])

    async def test_guessing_is_stopped(self):
        for _ in range(server.Guesses.MOST):
            self.assertEqual(await self.post("bad"), 401)
        self.assertEqual(await self.post("good"), 429)
        self.assertEqual(self.opened, [])


class FastRoute(unittest.TestCase):
    def setUp(self):
        self.t = t = object.__new__(server.Tunnel)  # without starting real tunnels
        t.checking, t.checked, t.fast_url = threading.Lock(), -1000.0, "https://a-b.trycloudflare.com"
        t.procs = {"cloudflared": mock.Mock()}
        self.asked = 0
        p = mock.patch.object(server.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def answer(self, good):
        def look(_url):
            self.asked += 1
            return good
        self.t._answers = look

    def test_a_working_route_is_kept_and_not_asked_all_the_time(self):
        self.answer(True)
        self.assertEqual([self.t.check(), self.t.check()], [self.t.fast_url] * 2)
        self.assertEqual(self.asked, 1)

    def test_a_dead_route_is_replaced(self):
        self.answer(False)
        self.assertIsNone(self.t.check())
        self.t.procs["cloudflared"].terminate.assert_called_once()

    def test_no_internet_proves_nothing(self):
        self.answer(None)
        self.assertEqual(self.t.check(), "https://a-b.trycloudflare.com")
        self.t.procs["cloudflared"].terminate.assert_not_called()


class Buttons(unittest.TestCase):
    def test_add_replace_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = pc.Buttons(Path(tmp) / "buttons.json")
            b.add("x", "echo 1")
            b.add("x", "echo 2")
            b.add("", "echo 3")
            self.assertEqual(b.load(), [{"name": "x", "cmd": "echo 2"}])
            b.remove("x")
            self.assertEqual(b.load(), [])


if __name__ == "__main__":
    unittest.main()
