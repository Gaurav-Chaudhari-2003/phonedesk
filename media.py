"""Moving pictures and sound for the phone, encoded by GStreamer (Linux only; optional everywhere)."""
import asyncio
import threading
import time

try:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)

    def _has(*names):
        return all(Gst.ElementFactory.find(n) for n in names)
except (ImportError, ValueError):
    def _has(*names):
        return False

HAS_VIDEO = _has("appsrc", "videoconvert", "vp8enc", "appsink")
HAS_SOUND = _has("pulsesrc", "audioconvert", "audioresample", "opusenc", "appsink")


class Video:
    """VP8: every phone browser can decode it frame by frame, without the delay of film formats."""

    def __init__(self, width, height, fmt):
        self.size, self.fmt, self.rate = (width, height), fmt, 0
        self.clock, self.last = 0.0, time.monotonic()
        self.first = True
        self.pipe = Gst.parse_launch(
            f"appsrc name=src is-live=true format=time caps=video/x-raw,format={fmt},width={width},"
            f"height={height},framerate=0/1 ! videoconvert n-threads=2 ! video/x-raw,format=I420 ! "
            "vp8enc name=enc deadline=1 cpu-used=8 threads=4 end-usage=cbr lag-in-frames=0 "
            "keyframe-max-dist=100000 static-threshold=100 min-quantizer=4 max-quantizer=48 "
            "buffer-size=300 buffer-initial-size=200 buffer-optimal-size=250 ! appsink name=sink sync=false")
        self.src, self.enc, self.sink = (self.pipe.get_by_name(n) for n in ("src", "enc", "sink"))
        self.pipe.set_state(Gst.State.PLAYING)

    def encode(self, raw, bits_per_second):
        """The encoded picture, or None when the encoder failed."""
        rate = int(min(max(bits_per_second, 400_000), 8_000_000))
        if abs(rate - self.rate) > 0.1 * self.rate:
            self.rate = rate
            self.enc.set_property("target-bitrate", rate)
        buf = Gst.Buffer.new_wrapped(raw)
        # The encoder spends its bits by this clock. Pauses must not let the next picture grow so big
        # that it causes the next pause.
        now = time.monotonic()
        self.clock += min(max(now - self.last, 0.01), 1 / 15)
        self.last = now
        buf.pts = int(self.clock * Gst.SECOND)
        self.src.emit("push-buffer", buf)
        sample = self.sink.emit("try-pull-sample", Gst.SECOND)
        if not sample:
            return None
        out = sample.get_buffer()
        return out.extract_dup(0, out.get_size())

    def close(self):
        self.pipe.set_state(Gst.State.NULL)


class Sound:
    """What the PC plays right now, as 20 ms packets: Opus, or plain samples for older browsers."""

    def __init__(self, opus):
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=25)
        self.running = True
        if opus:
            tail = ("audio/x-raw,rate=48000,channels=2 ! opusenc bitrate=96000 frame-size=20 "
                    "audio-type=restricted-lowdelay")
        else:
            tail = "audio/x-raw,rate=24000,channels=2,format=S16LE"
        self.pipe = Gst.parse_launch(
            "pulsesrc device=@DEFAULT_MONITOR@ client-name=PhoneDesk buffer-time=60000 latency-time=20000 ! "
            f"audioconvert ! audioresample ! {tail} ! appsink name=sink sync=false max-buffers=25 drop=true")
        self.sink = self.pipe.get_by_name("sink")
        self.pipe.set_state(Gst.State.PLAYING)
        threading.Thread(target=self._pull, daemon=True, name="sound").start()

    def _pull(self):
        while self.running:
            sample = self.sink.emit("try-pull-sample", Gst.SECOND // 2)
            if sample:
                buf = sample.get_buffer()
                self.loop.call_soon_threadsafe(self._put, buf.extract_dup(0, buf.get_size()))
            elif self.pipe.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS):
                self.running = False
                self.loop.call_soon_threadsafe(self._put, None)
        self.pipe.set_state(Gst.State.NULL)

    def _put(self, data):
        if self.queue.full():  # slow connection: old sound is worthless
            self.queue.get_nowait()
        self.queue.put_nowait(data)

    def close(self):
        self.running = False
