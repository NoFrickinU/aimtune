"""Optional: per-direction sensitivity through the official Raw Accel.

Raw Accel's driver multiplies left movement by "L/R ... ratio" and up movement
by "U/D ... ratio" on every mouse report. AimTune only edits those two numbers
in Raw Accel's own settings.json and applies them with Raw Accel's own
writer.exe - exactly what the Raw Accel app does when you press Apply.
Nothing is renamed, patched or hidden.
"""
import json
import os
import shutil
import subprocess

RAZER_VID = "VID_1532"


class RawAccelError(Exception):
    pass


class RawAccel:
    def __init__(self, folder):
        self.folder = folder
        self.settings = os.path.join(folder, "settings.json")
        self.writer = os.path.join(folder, "writer.exe")
        if not os.path.isfile(self.writer):
            raise RawAccelError(f"writer.exe not found in {folder}. Point AimTune at the folder you "
                                "extracted Raw Accel to.")
        if not os.path.isfile(self.settings):
            raise RawAccelError("No settings.json yet. Open Raw Accel once and press Apply, then retry.")
        backup = self.settings + ".before-aimtune"
        if not os.path.exists(backup):
            shutil.copy2(self.settings, backup)

    def _load(self):
        with open(self.settings, encoding="utf-8") as f:
            data = json.load(f)
        profiles = data.get("profiles") or []
        if not profiles:
            raise RawAccelError("settings.json has no profiles. Open Raw Accel, press Apply, retry.")
        # the profile assigned to the Razer mouse, else the default (first) profile
        name = next((d.get("profile") for d in data.get("devices", [])
                     if RAZER_VID.lower() in str(d.get("id", "")).lower()), None)
        prof = next((p for p in profiles if p.get("name") == name), profiles[0])
        keys = {}
        for k in prof:
            if k.startswith("L/R"):
                keys["lr"] = k
            elif k.startswith("U/D"):
                keys["ud"] = k
        if len(keys) < 2:
            raise RawAccelError("This Raw Accel version has no left/up multipliers. Update to the latest "
                                "release from github.com/RawAccelOfficial/rawaccel.")
        return data, prof, keys

    def get(self):
        _, prof, k = self._load()
        return float(prof[k["lr"]]), float(prof[k["ud"]])

    def set(self, left, up):
        data, prof, k = self._load()
        left, up = round(float(left), 4), round(float(up), 4)
        if (float(prof[k["lr"]]), float(prof[k["ud"]])) == (left, up):
            return
        prof[k["lr"]], prof[k["ud"]] = left, up
        tmp = self.settings + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.settings)
        r = subprocess.run([self.writer, self.settings], cwd=self.folder, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise RawAccelError("Raw Accel's writer.exe rejected the settings (see its message box).")
