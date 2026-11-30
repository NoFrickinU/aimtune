"""Prove the analysis really uses test results: feed it aim data with known mistakes
and check that it finds them and corrects in the right direction."""
import math
import random

from analysis import analyze

SECTORS = ["right", "down-right", "down", "down-left", "left", "up-left", "up", "up-right"]


def _fake(gains, seed=7, W=2560, H=1440):
    rng = random.Random(seed)
    flicks = []
    for i in range(80):
        s = i % 8
        a = math.radians(s * 45 + rng.uniform(-12, 12))
        d = min(W, H) * rng.uniform(0.1, 0.44)
        tx, ty = math.cos(a) * d, math.sin(a) * d
        gx = (gains["left"] if tx < 0 else gains["right"]) * rng.gauss(1, 0.05)
        gy = (gains["up"] if ty < 0 else gains["down"]) * rng.gauss(1, 0.05)
        ex, ey = tx * gx, ty * gy
        smp, t = [(0, 0, 0), (0.17, 0, 0)], 0.0
        while t < 0.25:  # ballistic flick, then a correction onto the target
            u = t / 0.25
            f = 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5
            smp.append((0.18 + t, ex * f, ey * f))
            t += 0.001
        for j in range(150):
            u = j / 150
            f = 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5
            smp.append((0.48 + j * 0.001, ex + (tx - ex) * f, ey + (ty - ey) * f))
        flicks.append({"sector": SECTORS[s], "tx": tx, "ty": ty, "dist": d, "hit": True, "click_time": 0.7,
                       "end": (tx, ty), "samples": smp})
    return flicks, {"w": W, "h": H, "px_per_count": 0.5, "radius": 37}


def run():
    truth = {"right": 1.00, "left": 1.15, "down": 0.95, "up": 1.10}
    flicks, screen = _fake(truth)
    res = analyze(flicks, [], (2000, 1800), screen, ra_ratios=(1.0, 1.0), keep_ratio=True)
    ok = True
    print("Self-test: fake aim data with known overshoots\n")
    print("direction   built in   measured")
    for d, g in truth.items():
        m = res["dirs"][d]["gain"]
        good = abs(m - g) < 0.05
        ok &= good
        print(f"{d:<10} {g:>8.2f}   {m:>8.2f}  {'ok' if good else 'WRONG'}")
    rx, ry = res["recommend"]
    lr, ud = res["recommend_ra"]
    print(f"\nRecommendation from 2000 x 1800 DPI: {rx} x {ry}, Raw Accel left x{lr:.3f}, up x{ud:.3f}")
    checks = [("left overshoot -> left multiplier lowered", lr < 1.0),
              ("up overshoot -> up multiplier lowered", ud < 1.0),
              ("X:Y ratio kept", abs(rx / ry - 2000 / 1800) < 0.01)]
    for name, good in checks:
        ok &= good
        print(f"  {'ok   ' if good else 'WRONG'} {name}")
    print("\nSELF-TEST PASSED - test results drive the changes." if ok else "\nSELF-TEST FAILED")
    return ok
