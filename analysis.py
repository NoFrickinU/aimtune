"""Turn trainer data into aim stats and a per-axis DPI recommendation.

For each flick we find where your first (ballistic) movement stopped, before
any correction. gain = that distance / target distance: 1.00 = perfect,
1.10 = overshot 10%, 0.90 = 10% short. Tracking adds how fast you follow
compared to the target, and how far you swing past it when it turns.
"""
import math

TARGET_GAIN = 0.95   # slight undershoot + small correction is the fastest human aim
DAMPING = 0.5        # apply half the correction per session; recalibrate to refine
MAX_STEP = (0.80, 1.25)
MIN_TRIALS = 12


def _flick_features(t):
    s, tx, ty = t["samples"], t["tx"], t["ty"]
    d = math.hypot(tx, ty)
    ux, uy = tx / d, ty / d
    v = []
    for a, b in zip(s, s[1:]):
        dt = b[0] - a[0]
        if dt > 0:
            v.append((((b[1] - a[1]) * ux + (b[2] - a[2]) * uy) / dt, b))
    if len(v) < 5:
        return None
    sm = [sum(x for x, _ in v[max(0, j - 2): j + 3]) / len(v[max(0, j - 2): j + 3]) for j in range(len(v))]
    pj = max(range(len(sm)), key=lambda j: sm[j])
    peak = sm[pj]
    if peak <= 0:
        return None
    end = next((j for j in range(pj + 1, len(sm)) if sm[j] < 0.1 * peak), len(sm) - 1)
    _, px, py = v[end][1]
    onset = next((b[0] for _, b in v if (b[1] * ux + b[2] * uy) > 0.03 * d), None)
    # sub-movements after the primary one = corrections
    corr, above = 0, False
    for j in range(end, len(sm)):
        speed = abs(sm[j])
        if speed > 0.15 * peak and not above:
            corr += 1
        above = speed > 0.15 * peak
    # how curved the path was, and which way the endpoint drifted (deg, + = clockwise)
    dev = max(abs(b[1] * uy - b[2] * ux) for _, b in v[:end + 1]) / d
    ang = math.degrees(math.atan2(px * uy - py * ux, px * ux + py * uy)) * -1
    return {"px": px, "py": py, "gain": (px * tx + py * ty) / d ** 2, "onset": onset,
            "primary_end": v[end][1][0], "corrections": corr, "curve": dev, "angle_err": ang}


def _tracking(tr, radius):
    if len(tr) < 200:
        return None
    T = tr[-1][0]
    ts = [2.0 + i * 0.01 for i in range(int((T - 2.0) / 0.01))]
    if len(ts) < 300:
        return None
    rs, j = [], 0
    for t in ts:  # resample at 100 Hz
        while j < len(tr) - 2 and tr[j + 1][0] < t:
            j += 1
        a, b = tr[j], tr[j + 1]
        f = 0 if b[0] == a[0] else (t - a[0]) / (b[0] - a[0])
        rs.append([a[i] + (b[i] - a[i]) * f for i in range(1, 5)])
    on = sum(math.hypot(r[2] - r[0], r[3] - r[1]) <= radius * 1.5 for r in rs) / len(rs)
    out = {"on_target": on}
    for axis, gi, ci in (("x", 0, 2), ("y", 1, 3)):
        g = [r[gi] for r in rs]
        c = [r[ci] for r in rs]
        vg = [(g[i + 1] - g[i - 1]) / 0.02 for i in range(1, len(g) - 1)]
        vc = [(c[i + 1] - c[i - 1]) / 0.02 for i in range(1, len(c) - 1)]
        best = None
        for lag in range(0, 26):  # 0-250 ms reaction lag
            n = len(vg) - lag
            num = sum(vc[i + lag] * vg[i] for i in range(n))
            den = math.sqrt(sum(vg[i] ** 2 for i in range(n)) * sum(vc[i + lag] ** 2 for i in range(n))) or 1
            if best is None or num / den > best[1]:
                best = (lag, num / den)
        lag = best[0]
        n = len(vg) - lag
        gain = sum(vc[i + lag] * vg[i] for i in range(n)) / (sum(vg[i] ** 2 for i in range(n)) or 1)
        overs = []  # swing past the target where it reverses
        for i in range(1, len(vg)):
            if vg[i - 1] * vg[i] < 0 and abs(vg[i - 1]) > 1e-6:
                sgn = 1 if vg[i - 1] > 0 else -1
                turn = g[i + 1]
                win = c[i + 1: i + 41]
                if win:
                    overs.append(max(0.0, max(sgn * (w - turn) for w in win)))
        out[axis] = {"gain": gain, "lag_ms": lag * 10, "corr": best[1],
                     "reversal_overshoot_px": sum(overs) / len(overs) if overs else 0.0, "reversals": len(overs)}
    return out


MAX_SPREAD = 0.30   # flick-to-flick spread above this means the test wasn't representative
MIN_USABLE = 30


def analyze(flicks, tracking, dpi, screen, hand="right", cm360_now=None, pad_cm=None, ra_ratios=None,
            keep_ratio=False):
    """ra_ratios: current Raw Accel (left, up) multipliers if Raw Accel mode is on for this game."""
    dpi_x, dpi_y = dpi
    rows = []
    for t in flicks:
        f = _flick_features(t)
        if f and 0.3 <= f["gain"] <= 2.0:
            rows.append({**t, **f})
    if not rows:
        return None
    mn = min(screen["w"], screen["h"])

    def mean(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else None

    def axis(key_t, key_p, sign=0):
        use = [r for r in rows if (abs(r[key_t]) if not sign else r[key_t] * sign) > 0.3 * r["dist"]]
        st = sum(r[key_t] ** 2 for r in use)
        if len(use) < 3 or st == 0:
            return {"gain": None, "se": None, "n": len(use)}
        g = sum(r[key_p] * r[key_t] for r in use) / st
        res = sum((r[key_p] - g * r[key_t]) ** 2 for r in use)
        return {"gain": g, "se": math.sqrt(res / (len(use) - 1) / st), "n": len(use)}

    def group(pred):
        g = [r for r in rows if pred(r)]
        if not g:
            return None
        return {"n": len(g), "gain": mean([r["gain"] for r in g]), "hit_rate": sum(r["hit"] for r in g) / len(g),
                "time": mean([r["click_time"] for r in g]), "overshoot_rate": sum(r["gain"] > 1 for r in g) / len(g),
                "angle_err": mean([r["angle_err"] for r in g]), "corrections": mean([r["corrections"] for r in g])}

    order = ["up", "up-right", "right", "down-right", "down", "down-left", "left", "up-left"]
    sectors = {s: group(lambda r, s=s: r["sector"] == s) for s in order}
    inward, outward = ("left", "right") if hand == "right" else ("right", "left")
    body = {"away (up)": group(lambda r: "up" in r["sector"]),
            "toward (down)": group(lambda r: "down" in r["sector"]),
            f"across inward ({inward})": group(lambda r: inward in r["sector"]),
            f"across outward ({outward})": group(lambda r: outward in r["sector"])}
    bands = {"short": group(lambda r: r["dist"] < 0.2 * mn),
             "medium": group(lambda r: 0.2 * mn <= r["dist"] < 0.32 * mn),
             "long": group(lambda r: r["dist"] >= 0.32 * mn)}
    gains = [r["gain"] for r in rows]
    gm = mean(gains)
    consistency = math.sqrt(sum((g - gm) ** 2 for g in gains) / len(gains))
    stats = {"reaction_ms": (mean([r["onset"] for r in rows]) or 0) * 1000,
             "settle_ms": (mean([r["click_time"] - r["primary_end"] for r in rows if r["click_time"]]) or 0) * 1000,
             "corrections": mean([r["corrections"] for r in rows]),
             "curve": mean([r["curve"] for r in rows]),
             "angle_err": mean([r["angle_err"] for r in rows]),
             "consistency": consistency}
    trk = _tracking(tracking, screen["radius"]) if tracking else None
    ax = {"x": axis("tx", "px"), "y": axis("ty", "py")}
    dirs = {"right": axis("tx", "px", 1), "left": axis("tx", "px", -1),
            "down": axis("ty", "py", 1), "up": axis("ty", "py", -1)}

    # ---- recommendation ------------------------------------------------------
    damp = DAMPING * (0.6 if consistency > 0.25 else 1.0)
    rec, notes = {}, []
    if consistency > 0.25:
        notes.append(f"your flick distance varies a lot (+/-{consistency:.0%}); practice will help more than "
                     "settings, so changes are kept small")
    for a, cur in (("x", dpi_x), ("y", dpi_y)):
        lab = "horizontal" if a == "x" else "vertical"
        g, se, n = ax[a]["gain"], ax[a]["se"], ax[a]["n"]
        if g is None or n < MIN_TRIALS:
            rec[a] = cur
            notes.append(f"{lab}: not enough flicks ({n}), unchanged")
            continue
        lr = 0.7 * math.log(g / TARGET_GAIN)
        tg = trk[a]["gain"] if trk and trk[a]["corr"] > 0.6 else None
        lr += 0.3 * math.log(tg) if tg else 0.3 * math.log(g / TARGET_GAIN)
        if abs(g - TARGET_GAIN) < max(2 * se, 0.03) and (tg is None or abs(tg - 1) < 0.06):
            rec[a] = cur
            notes.append(f"{lab}: flick {g:.2f}" + (f", tracking {tg:.2f}" if tg else "") + " - balanced, unchanged")
            continue
        fct = min(MAX_STEP[1], max(MAX_STEP[0], math.exp(-damp * lr)))
        new = int(round(cur * fct / 10) * 10)
        if a == "x" and cm360_now and pad_cm and new < cur:
            floor = cur * cm360_now / (1.8 * pad_cm)  # a 180 must fit in 90% of your traced pad
            if new < floor:
                new = int(math.ceil(floor / 10) * 10)
                notes.append(f"horizontal: limited so a 180 still fits your {pad_cm:.0f} cm mousepad")
        rec[a] = new
        kind = "overshooting" if lr > 0 else "undershooting"
        notes.append(f"{lab}: {kind} (flick {g:.2f}" + (f", tracking {tg:.2f}" if tg else "") + f") -> DPI {cur} -> {new}")

    if keep_ratio and (rec["x"], rec["y"]) != (dpi_x, dpi_y):
        f = math.sqrt(rec["x"] / dpi_x * rec["y"] / dpi_y)
        rec["x"], rec["y"] = int(round(dpi_x * f / 10) * 10), int(round(dpi_y * f / 10) * 10)
        notes.append(f"keeping your {dpi_x}:{dpi_y} ratio -> both axes scaled {f - 1:+.1%}")

    if consistency > MAX_SPREAD or len(rows) < MIN_USABLE:
        rec = {"x": dpi_x, "y": dpi_y}
        notes = [f"your flicks varied too much (+/-{consistency:.0%}, {len(rows)} usable) for a reliable "
                 "result, so nothing is changed. Take the test like a warmed-up game session."]
        ra_ratios = None

    # ---- Raw Accel: separate multiplier for left and for up ------------------
    rec_ra = None
    if ra_ratios is not None:
        rec_ra = list(ra_ratios)
        for a, pos, neg, i in (("x", "right", "left", 0), ("y", "down", "up", 1)):
            gp, gn = dirs[pos], dirs[neg]
            if gp["gain"] is None or gn["gain"] is None or min(gp["n"], gn["n"]) < 8:
                notes.append(f"{neg}/{pos}: not enough flicks to compare, Raw Accel {neg} multiplier unchanged")
                continue
            se = math.sqrt(gp["se"] ** 2 + gn["se"] ** 2)
            if abs(gn["gain"] - gp["gain"]) < max(2 * se, 0.04):
                notes.append(f"{neg} {gn['gain']:.2f} vs {pos} {gp['gain']:.2f} - even, {neg} multiplier unchanged")
                continue
            fp, fn = (TARGET_GAIN / gp["gain"]) ** damp, (TARGET_GAIN / gn["gain"]) ** damp
            step = min(1.18, max(0.85, fn / fp))
            rec_ra[i] = round(min(1.4, max(0.7, ra_ratios[i] * step)), 3)
            step = rec_ra[i] / ra_ratios[i]
            if not keep_ratio:  # DPI targets the + direction; with the ratio locked, the multiplier does it all
                rec[a] = int(round(rec[a] / math.sqrt(step) / 10) * 10)
            notes.append(f"{neg} {gn['gain']:.2f} vs {pos} {gp['gain']:.2f} -> Raw Accel {neg} multiplier "
                         f"{ra_ratios[i]:.3f} -> {rec_ra[i]:.3f}")

    # ---- things DPI can't fix, but worth knowing ----------------------------
    tips = []
    s, l = bands["short"], bands["long"]
    if s and l and s["gain"] - l["gain"] > 0.12:
        tips.append(f"You overshoot short flicks ({s['gain']:.0%}) and come up short on long ones ({l['gain']:.0%}). "
                    "That usually means wrist aim on small flicks and arm aim on big ones. DPI picks the middle.")
    ups, downs = body["away (up)"], body["toward (down)"]
    if ra_ratios is None and ups and downs and abs(ups["gain"] - downs["gain"]) > 0.1:
        tips.append(f"Up flicks land at {ups['gain']:.0%} but down flicks at {downs['gain']:.0%}. Your mouse only has "
                    "one vertical DPI, so the average is used - practice the weaker one.")
    if abs(stats["angle_err"]) > 4:
        tips.append(f"Your flicks drift {abs(stats['angle_err']):.0f} degrees "
                    f"{'clockwise' if stats['angle_err'] > 0 else 'counter-clockwise'}. That's usually the mouse "
                    "sitting rotated in your hand, or a pivot from the wrist. Try straightening your grip.")
    if stats["corrections"] and stats["corrections"] > 1.6:
        tips.append(f"You average {stats['corrections']:.1f} corrections per target. Aim for one.")
    if trk:
        for a, lab in (("x", "horizontal"), ("y", "vertical")):
            ro = trk[a]["reversal_overshoot_px"] / (screen["radius"] * 1.5)
            if ro > 0.8:
                tips.append(f"When the target turns {lab}ly you swing {ro:.1f} target-widths past it before "
                            "following back.")

    return {"n": len(rows), "hit_rate": sum(r["hit"] for r in rows) / len(rows), "axes": ax,
            "sectors": sectors, "body": body, "bands": bands, "stats": stats, "tracking": trk,
            "dirs": dirs, "recommend": (rec["x"], rec["y"]), "recommend_ra": rec_ra, "notes": notes, "tips": tips}


def report(res, dpi):
    def table(title, groups):
        out = [f"{title:<26} n  landed  over%  hit%   time  drift", "-" * 64]
        for name, s in groups.items():
            if s:
                t = f"{s['time'] * 1000:.0f}ms" if s["time"] else "-"
                out.append(f"{name:<24} {s['n']:>3}  {s['gain'] * 100:>5.0f}%  {s['overshoot_rate'] * 100:>4.0f}%"
                           f"  {s['hit_rate'] * 100:>4.0f}%  {t:>6}  {s['angle_err']:+4.0f}°")
        return out

    st = res["stats"]
    out = [f"\nUsable flicks: {res['n']}   hit rate: {res['hit_rate']:.0%}   DPI: {dpi[0]} x {dpi[1]}",
           f"Reaction {st['reaction_ms']:.0f} ms   settle {st['settle_ms']:.0f} ms   "
           f"corrections {st['corrections']:.1f}   consistency +/-{st['consistency']:.0%}", ""]
    out += table("By direction", res["sectors"]) + [""]
    out += table("By body movement", res["body"]) + [""]
    out += table("By flick distance", res["bands"]) + [""]
    for a in ("x", "y"):
        g = res["axes"][a]
        if g["gain"] is not None:
            out.append(f"{'Horizontal' if a == 'x' else 'Vertical'} flick gain: {g['gain']:.3f} +/- {g['se']:.3f} (n={g['n']})")
    out.append("Per direction: " + "   ".join(f"{d} {g['gain']:.2f}" for d, g in res["dirs"].items() if g["gain"]))
    trk = res["tracking"]
    if trk:
        out.append(f"Tracking: on target {trk['on_target']:.0%}   "
                   + "   ".join(f"{'H' if a == 'x' else 'V'} speed {trk[a]['gain']:.2f}, lag {trk[a]['lag_ms']} ms"
                                for a in ("x", "y")))
    out.append("(landed = where your first flick stopped vs. the target, 100% = perfect; drift = path angle off target)")
    out += ["", "Changes:"] + ["  " + n for n in res["notes"]]
    if res["tips"]:
        out += ["", "Things DPI can't fix:"] + ["  - " + t for t in res["tips"]]
    rx, ry = res["recommend"]
    out.append(f"\nRecommended DPI: {rx} x {ry}   (horizontal {rx / dpi[0] - 1:+.1%}, vertical {ry / dpi[1] - 1:+.1%})")
    if res.get("recommend_ra"):
        out.append(f"Recommended Raw Accel multipliers: left {res['recommend_ra'][0]:.3f}   up {res['recommend_ra'][1]:.3f}")
    return "\n".join(out)
