"""A shell for the phone: one pseudo-terminal that keeps running while phones come and go.

Run as a script this file is the tiny launcher that makes the pseudo-terminal the shell's
controlling terminal (needed for Ctrl+C and job control) and then becomes the shell.
"""
import asyncio
import os
import signal
import struct
import subprocess
import sys

try:
    import fcntl
    import pty
    import termios
    AVAILABLE = True
except ImportError:  # Windows has no pseudo-terminals in the standard library
    AVAILABLE = False

HISTORY = 200_000  # bytes of output shown again when a phone reconnects
MAX_UNSEEN = 100_000  # bytes a phone may lag behind before the program has to wait
LIVE, REPLAY = b"\0", b"\1"  # first byte of every output message


class Terminal:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.clients = {}  # websocket -> bytes sent but not shown by the phone yet
        self.history = bytearray()
        self.trimmed = False
        self.pending = bytearray()  # input the shell has not accepted yet
        self.lock = asyncio.Lock()  # keeps replay and live output in order
        self.progress = asyncio.Event()  # a phone caught up or left
        self.alive = True
        self.master, slave = pty.openpty()
        os.set_blocking(self.master, False)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PHONEDESK_")}
        env.update(TERM="xterm-256color", COLORTERM="truecolor")
        shell = env.get("SHELL") or "/bin/sh"
        self.proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), shell], stdin=slave, stdout=slave,
            stderr=slave, cwd=os.path.expanduser("~"), env=env, start_new_session=True)
        os.close(slave)
        self.task = asyncio.create_task(self._pump())

    async def _read(self):
        """Next output, or b"" once the shell is gone."""
        while True:
            try:
                return os.read(self.master, 16384)
            except BlockingIOError:
                if self.proc.poll() is not None:  # a background job may keep the terminal open
                    return b""
            except OSError:
                return b""
            ready = self.loop.create_future()
            self.loop.add_reader(self.master, lambda: ready.done() or ready.set_result(None))
            try:
                await asyncio.wait_for(ready, 1)
            except asyncio.TimeoutError:
                pass
            finally:
                self.loop.remove_reader(self.master)

    async def _pump(self):
        while data := await self._read():
            async with self.lock:
                self.history += data
                if len(self.history) > HISTORY * 1.5:
                    cut = self.history.find(b"\n", len(self.history) - HISTORY) + 1
                    del self.history[:cut or len(self.history) - HISTORY]
                    self.trimmed = True
                for ws in list(self.clients):
                    await self._send(ws, LIVE, data)
            while any(n > MAX_UNSEEN for n in self.clients.values()):
                self.progress.clear()
                await self.progress.wait()
        self.alive = False
        for ws in list(self.clients):
            try:
                await ws.send_json({"t": "exit"})
            except (ConnectionError, RuntimeError):
                pass
        self.loop.remove_writer(self.master)
        os.close(self.master)
        await self.loop.run_in_executor(None, self.proc.wait)

    async def _send(self, ws, kind, data):
        self.clients[ws] = self.clients.get(ws, 0) + len(data)
        try:
            await ws.send_bytes(kind + data)
        except (ConnectionError, RuntimeError):
            self.detach(ws)

    async def attach(self, ws):
        async with self.lock:
            await self._send(ws, REPLAY, bytes(self.history))

    def detach(self, ws):
        self.clients.pop(ws, None)
        self.progress.set()

    def shown(self, ws, count):
        if ws in self.clients:
            self.clients[ws] = max(0, self.clients[ws] - count)
            self.progress.set()

    def write(self, text):
        if self.alive:
            self.pending += text.encode("utf-8", "replace")
            self._flush()

    def _flush(self):
        try:
            while self.pending:
                del self.pending[:os.write(self.master, self.pending[:4096])]
        except BlockingIOError:
            self.loop.add_writer(self.master, self._flush)
            return
        except OSError:
            self.pending.clear()
        self.loop.remove_writer(self.master)

    def resize(self, cols, rows, redraw=False):
        if not self.alive:
            return
        cols, rows = min(max(int(cols), 2), 500), min(max(int(rows), 2), 300)
        if redraw and self.trimmed:  # full-screen programs repaint when the size changes
            fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows - 1, cols, 0, 0))
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def close(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass


if __name__ == "__main__":
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    program = sys.argv[1]
    os.execvp(program, [program] + (["-l"] if sys.platform == "darwin" else []))
