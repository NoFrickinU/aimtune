"""Read/write DPI on Razer Basilisk mice over USB HID (no Synapse needed).

Protocol: 90-byte HID feature reports, reverse-engineered by the OpenRazer
project. Command class 0x04: 0x05 = set DPI X/Y, 0x85 = get DPI X/Y.
"""
import sys
import time

try:
    if sys.platform == "win32":
        import winhid as hid  # Windows' built-in HID functions, nothing to install
    else:
        import hid  # pip install hidapi
except (ImportError, OSError):
    hid = None

RAZER_VID = 0x1532

# PID: (name, transaction id, max DPI)  -- transaction ids from OpenRazer
MODELS = {
    0x0064: ("Basilisk", 0x3F, 16000),
    0x0065: ("Basilisk Essential", 0x3F, 6400),
    0x0083: ("Basilisk X HyperSpeed", 0xFF, 16000),
    0x0085: ("Basilisk V2", 0x1F, 20000),
    0x0086: ("Basilisk Ultimate (wired)", 0x1F, 20000),
    0x0088: ("Basilisk Ultimate (receiver)", 0x1F, 20000),
    0x0099: ("Basilisk V3", 0x1F, 26000),
    0x00AA: ("Basilisk V3 Pro (wired)", 0x1F, 30000),
    0x00AB: ("Basilisk V3 Pro (wireless)", 0x1F, 30000),
    0x00B9: ("Basilisk V3 X HyperSpeed", 0x1F, 18000),
    0x00CB: ("Basilisk V3 35K", 0x1F, 35000),
    0x00CC: ("Basilisk V3 Pro 35K (wired)", 0x1F, 35000),
    0x00CD: ("Basilisk V3 Pro 35K (wireless)", 0x1F, 35000),
}

STATUS = {0x01: "busy", 0x02: "ok", 0x03: "failure", 0x04: "timeout", 0x05: "not supported"}


class RazerError(Exception):
    pass


def _build(tid, cls, cmd, size, args=b""):
    r = bytearray(90)
    r[1] = tid
    r[5] = size
    r[6] = cls
    r[7] = cmd
    r[8:8 + len(args)] = args
    crc = 0
    for b in r[2:88]:
        crc ^= b
    r[88] = crc
    return r


class Basilisk:
    def __init__(self, dev, pid, tid):
        self.dev = dev
        self.pid = pid
        self.tid = tid
        self.name, _, self.max_dpi = MODELS[pid]

    # -- low level ---------------------------------------------------------
    def _xfer(self, cls, cmd, size, args=b"", tid=None):
        req = bytes([0]) + bytes(_build(self.tid if tid is None else tid, cls, cmd, size, args))
        seen = []
        for attempt in range(4):
            self.dev.send_feature_report(req)
            for wait in (0.02, 0.04, 0.06, 0.1, 0.15, 0.25):  # wireless mice can be slow to answer
                time.sleep(wait)
                resp = bytes(self.dev.get_feature_report(0, 91))
                if len(resp) == 91:  # strip report id
                    resp = resp[1:]
                if len(resp) < 90:
                    raise RazerError("short response")
                st = resp[0]
                seen.append(f"{STATUS.get(st, hex(st))}" + (f" for {resp[6]:02x}:{resp[7]:02x}" if st == 0x02 else ""))
                if st in (0x03, 0x05):
                    raise RazerError(f"device replied {STATUS[st]}")
                if st == 0x02 and resp[6] == cls and resp[7] == cmd:
                    return resp
                if st in (0x02, 0x04):  # another app's reply, or timeout: send again
                    break
                # 0x00 (not done yet) / 0x01 (busy): keep waiting for our reply
            time.sleep(0.1 * (attempt + 1))
        common = max(set(seen), key=seen.count) if seen else "nothing"
        raise RazerError(f"no reply (mostly '{common}', {len(seen)} reads)")

    # -- public ------------------------------------------------------------
    def get_dpi(self):
        r = self._xfer(0x04, 0x85, 0x07, bytes([0x00]))
        return (r[9] << 8) | r[10], (r[11] << 8) | r[12]

    def set_dpi(self, x, y=None, store=False):
        """store=False: live change only (doesn't touch your saved Synapse/onboard
        profile, resets on replug). store=True: written to the mouse's memory."""
        y = x if y is None else y
        x = int(max(100, min(self.max_dpi, x)))
        y = int(max(100, min(self.max_dpi, y)))
        for flag in ((0x01,) if store else (0x00, 0x01)):
            try:
                self._xfer(0x04, 0x05, 0x07, bytes([flag, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0]))
                return x, y
            except RazerError:
                if flag == 0x01:
                    raise
        return x, y

    def get_stages(self):
        """[(x, y), ...] and active stage (1-based), or None if this model doesn't do stages."""
        try:
            r = self._xfer(0x04, 0x86, 0x26, bytes([0x01]))
        except RazerError:
            return None
        a = r[8:]
        count, active = a[2], a[1]
        if not 1 <= count <= 5:
            return None
        st = [((a[4 + i * 7] << 8) | a[5 + i * 7], (a[6 + i * 7] << 8) | a[7 + i * 7]) for i in range(count)]
        return st, active

    def set_stages(self, stages, active):
        """Write up to 5 (x, y) DPI stages; the mouse's DPI buttons then step through them."""
        args = bytearray([0x01, active, len(stages)])
        for i, (x, y) in enumerate(stages):
            x = int(max(100, min(self.max_dpi, x)))
            y = int(max(100, min(self.max_dpi, y)))
            args += bytes([i, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0])
        self._xfer(0x04, 0x06, 0x26, bytes(args))

    POLL = {0x01: 1000, 0x02: 500, 0x08: 125}

    def get_polling(self):
        """Polling rate in Hz, or None if this model doesn't report it."""
        try:
            return self.POLL.get(self._xfer(0x00, 0x85, 0x01)[8])
        except RazerError:
            return None

    def set_polling(self, hz):
        code = {v: k for k, v in self.POLL.items()}[hz]
        self._xfer(0x00, 0x05, 0x01, bytes([code]))

    def close(self):
        self.dev.close()


def find_basilisk():
    """Return a connected Basilisk, probing each HID interface until one answers."""
    if hid is None:
        raise RazerError("no HID access (on Linux/macOS: pip install hidapi)")
    cands = [d for d in hid.enumerate(RAZER_VID) if d["product_id"] in MODELS
             and d.get("feature_len", 91) >= 90]  # only interfaces that take Razer's 90-byte reports
    if not cands:
        if any(d["product_id"] in MODELS for d in hid.enumerate(RAZER_VID)):
            raise RazerError("Found the mouse, but none of its interfaces accept Razer commands. "
                             "Run 'python aimtune.py hidinfo' and send the output.")
        raise RazerError("No supported Razer Basilisk found. Plug it in (use the USB "
                         "dongle, not Bluetooth).")
    # the control interface is the one with 91-byte feature reports
    cands.sort(key=lambda d: (d.get("feature_len", 91) != 91, d.get("interface_number", 0) != 0,
                              d.get("usage_page") != 1))
    errors = []
    for d in cands:
        pid = d["product_id"]
        default_tid = MODELS[pid][1]
        try:
            dev = hid.device()
            dev.open_path(d["path"])
        except OSError as e:
            errors.append(f"if{d.get('interface_number')}: {e}")
            continue
        for tid in [default_tid] + [t for t in (0x1F, 0x3F, 0xFF) if t != default_tid]:
            m = Basilisk(dev, pid, tid)
            try:
                m.get_dpi()
                return m
            except (RazerError, OSError) as e:
                errors.append(f"if{d.get('interface_number')}/tid {tid:#x}: {e}")
        dev.close()
    raise RazerError("Found the mouse but it didn't answer DPI commands. Move the mouse (it may be "
                     "asleep) and retry; if it keeps failing, quit Synapse from the tray once to test. ("
                     + "; ".join(errors[-4:]) + ")")
