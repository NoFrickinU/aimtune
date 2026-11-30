"""Fullscreen calibration: flick targets, then a tracking target.

Uses SDL relative mouse mode (raw input on Windows), so Windows pointer speed
and "Enhance pointer precision" don't affect the data. It's an ordinary window:
no hooks, no drivers, nothing that touches games.
"""
import math
import random
import time

SECTORS = ["right", "down-right", "down", "down-left", "left", "up-left", "up", "up-right"]
BG = (12, 12, 16)


def _dpi_aware():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def px_per_count(screen_w, cm360, base_dpi, hfov=103.0):
    """Pixels per mouse count so the trainer matches the game at base_dpi.
    Fixed per profile, so if DPI changes later the trainer gets faster/slower
    exactly like the game does."""
    cm_per_screen = cm360 * hfov / 360.0 if cm360 else 10.0
    return screen_w / (cm_per_screen * base_dpi / 2.54)


def run_trainer(k=None, cm360=None, base_dpi=800, trials=80, warmup=8, track_seconds=30, seed=None,
                title="AimTune calibration"):
    """Returns (flicks, tracking, info). Esc ends early."""
    _dpi_aware()
    import pygame

    rng = random.Random(seed)
    pygame.init()
    screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    pygame.display.set_caption("AimTune")
    W, H = screen.get_size()
    cx, cy = W / 2, H / 2
    if k is None:
        k = px_per_count(W, cm360, base_dpi)
    radius = max(10, int(H * 0.018))
    font = pygame.font.SysFont("consolas", 22)
    big = pygame.font.SysFont("consolas", 34)
    clock = pygame.time.Clock()
    info = {"w": W, "h": H, "px_per_count": k, "radius": radius}

    def text(s, pos, f=font, col=(200, 200, 200)):
        screen.blit(f.render(s, True, col), pos)

    def quit_pressed(events):
        return any(e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE for e in events)

    def cross(x, y):
        px, py = int(cx + x), int(cy + y)
        pygame.draw.line(screen, (240, 240, 240), (px - 8, py), (px + 8, py), 2)
        pygame.draw.line(screen, (240, 240, 240), (px, py - 8), (px, py + 8), 2)

    def intro(lines):
        pygame.event.set_grab(False)
        while True:
            ev = pygame.event.get()
            if quit_pressed(ev):
                return False
            if any(e.type == pygame.MOUSEBUTTONDOWN or (e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE)
                   for e in ev):
                pygame.event.set_grab(True)
                pygame.mouse.get_rel()
                return True
            screen.fill(BG)
            for i, s in enumerate(lines):
                text(s, (W * 0.16, H * 0.3 + i * 40), big if i == 0 else font)
            pygame.display.flip()
            clock.tick(60)

    pygame.mouse.set_visible(False)
    flicks, tracking = [], []
    total = warmup + trials
    plan = [i % 8 for i in range(trials)]
    rng.shuffle(plan)
    plan = [rng.randrange(8) for _ in range(warmup)] + plan

    # ---- part 1: flicks -------------------------------------------------------
    ok = intro([title, "",
                f"Part 1 - flicks: {total} targets ({warmup} warm-up), about 3 minutes.",
                "Hold still on the dot. A target appears: flick to it and click.",
                "Aim like you do in game: fast and natural, click when you're on it.",
                "", "Click or press Space to start.   Esc quits."])
    i, flash, aborted = 0, None, not ok
    sx = sy = 0.0  # where the last flick ended; the next one starts here (no re-centering)
    margin = radius * 2 + 30
    dmin, dmax = min(W, H) * 0.10, min(W, H) * 0.44

    def room(ang):
        """How far a target can go in this direction before leaving the screen."""
        dx, dy = math.cos(ang), math.sin(ang)
        lim = []
        if dx > 1e-6:
            lim.append((W / 2 - margin - sx) / dx)
        if dx < -1e-6:
            lim.append((-W / 2 + margin - sx) / dx)
        if dy > 1e-6:
            lim.append((H / 2 - margin - sy) / dy)
        if dy < -1e-6:
            lim.append((-H / 2 + margin - sy) / dy)
        return min(lim) if lim else dmax

    while i < total and not aborted:
        spawn_at = time.perf_counter() + rng.uniform(0.35, 0.8)
        jit = rng.uniform(-12, 12)
        if room(math.radians(plan[i] * 45 + jit)) < dmin:
            # no room this way from here: swap in a later target whose direction fits (keeps the balance)
            for j in range(i + 1, total):
                if (j >= warmup) == (i >= warmup) and room(math.radians(plan[j] * 45 + jit)) >= dmin:
                    plan[i], plan[j] = plan[j], plan[i]
                    break
            else:  # nothing fits: use the roomiest direction
                plan[i] = max(range(8), key=lambda k: room(math.radians(k * 45 + jit)))
        sector = plan[i]
        ang = math.radians(sector * 45 + jit)
        dist = rng.uniform(dmin, max(dmin, min(dmax, room(ang))))
        tx, ty = math.cos(ang) * dist, math.sin(ang) * dist
        bx, by = int(cx + sx), int(cy + sy)
        while time.perf_counter() < spawn_at:
            if quit_pressed(pygame.event.get()):
                aborted = True
                break
            pygame.mouse.get_rel()  # crosshair locked here until the target appears - reposition freely
            screen.fill(BG)
            if flash and time.perf_counter() < flash[1]:
                pygame.draw.circle(screen, flash[0], (bx, by), 40, 3)
            pygame.draw.circle(screen, (90, 90, 110), (bx, by), 5)
            text(f"{i - warmup + 1 if i >= warmup else 'warm-up'} / {trials}", (20, 20))
            pygame.display.flip()
            clock.tick(1000)
        if aborted:
            break
        pygame.mouse.get_rel()
        x = y = 0.0
        t0 = time.perf_counter()
        samples, click = [(0.0, 0.0, 0.0)], None
        while click is None:
            now = time.perf_counter()
            for e in pygame.event.get():
                if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                    aborted = True
                elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                    click = now - t0
            if aborted or now - t0 > 3.0:
                break
            dx, dy = pygame.mouse.get_rel()
            x += dx * k
            y += dy * k
            samples.append((now - t0, x, y))
            screen.fill(BG)
            pygame.draw.circle(screen, (230, 70, 70), (int(cx + sx + tx), int(cy + sy + ty)), radius)
            cross(sx + x, sy + y)
            pygame.display.flip()
            clock.tick(1000)
        if aborted:
            break
        hit = click is not None and math.hypot(x - tx, y - ty) <= radius
        flash = ((70, 220, 110) if hit else (220, 80, 80), time.perf_counter() + 0.2)
        if i >= warmup:
            flicks.append({"sector": SECTORS[sector], "tx": tx, "ty": ty, "dist": dist, "hit": hit,
                           "click_time": click, "end": (x, y), "start": (sx, sy), "samples": samples})
        # next flick starts where this one ended (kept on screen)
        sx = max(-W / 2 + margin, min(W / 2 - margin, sx + x))
        sy = max(-H / 2 + margin, min(H / 2 - margin, sy + y))
        i += 1

    # ---- part 2: tracking -----------------------------------------------------
    if not aborted and track_seconds > 0 and intro([
            "Part 2 - tracking", "",
            f"Keep the crosshair on the moving target for {track_seconds} seconds.",
            "It changes direction a lot - follow it, no clicking needed.",
            "", "Click or press Space to start.   Esc skips."]):
        A = min(W, H) * 0.30
        fx = [rng.uniform(0.25, 0.4), rng.uniform(0.7, 1.1)]
        fy = [rng.uniform(0.2, 0.35), rng.uniform(0.6, 0.95)]
        ph = [rng.uniform(0, 2 * math.pi) for _ in range(4)]

        def tpos(t):
            return (A * (0.65 * math.sin(2 * math.pi * fx[0] * t + ph[0]) + 0.35 * math.sin(2 * math.pi * fx[1] * t + ph[1])),
                    0.6 * A * (0.65 * math.sin(2 * math.pi * fy[0] * t + ph[2]) + 0.35 * math.sin(2 * math.pi * fy[1] * t + ph[3])))

        x, y = tpos(0)
        t0 = time.perf_counter()
        pygame.mouse.get_rel()
        while True:
            t = time.perf_counter() - t0
            if t > track_seconds or quit_pressed(pygame.event.get()):
                break
            dx, dy = pygame.mouse.get_rel()
            x += dx * k
            y += dy * k
            gx, gy = tpos(t)
            tracking.append((t, gx, gy, x, y))
            on = math.hypot(x - gx, y - gy) <= radius * 1.5
            screen.fill(BG)
            pygame.draw.circle(screen, (70, 220, 110) if on else (230, 70, 70), (int(cx + gx), int(cy + gy)),
                               int(radius * 1.5))
            cross(x, y)
            text(f"{track_seconds - t:4.1f}s", (20, 20))
            pygame.display.flip()
            clock.tick(1000)

    pygame.event.set_grab(False)
    pygame.mouse.set_visible(True)
    pygame.quit()
    return flicks, tracking, info
