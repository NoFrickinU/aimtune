# AimTune

PureVector-style sensitivity calibration for Razer Basilisk mice (original, Essential, X HyperSpeed, V2, Ultimate, and the V3 family).

You calibrate once, about 4 minutes: 80 flicks, then 30 seconds of tracking a moving target. AimTune works out where you overshoot or undershoot and fixes it. The result is saved on the mouse, so it applies in every game and nothing has to keep running.

## Setup (Windows)
1. Open PowerShell in this folder (the one with aimtune.py).
2. `python -m pip install -r requirements.txt` (this installs pygame-ce, which runs the test window).
3. `python aimtune.py detect` to check that AimTune can see your mouse.

Synapse can stay open. Use the USB dongle or a cable, not Bluetooth.

## Use
Double-click **run.bat** for a menu that has everything below.

| Command | What it does |
|---|---|
| `python aimtune.py speed 1.1` / `speed 90` / `speed +5` | Scales your calibrated DPI by a multiplier or percent, keeping your X:Y ratio |
| `python aimtune.py pad` | Measures your mousepad: trace its edges, and it tells you which turns fit |
| `python aimtune.py buttons` | DPI-button watcher, only for mice that can't store DPI stages |
| `python aimtune.py selftest` | Feeds the analysis aim data with known mistakes to prove it finds and corrects them |
| `python aimtune.py calibrate` or double-click `calibrate.bat` | Runs the test, shows the report, applies the result if you say yes |
| `python aimtune.py history` | Past calibrations |
| `python aimtune.py restore` | Back to your settings from before AimTune |
| `python aimtune.py detect` | Mouse, DPI, polling rate, Synapse and Raw Accel status |
| `python aimtune.py setup` | Re-answer the questions: hand, mousepad, cm/360 |
| `python aimtune.py polling 1000` / `set 800 760` | Set polling rate or DPI by hand |

**DPI buttons:** after a calibration or a `speed` change, AimTune writes your DPI stages as percentage steps around your calibrated DPI, 5% by default (`speed 1.0 --step 10` for 10%). Your mouse's DPI up/down buttons then make you faster or slower by that percentage, keeping your X:Y ratio. This happens inside the mouse, with no program running. If your model can't store stages, run the button watcher (`buttons`) while you play instead.

Recalibrate every few days. Each round applies only half of the correction, so it settles in gradually.

If Synapse is open, also enter the new DPI in Synapse (Performance > Enable X-Y Sensitivity). Otherwise Synapse may put its old value back on restart.

## What it measures
- **Landed:** where your first flick stopped, as a percentage of the distance to the target. 100% is perfect and over 100% is an overshoot. The goal is about 95%, because a slight undershoot followed by one small correction is the fastest way to aim.
- It breaks this down by direction, by body movement (away, toward, across) and by flick distance.
- **Tracking:** how fast you follow the target compared to its real speed, your lag, and how far you swing past it when it changes direction.
- Also reaction time, settle time, corrections per target, path drift and consistency.
- Each change is limited to ±20–25%. An axis whose error is within noise is left alone, and a 180° turn always still fits on your mousepad.

## Anti-cheat
In normal (DPI-only) mode, AimTune only sends your mouse the standard Razer DPI command, the same thing that happens when you press the DPI button. It never touches games, reads memory, changes input or installs a driver. The test is its own window.

## Optional: per-direction mode (Raw Accel)
The mouse only has one X DPI and one Y DPI, so on its own it can't treat left differently from right or up differently from down. The official **Raw Accel** driver can: it multiplies every left movement and every up movement by their own values. With this mode on, AimTune sets the mouse's DPI for right and down movements, and Raw Accel's left and up multipliers to fix the difference.

1. Get Raw Accel **only** from github.com/RawAccelOfficial/rawaccel and install it. Open it once and press Apply.
2. `python aimtune.py rawaccel setup "C:\path\to\RawAccel"`. This links AimTune and backs up your settings as `settings.json.before-aimtune`.
3. `python aimtune.py calibrate`. `rawaccel off` turns the mode off again.

AimTune only edits those two numbers in Raw Accel's own settings.json and applies them with Raw Accel's own writer.exe, the same as pressing Apply.

**Risk:** Raw Accel is a driver that changes mouse input, and it applies in every game. Riot (Vanguard) and FACEIT allow it. Easy Anti-Cheat (Fortnite, Apex, Rust, Halo, War Thunder), Ricochet (CoD) and VAC (Deadlock) haven't publicly confirmed it, and EAC bans can carry over to other EAC games. To keep the risk as low as possible, use only the official, unmodified, up-to-date Raw Accel. Never use a renamed, patched or "undetected" version: anti-cheat treats a tampered driver as a cheat.
