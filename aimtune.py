"""AimTune - PureVector-style sensitivity calibration for Razer Basilisk.

One calibration for all games, saved to the mouse (and optionally to Raw Accel).
Nothing needs to keep running afterwards.

  python aimtune.py calibrate              run the test and apply the result
  python aimtune.py detect                 mouse, DPI, polling rate, Synapse, Raw Accel
  python aimtune.py history                past calibrations
  python aimtune.py restore                back to your settings from before AimTune
  python aimtune.py rawaccel setup DIR     optional per-direction mode (see README)
  python aimtune.py rawaccel on | off | status
  python aimtune.py speed 1.1 | 90% | +5%    scale your calibrated DPI, same X:Y ratio
  python aimtune.py pad                    measure your mousepad by tracing it
  python aimtune.py buttons                DPI button watcher (only for mice without DPI stages)
  python aimtune.py selftest               prove results drive the changes
  python aimtune.py set X [Y] | polling 1000 | setup
"""
import argparse
import json
import os
import sys
import time

from analysis import analyze, report
from gamewatch import synapse_running
from rawaccel_link import RawAccel, RawAccelError
from razer_dpi import RazerError, find_basilisk

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "aimtune.json")
SESSIONS = os.path.join(HERE, "sessions")


def load():
    try:
        with open(STATE) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("settings", {"hand": None, "pad_cm": None, "cm360": None, "base_dpi": None})
    s["settings"].setdefault("keep_ratio", True)
    s["settings"].setdefault("pad_h_cm", None)
    s.setdefault("base", None)    # calibrated DPI [x, y] = speed x1.0
    s.setdefault("speed", 1.0)    # your multiplier on top of the calibrated DPI
    s.setdefault("step", 0.05)    # how much each DPI button press changes speed
    s.setdefault("rawaccel", {"dir": None, "enabled": False})
    s.setdefault("original", None)   # {"dpi": [x, y], "ra": [left, up] or None}
    s.setdefault("sessions", [])
    return s


def save(s):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, STATE)


def ask(prompt, cast=str, default=None):
    v = input(prompt).strip()
    if not v:
        return default
    try:
        return cast(v)
    except ValueError:
        return default


def rawaccel(s):
    r = s["rawaccel"]
    return RawAccel(r["dir"]) if r["dir"] and r["enabled"] else None


def remember_original(s, mouse, ra):
    if s["original"] is None:
        st = mouse.get_stages()
        s["original"] = {"dpi": list(mouse.get_dpi()), "ra": list(ra.get()) if ra else None,
                         "stages": [list(st[0]), st[1]] if st else None}
        save(s)


def effective(s, m=None):
    m = s["speed"] if m is None else m
    return tuple(int(round(b * m / 10) * 10) for b in s["base"])


def apply_speed(s, mouse):
    """Set the mouse to calibrated DPI x speed, and program the DPI buttons as % steps around it."""
    remember_original(s, mouse, rawaccel(s))
    eff = effective(s)
    mouse.set_dpi(*eff, store=True)
    stages = [effective(s, s["speed"] * (1 + s["step"] * k)) for k in (-2, -1, 0, 1, 2)]
    buttons = False
    if mouse.get_stages() is not None:
        try:
            mouse.set_stages(stages, active=3)
            got = mouse.get_stages()
            buttons = bool(got) and tuple(got[0][2]) == eff
        except RazerError:
            buttons = False
    save(s)
    got = mouse.get_dpi()
    print(f"DPI {got[0]} x {got[1]}  (calibrated {s['base'][0]:.0f} x {s['base'][1]:.0f} x speed {s['speed']:.3f})")
    if buttons:
        print(f"DPI buttons: each press = {s['step']:.0%} faster/slower, same X:Y ratio: "
              + "  ".join(f"{x}x{y}" for x, y in stages))
    else:
        print("Your mouse doesn't accept DPI stages, so to use the DPI buttons for % steps, run "
              "'python aimtune.py buttons' (run.bat option 8) while you play.")
    if synapse_running():
        print("Synapse is running: it may put its own DPI stages back on restart. If that happens, "
              "re-run 'python aimtune.py speed' or set the same values in Synapse.")
    return got


# ---- commands ------------------------------------------------------------------
def cmd_setup(_, s=None, mouse=None):
    mouse_given = mouse
    s = s or load()
    mouse = mouse or find_basilisk()
    cur = mouse.get_dpi()
    print(f"Found {mouse.name} at {cur[0]} x {cur[1]} DPI.\n")
    st = s["settings"]
    st["hand"] = "left" if (ask("Which hand do you aim with? [R/l] ") or "r").lower().startswith("l") else "right"
    st["pad_cm"] = ask("Mousepad width in cm (e.g. 45, Enter to skip): ", float)
    print(f"\nThe test needs to feel like your games. Measure your cm/360 in your main game at {cur[0]} x {cur[1]} DPI:\n"
          "  put the crosshair on something, set the mouse against a ruler, and slowly turn one full circle\n"
          "  until you're back on it. The distance the mouse moved is your cm/360.")
    st["cm360"] = ask("cm per 360° (strongly recommended; Enter to skip): ", float)
    st["base_dpi"] = cur[0]
    st["keep_ratio"] = not (ask(f"Keep your X:Y DPI ratio ({cur[0]}:{cur[1]}) fixed and only tune overall speed? "
                                "[Y/n] ") or "y").lower().startswith("n")
    save(s)
    if mouse_given is None:
        print("\nSaved. Next: python aimtune.py calibrate")
    return s


def cmd_calibrate(a):
    from trainer import run_trainer
    s = load()
    mouse = find_basilisk()
    if not s["settings"]["hand"]:
        s = cmd_setup(a, s, mouse)
    st = s["settings"]
    cur = mouse.get_dpi()
    ra = rawaccel(s)
    cur_ra = list(ra.get()) if ra else None
    print(f"{mouse.name} at {cur[0]} x {cur[1]} DPI" +
          (f", Raw Accel left x{cur_ra[0]:.3f} up x{cur_ra[1]:.3f}" if ra else ""))
    cm360_now = st["cm360"] * st["base_dpi"] / cur[0] if st["cm360"] else None
    print("Starting the test...")
    if not st["cm360"]:
        print("No cm/360 set, so the test uses a default speed that may not feel like your games. "
              "'python aimtune.py setup' fixes that.")
    flicks, tracking, screen = run_trainer(cm360=st["cm360"], base_dpi=st["base_dpi"] if st["cm360"] else cur[0],
                                           trials=a.trials, track_seconds=a.track)
    if len(flicks) < 16:
        print("Too few targets completed to analyze.")
        return
    res = analyze(flicks, tracking, cur, screen, hand=st["hand"], cm360_now=cm360_now,
                  pad_cm=st["pad_cm"], ra_ratios=cur_ra, keep_ratio=st.get("keep_ratio", True))
    print(report(res, cur))
    os.makedirs(SESSIONS, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with open(os.path.join(SESSIONS, f"{stamp}.json"), "w") as f:
        json.dump({"dpi": cur, "ra": cur_ra, "screen": screen, "result": res,
                   "flicks": flicks, "tracking": tracking}, f)
    new, new_ra = tuple(res["recommend"]), res.get("recommend_ra")
    s["sessions"].append({"date": stamp, "dpi": list(cur), "ra": cur_ra, "recommend": list(new),
                          "recommend_ra": new_ra, "hit_rate": res["hit_rate"],
                          "gain": {k: v["gain"] for k, v in res["dirs"].items()}})
    save(s)
    if new == tuple(cur) and (not new_ra or new_ra == cur_ra):
        print("\nNo change needed - your aim is balanced at these settings.")
        return
    extra = f" and Raw Accel left x{new_ra[0]:.3f} / up x{new_ra[1]:.3f}" if new_ra else ""
    print(f"\nChange: horizontal {new[0] / cur[0] - 1:+.1%}, vertical {new[1] / cur[1] - 1:+.1%}"
          + (f", left {new_ra[0] / cur_ra[0] - 1:+.1%}, up {new_ra[1] / cur_ra[1] - 1:+.1%}" if new_ra else ""))
    if not (a.yes or (ask(f"Apply {new[0]} x {new[1]} DPI{extra}? [y/N] ") or "n").lower() == "y"):
        return
    remember_original(s, mouse, ra)
    # keep your speed multiplier: new calibrated base = result / the multiplier you were using
    if s["base"]:
        s["speed"] = cur[0] / s["base"][0]
    s["base"] = [new[0] / s["speed"], new[1] / s["speed"]]
    got = apply_speed(s, mouse)
    if new_ra:
        ra.set(*new_ra)
        print(f"Raw Accel now left x{new_ra[0]:.3f}, up x{new_ra[1]:.3f}")
    print("This applies in every game. Play a few days on it, then calibrate again to refine.\n"
          "'python aimtune.py restore' puts everything back.")
    if synapse_running():
        print(f"\nSynapse is running: set the same DPI there too, or it may put its old value back on restart.\n"
              f"  Synapse > your mouse > Performance > turn on 'Enable X-Y Sensitivity' > X={got[0]}, Y={got[1]}")


def cmd_speed(a):
    s = load()
    mouse = find_basilisk()
    if not s["base"]:
        s["base"] = list(mouse.get_dpi())
        s["speed"] = 1.0
    v = (a.value or "").strip().replace(" ", "")
    if not v:
        print(f"Speed x{s['speed']:.3f} of calibrated {s['base'][0]:.0f} x {s['base'][1]:.0f} -> "
              f"{effective(s)[0]} x {effective(s)[1]} DPI. Buttons step {s['step']:.0%}.")
        return
    try:
        num = float(v.rstrip("%"))
        if v[0] in "+-":            # +5 / -10%  -> change by that percent
            m = s["speed"] * (1 + num / 100)
        elif v.endswith("%") or num > 3:  # 90% or 90 -> 90 percent
            m = num / 100
        else:                       # 1.1 -> multiplier
            m = num
    except ValueError:
        sys.exit("Examples: speed 1.1   speed 90%   speed +5%   speed -10%")
    s["speed"] = max(0.5, min(2.0, m))
    if a.step:
        s["step"] = max(0.01, min(0.25, a.step / 100))
    apply_speed(s, mouse)


def cmd_buttons(_):
    s = load()
    mouse = find_basilisk()
    if not s["base"]:
        s["base"], s["speed"] = list(mouse.get_dpi()), 1.0
        save(s)
    target = effective(s)
    mouse.set_dpi(*target)
    print(f"Watching your DPI buttons: each press = {s['step']:.0%} faster/slower (same X:Y ratio).\n"
          f"Now {target[0]} x {target[1]}. Leave this window open while you play; Ctrl+C to stop.")
    try:
        while True:
            time.sleep(0.15)
            try:
                cur = mouse.get_dpi()
            except (RazerError, OSError):
                time.sleep(2)
                mouse = find_basilisk()
                mouse.set_dpi(*target)
                continue
            if cur != target:  # the mouse jumped to one of its own stages: treat it as up/down
                up = cur[0] > target[0]
                s["speed"] = max(0.5, min(2.0, s["speed"] * ((1 + s["step"]) if up else 1 / (1 + s["step"]))))
                target = effective(s)
                mouse.set_dpi(*target)
                save(s)
                print(f"{time.strftime('%H:%M:%S')}  {'faster' if up else 'slower'}: {target[0]} x {target[1]} "
                      f"(speed x{s['speed']:.3f})")
    except KeyboardInterrupt:
        mouse.set_dpi(*target, store=True)
        print(f"\nStopped. {target[0]} x {target[1]} saved on the mouse.")


def cmd_pad(_):
    from padtrace import pad_advice, run_pad_trace
    s = load()
    mouse = find_basilisk()
    dpi = mouse.get_dpi()
    ra = rawaccel(s)
    before = ra.get() if ra else None
    if ra:
        ra.set(1.0, 1.0)  # measure true distance, without the left/up multipliers
    try:
        res = run_pad_trace(dpi)
    finally:
        if ra:
            ra.set(*before)
    if not res:
        print("Cancelled.")
        return
    s["settings"]["pad_cm"], s["settings"]["pad_h_cm"] = round(res[0], 1), round(res[1], 1)
    save(s)
    st = s["settings"]
    cm360_now = st["cm360"] * st["base_dpi"] / dpi[0] if st["cm360"] else None
    print("\n".join(pad_advice(res[0], res[1], dpi, cm360_now)))
    print("\nSaved. Calibration uses this to never make your sensitivity too slow for your pad.")


def cmd_hasstages(_):
    """Can this mouse store DPI stages? Tested once by writing its own stages back, then remembered."""
    s = load()
    mouse = find_basilisk()
    cache = s.setdefault("stage_support", {})
    key = f"{mouse.pid:04x}"
    if key not in cache:
        ok = False
        st = mouse.get_stages()
        if st:
            try:
                mouse.set_stages([tuple(x) for x in st[0]], st[1])
                ok = mouse.get_stages() == st
            except RazerError:
                ok = False
        cache[key] = ok
        save(s)
    print("yes" if cache[key] else "no")
    sys.exit(0 if cache[key] else 1)


def cmd_cm360(a):
    s = load()
    dpi = find_basilisk().get_dpi()
    s["settings"]["cm360"], s["settings"]["base_dpi"] = a.cm, dpi[0]
    save(s)
    print(f"Saved: {a.cm} cm per 360 at {dpi[0]} x {dpi[1]} DPI. The aim test will now feel like your game.")


def cmd_selftest(_):
    import selftest
    if not selftest.run():
        sys.exit(1)


def cmd_detect(_):
    s = load()
    m = find_basilisk()
    x, y = m.get_dpi()
    poll = m.get_polling()
    print(f"{m.name}  (PID 0x{m.pid:04X}, max {m.max_dpi} DPI)")
    print(f"DPI: {x} x {y}   Polling: {f'{poll} Hz' if poll else 'unknown'}")
    print(f"Razer Synapse: {'running (fine)' if synapse_running() else 'not running'}")
    r = s["rawaccel"]
    if r["dir"]:
        try:
            lr, ud = RawAccel(r["dir"]).get()
            print(f"Raw Accel: {'ON' if r['enabled'] else 'linked but off'} - left x{lr:.3f}, up x{ud:.3f}")
        except RawAccelError as e:
            print(f"Raw Accel: {e}")
    else:
        print("Raw Accel: not linked (optional)")
    if poll and poll < 1000:
        print("Tip: 1000 Hz gives smoother aim. 'python aimtune.py polling 1000' sets it.")


def cmd_history(_):
    s = load()
    if not s["sessions"]:
        print("No calibrations yet.")
    for x in s["sessions"]:
        g = "  ".join(f"{k} {v:.2f}" for k, v in x["gain"].items() if v)
        ra = f" + RA {x['recommend_ra'][0]:.2f}/{x['recommend_ra'][1]:.2f}" if x.get("recommend_ra") else ""
        print(f"{x['date']}  DPI {x['dpi'][0]}x{x['dpi'][1]}  hit {x['hit_rate']:.0%}  {g}  "
              f"-> {x['recommend'][0]}x{x['recommend'][1]}{ra}")


def cmd_restore(_):
    s = load()
    o = s["original"]
    if not o:
        print("Nothing to restore - AimTune hasn't changed anything.")
        return
    mouse = find_basilisk()
    if o.get("stages"):
        try:
            mouse.set_stages([tuple(x) for x in o["stages"][0]], o["stages"][1])
        except RazerError:
            pass
    mouse.set_dpi(*o["dpi"], store=True)
    s["base"], s["speed"] = None, 1.0
    msg = f"DPI back to {o['dpi'][0]} x {o['dpi'][1]}"
    if o.get("ra") and s["rawaccel"]["dir"]:
        RawAccel(s["rawaccel"]["dir"]).set(*o["ra"])
        msg += f", Raw Accel back to left x{o['ra'][0]}, up x{o['ra'][1]}"
    s["original"] = None
    save(s)
    print(msg)


def cmd_rawaccel(a):
    s = load()
    r = s["rawaccel"]
    if a.action == "setup":
        if not a.folder:
            sys.exit('Usage: python aimtune.py rawaccel setup "C:\\path\\to\\your\\RawAccel\\folder"')
        ra = RawAccel(a.folder)
        lr, ud = ra.get()
        r.update(dir=os.path.abspath(a.folder), enabled=True)
        save(s)
        print(f"Linked Raw Accel ({r['dir']}). Current left x{lr}, up x{ud}. "
              "Backup saved as settings.json.before-aimtune.")
        print("Raw Accel mode is ON. It applies in every game. Your anti-cheat risk is your call (see README).\n"
              "Next: python aimtune.py calibrate")
    elif a.action in ("on", "off"):
        if not r["dir"]:
            sys.exit("Run 'python aimtune.py rawaccel setup <folder>' first.")
        r["enabled"] = a.action == "on"
        if not r["enabled"]:
            o = s.get("original") or {}
            RawAccel(r["dir"]).set(*(o.get("ra") or (1.0, 1.0)))
            print("Raw Accel mode off: left/up multipliers reset. AimTune now uses DPI only.")
        else:
            print("Raw Accel mode on. Calibrate again so it can measure left/right and up/down.")
        save(s)
    else:
        print(f"Raw Accel: {r['dir'] or 'not linked'} - {'ON' if r['enabled'] else 'off'}")


def cmd_hidinfo(_):
    import razer_dpi
    if razer_dpi.hid is None:
        sys.exit("No HID access.")
    devs = razer_dpi.hid.enumerate(razer_dpi.RAZER_VID)
    if not devs:
        print("No Razer HID devices found.")
    for d in devs:
        print(f"PID 0x{d['product_id']:04X}  interface {d.get('interface_number')}  usage page 0x{d.get('usage_page', 0):04X}"
              f"  usage 0x{d.get('usage', 0):02X}  feature bytes {d.get('feature_len')}"
              f"  {'<- known Basilisk' if d['product_id'] in razer_dpi.MODELS else ''}")


def cmd_set(a):
    got = find_basilisk().set_dpi(a.x, a.y or a.x, store=True)
    print(f"DPI {got[0]} x {got[1]} (saved on the mouse)")


def cmd_polling(a):
    find_basilisk().set_polling(a.hz)
    print(f"Polling rate set to {a.hz} Hz")


def main():
    ap = argparse.ArgumentParser(description="PureVector-style calibration for Razer Basilisk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("--trials", type=int, default=80)
    c.add_argument("--track", type=int, default=30, help="tracking test seconds (0 skips)")
    c.add_argument("--yes", action="store_true", help="apply without asking")
    c.set_defaults(fn=cmd_calibrate)
    for name, fn in (("setup", cmd_setup), ("detect", cmd_detect), ("history", cmd_history),
                     ("restore", cmd_restore), ("hidinfo", cmd_hidinfo), ("pad", cmd_pad),
                     ("buttons", cmd_buttons), ("selftest", cmd_selftest), ("hasstages", cmd_hasstages)):
        sub.add_parser(name).set_defaults(fn=fn)
    r = sub.add_parser("rawaccel", help="optional per-direction mode via the official Raw Accel")
    r.add_argument("action", choices=["setup", "on", "off", "status"])
    r.add_argument("folder", nargs="?")
    r.set_defaults(fn=cmd_rawaccel)
    cm = sub.add_parser("cm360", help="save your cm per 360 at your current DPI")
    cm.add_argument("cm", type=float)
    cm.set_defaults(fn=cmd_cm360)
    sp = sub.add_parser("speed", help="scale calibrated DPI: 1.1, 90%%, +5%%")
    sp.add_argument("value", nargs="?")
    sp.add_argument("--step", type=float, help="percent per DPI button press (default 5)")
    sp.set_defaults(fn=cmd_speed)
    st = sub.add_parser("set")
    st.add_argument("x", type=int)
    st.add_argument("y", type=int, nargs="?")
    st.set_defaults(fn=cmd_set)
    po = sub.add_parser("polling")
    po.add_argument("hz", type=int, choices=[125, 500, 1000])
    po.set_defaults(fn=cmd_polling)
    if sys.argv[1:2] == ["speed"] and len(sys.argv) > 2 and sys.argv[2][:1] == "-" and sys.argv[2][1:2].isdigit():
        sys.argv.insert(2, "--")  # so "speed -10%" isn't read as an option
    a = ap.parse_args()
    log = open(os.path.join(HERE, "aimtune_error.log"), "a", encoding="utf-8")
    import faulthandler
    import traceback
    faulthandler.enable(file=log)  # also catches hard crashes (e.g. a window crash)
    log.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}  {' '.join(sys.argv[1:])}\n")
    log.flush()
    try:
        a.fn(a)
        log.write("finished OK\n")
    except RazerError as e:
        log.write(f"Mouse error: {e}\n")
        sys.exit(f"Mouse error: {e}")
    except RawAccelError as e:
        log.write(f"Raw Accel: {e}\n")
        sys.exit(f"Raw Accel: {e}")
    except KeyboardInterrupt:
        log.write("stopped with Ctrl+C\n")
    except Exception:
        traceback.print_exc(file=log)
        traceback.print_exc()
        sys.exit("\nAimTune crashed - the details are saved in aimtune_error.log")
    finally:
        log.close()


if __name__ == "__main__":
    main()
