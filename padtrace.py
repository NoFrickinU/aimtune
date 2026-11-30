"""Measure your mousepad by tracing its edges with the mouse, and explain what fits on it."""
import math

BG = (12, 12, 16)


def run_pad_trace(dpi):
    """Returns (width_cm, height_cm) of the area the mouse travelled, or None if cancelled."""
    from trainer import _dpi_aware
    _dpi_aware()
    import pygame
    pygame.init()
    screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    W, H = screen.get_size()
    font = pygame.font.SysFont("consolas", 22)
    big = pygame.font.SysFont("consolas", 34)
    clock = pygame.time.Clock()
    pygame.mouse.set_visible(False)
    pygame.event.set_grab(True)
    pygame.mouse.get_rel()
    path, tracing, result = [], False, None
    x = y = 0

    def text(s, pos, f=font, col=(200, 200, 200)):
        screen.blit(f.render(s, True, col), pos)

    while True:
        for e in pygame.event.get():
            if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                pygame.quit()
                return None
            if e.type == pygame.KEYDOWN and e.key == pygame.K_RETURN and result:
                pygame.quit()
                return result
            if e.type == pygame.KEYDOWN and e.key == pygame.K_r:
                path, result = [], None
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                tracing, path, result, x, y = True, [(0, 0)], None, 0, 0
                pygame.mouse.get_rel()
            if e.type == pygame.MOUSEBUTTONUP and e.button == 1 and tracing:
                tracing = False
                xs, ys = [p[0] for p in path], [p[1] for p in path]
                if len(path) > 20:
                    result = ((max(xs) - min(xs)) / dpi[0] * 2.54, (max(ys) - min(ys)) / dpi[1] * 2.54)
        dx, dy = pygame.mouse.get_rel()
        if tracing:
            x += dx
            y += dy
            path.append((x, y))
        screen.fill(BG)
        text("Measure your mousepad", (40, 30), big)
        text("1. Put the mouse in the top-left corner of your pad (keep it fully on the pad).", (40, 90))
        text("2. Hold the LEFT button and slowly slide around all four edges of the pad.", (40, 120))
        text("3. Release the button when you're back at the start.", (40, 150))
        if result:
            text(f"Usable area: {result[0]:.1f} cm wide x {result[1]:.1f} cm tall", (40, 200), big, (90, 230, 130))
            text("Enter = save    R = redo    Esc = cancel", (40, 250))
        elif tracing:
            text("Tracing... release when you're done.", (40, 200), big, (230, 200, 90))
        if len(path) > 1:
            xs, ys = [p[0] for p in path], [p[1] for p in path]
            span = max(max(xs) - min(xs), max(ys) - min(ys), 1)
            sc = min(W * 0.6, H * 0.55) / span
            ox, oy = W * 0.2 - min(xs) * sc, H * 0.38 - min(ys) * sc
            pts = [(ox + px * sc, oy + py * sc) for px, py in path[:: max(1, len(path) // 4000)]]
            pygame.draw.lines(screen, (120, 170, 255), False, pts, 2)
        pygame.display.flip()
        clock.tick(500)


def pad_advice(w_cm, h_cm, dpi, cm360_now):
    """Plain-language notes on what sensitivity your pad supports."""
    out = [f"Usable mousepad area: {w_cm:.1f} x {h_cm:.1f} cm"]
    if not cm360_now:
        out.append("Add your cm/360 in setup to see which turns fit on your pad.")
        return out
    yx = dpi[0] / dpi[1]  # vertical moves further per degree if Y DPI is lower
    turn180, v_full = cm360_now / 2, cm360_now / 2 * yx
    out.append(f"Your sensitivity: {cm360_now:.1f} cm per 360 at {dpi[0]} x {dpi[1]} DPI")
    out.append(f"  180-degree turn needs {turn180:.1f} cm: "
               + ("fits in one swipe" if turn180 <= w_cm * 0.9 else "does NOT fit - you'd have to lift the mouse"))
    out.append(f"  360-degree turn needs {cm360_now:.1f} cm: "
               + ("fits" if cm360_now <= w_cm * 0.9 else "needs a lift (normal for most players)"))
    out.append(f"  straight down to straight up needs {v_full:.1f} cm: "
               + ("fits" if v_full <= h_cm * 0.9 else "does NOT fit vertically"))
    slowest = w_cm * 0.9 * 2  # slowest cm/360 where a 180 still fits
    min_dpi = math.ceil(dpi[0] * cm360_now / slowest / 10) * 10
    out.append(f"  Slowest your pad allows for a one-swipe 180: {slowest:.0f} cm/360 (about {min_dpi} DPI "
               "at your current in-game sensitivity). AimTune never lowers your DPI past this.")
    return out
