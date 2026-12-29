"""Deterministic generator for the 19 PPM v1 paired calibration fixtures (6 positive + 13 negative).

Generates geometrically accurate, physically consistent scriptless HTML/SVG fixtures
into fixtures/v1/*.html using real 2-bone leg IK, articulated wings, 3-ball cascade
ballistics with gravity, spoked wheel + periodic rolling ground, and pelican anatomy.
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent / 'v1'

# Core geometric constants (1200x900 canvas, 6s seamless cycle)
CX = 600.0
CY = 680.0
WHEEL_R = 115.0
ROAD_Y = CY + WHEEL_R  # 795.0
CRANK_R = 50.0  # 0.435 R (within 0.18R..0.85R)
OMEGA = 2.0 * math.pi / 3.0  # 2 full clockwise revs in 6s (120 deg/s)
ROLL_DIST = 2.0 * 2.0 * math.pi * WHEEL_R  # 4*pi*R = 1445.1326 px in 6s
V_ROLL = ROLL_DIST / 6.0  # omega * R = 240.8554 px/s
TILE_COUNT = 12
TILE_PERIOD = ROLL_DIST / TILE_COUNT  # 120.42772 px -> exact 12-tile wrap at t=6s

# Pelican body & limb anchors (in unicycle local coordinates)
HIP_LEFT = (584.0, 520.0)
HIP_RIGHT = (610.0, 520.0)
THIGH_L = 115.0
SHIN_L = 115.0

SHOULDER_LEFT = (548.0, 430.0)
SHOULDER_RIGHT = (646.0, 430.0)

# 3-ball cascade parameters (Siteswap 3: T_beat=0.5s, T_cycle_ball=1.5s, 2 full periods in 3s)
LEFT_THROW = (455.0, 395.0)
LEFT_CATCH = (345.0, 425.0)
RIGHT_THROW = (745.0, 395.0)
RIGHT_CATCH = (855.0, 425.0)
T_BEAT = 0.5
T_FLIGHT = 1.15
T_CARRY = 0.35
GRAVITY = 1900.0  # px/s^2 -> apex y ~ 96 px (~210 px above pelican head top y=305)
BALL_R = 19.0
BALL_CARRY_DY = -6.0

SKY_COLOR = '#87ceeb'


def _f(v: float) -> str:
    s = f'{v:.3f}'.rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def solve_2bone_ik(
    hip: tuple[float, float],
    ankle: tuple[float, float],
    l1: float = THIGH_L,
    l2: float = SHIN_L,
    bend_sign: float = 1.0,
) -> tuple[float, float]:
    """Exact 2-bone IK returning knee (kx, ky). bend_sign=+1 bends knee forward (+x for downward leg)."""
    hx, hy = hip
    ax, ay = ankle
    dx = ax - hx
    dy = ay - hy
    dist = math.hypot(dx, dy)
    dist = max(abs(l1 - l2) + 1e-3, min(l1 + l2 - 1e-3, dist))
    a = (l1 * l1 - l2 * l2 + dist * dist) / (2.0 * dist)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    mx = hx + a * dx / dist
    my = hy + a * dy / dist
    # For downward leg (dy > 0), (dy/dist, -dx/dist) points in +x (forward)
    nx = dy / dist
    ny = -dx / dist
    return mx + bend_sign * h * nx, my + bend_sign * h * ny


def filled_leg_path(
    hip: tuple[float, float],
    knee: tuple[float, float],
    ankle: tuple[float, float],
    w_hip: float = 11.0,
    w_knee: float = 8.0,
    w_ankle: float = 5.5,
) -> str:
    """Closed tapered filled 2-bone leg path with fixed M-L-L-L-L-L-Z topology."""
    hx, hy = hip
    kx, ky = knee
    ax, ay = ankle

    def perp(p0: tuple[float, float], p1: tuple[float, float]) -> tuple[float, float]:
        vx, vy = p1[0] - p0[0], p1[1] - p0[1]
        d = math.hypot(vx, vy) or 1.0
        return vy / d, -vx / d

    n1x, n1y = perp(hip, knee)
    n2x, n2y = perp(knee, ankle)
    bx, by = n1x + n2x, n1y + n2y
    bd = math.hypot(bx, by) or 1.0
    bx, by = bx / bd, by / bd

    pts = [
        (hx + w_hip * n1x, hy + w_hip * n1y),
        (kx + w_knee * bx, ky + w_knee * by),
        (ax + w_ankle * n2x, ay + w_ankle * n2y),
        (ax - w_ankle * n2x, ay - w_ankle * n2y),
        (kx - w_knee * bx, ky - w_knee * by),
        (hx - w_hip * n1x, hy - w_hip * n1y),
    ]
    head = f'M{_f(pts[0][0])} {_f(pts[0][1])}'
    rest = ' '.join(f'L{_f(x)} {_f(y)}' for x, y in pts[1:])
    return f'{head} {rest} Z'


def stroke_leg_path(
    hip: tuple[float, float],
    knee: tuple[float, float],
    ankle: tuple[float, float],
) -> str:
    """Open 2-bone stroke leg path with fixed M-L-L topology."""
    return (
        f'M{_f(hip[0])} {_f(hip[1])} '
        f'L{_f(knee[0])} {_f(knee[1])} '
        f'L{_f(ankle[0])} {_f(ankle[1])}'
    )


def pedal_pos(t: float, side: str) -> tuple[float, float]:
    """Pedal center in unicycle-local coords. Left starts at pi (left), right at 0 (right)."""
    theta = OMEGA * t + (math.pi if side == 'left' else 0.0)
    return CX + CRANK_R * math.cos(theta), CY + CRANK_R * math.sin(theta)


def wing_tip_pos(t: float, side: str, *, t_shift: float = 0.0) -> tuple[float, float]:
    """Periodic 1.0s wing tip oval scoop synchronized with 3-ball cascade catches & throws."""
    t_eff = t + t_shift
    u = ((t_eff - (0.5 if side == 'right' else 0.0)) % 1.0)
    throw_pt = LEFT_THROW if side == 'left' else RIGHT_THROW
    catch_pt = LEFT_CATCH if side == 'left' else RIGHT_CATCH

    if u < 0.65:
        # Empty return swing from throw point out to outer catch point
        s = u / 0.65
        ease = 0.5 - 0.5 * math.cos(math.pi * s)
        x = throw_pt[0] + (catch_pt[0] - throw_pt[0]) * ease
        y = throw_pt[1] + (catch_pt[1] - throw_pt[1]) * s - 22.0 * math.sin(math.pi * s)
    else:
        # Ball carry scoop from outer catch point inward to inner throw point, dipping to absorb catch
        s = (u - 0.65) / 0.35
        ease = 0.5 - 0.5 * math.cos(math.pi * s)
        x = catch_pt[0] + (throw_pt[0] - catch_pt[0]) * ease
        y = catch_pt[1] + (throw_pt[1] - catch_pt[1]) * s + 28.0 * math.sin(math.pi * s)
    return x, y


def wing_shape_path(
    shoulder: tuple[float, float],
    tip: tuple[float, float],
    side: str,
) -> str:
    """Articulated feathered wing closed path with fixed M-Q-L-Q-L-Q-Z topology."""
    sx, sy = shoulder
    tx, ty = tip
    dx, dy = tx - sx, ty - sy
    # Mid-wing elbow bends slightly upward/outward for a natural arched pelican wing
    ex = sx + 0.48 * dx
    ey = sy + 0.48 * dy - 34.0
    # Lower trailing edge feathers for broad, visible wing blade (~32px thick)
    sign = -1.0 if side == 'left' else 1.0
    tip_cup_x = tx + sign * 12.0
    tip_cup_y = ty + 14.0
    trail_mid_x = sx + 0.52 * dx - sign * 8.0
    trail_mid_y = sy + 0.52 * dy + 22.0
    root_bot_x = sx - sign * 4.0
    root_bot_y = sy + 24.0
    root_top_x = sx - sign * 4.0
    root_top_y = sy - 14.0

    return (
        f'M{_f(root_top_x)} {_f(root_top_y)} '
        f'Q{_f(ex)} {_f(ey)} {_f(tx)} {_f(ty - 8.0)} '
        f'L{_f(tip_cup_x)} {_f(tip_cup_y)} '
        f'Q{_f(trail_mid_x)} {_f(trail_mid_y)} {_f(root_bot_x)} {_f(root_bot_y)} '
        f'L{_f(root_top_x)} {_f(root_top_y)} Z'
    )


def parabolic_point(
    p0: tuple[float, float],
    p1: tuple[float, float],
    dt: float,
    flight_dur: float,
    g: float = GRAVITY,
) -> tuple[float, float]:
    """Exact constant-vx, constant-gravity parabolic point."""
    u = dt / flight_dur
    x = p0[0] + (p1[0] - p0[0]) * u
    vy0 = (p1[1] - p0[1] - 0.5 * g * flight_dur * flight_dur) / flight_dur
    y = p0[1] + vy0 * dt + 0.5 * g * dt * dt
    return x, y


def ball_pos_cascade(
    t: float,
    ball_idx: int,
    *,
    t_shift: float = 0.0,
    sway_amp: float = 0.0,
) -> tuple[float, float]:
    """Exact world-frame position of ball_idx (0=red,1=yellow,2=blue) in 3-ball cascade.

    When sway_amp != 0, unicycle sways by dx(t) = sway_amp * sin(2*pi*t/6).
    Carried balls follow the swaying wing; airborne balls fly pure constant-vx parabolas
    between exact launch and catch world coordinates!
    """
    def sway_dx(time_s: float) -> float:
        return sway_amp * math.sin(2.0 * math.pi * time_s / 6.0) if sway_amp else 0.0

    # Ball j is thrown on beats b where b % 3 == ball_idx (beat time = b * 0.5 - t_shift)
    t_eff = t + t_shift
    # Period of a single ball (L->R + R->L) is 3.0s (6 beats)
    # Find the beat index b (mod 6) that most recently launched this ball
    phase = (t_eff - ball_idx * T_BEAT) % 3.0
    # Wait: even beats launch L->R, odd beats launch R->L.
    # For ball_idx:
    #   ball 0 (red): beat 0 (0.0s) is L->R, beat 3 (1.5s) is R->L
    #   ball 1 (yellow): beat 1 (0.5s) is R->L, beat 4 (2.0s) is L->R
    #   ball 2 (blue): beat 2 (1.0s) is L->R, beat 5 (2.5s) is R->L
    half_idx = 0 if phase < 1.5 else 1
    local_t = phase - half_idx * 1.5
    beat_mod6 = (ball_idx + half_idx * 3) % 6
    src_side = 'left' if (beat_mod6 % 2 == 0) else 'right'
    dst_side = 'right' if src_side == 'left' else 'left'

    if local_t < T_FLIGHT:
        t_launch_world = t - local_t
        t_catch_world = t_launch_world + T_FLIGHT
        src_pt = LEFT_THROW if src_side == 'left' else RIGHT_THROW
        dst_pt = RIGHT_CATCH if dst_side == 'right' else LEFT_CATCH
        p0 = (src_pt[0] + sway_dx(t_launch_world), src_pt[1] + BALL_CARRY_DY)
        p1 = (dst_pt[0] + sway_dx(t_catch_world), dst_pt[1] + BALL_CARRY_DY)
        return parabolic_point(p0, p1, local_t, T_FLIGHT)
    else:
        wx, wy = wing_tip_pos(t, dst_side, t_shift=t_shift)
        return wx + sway_dx(t), wy + BALL_CARRY_DY


def _sample_times(dur: float, n_steps: int) -> list[float]:
    return [dur * i / n_steps for i in range(n_steps + 1)]


def _build_ground(
    *,
    reversed_dir: bool = False,
    plain_line: bool = False,
    sway_amp: float = 0.0,
) -> str:
    """Build textured periodic rolling ground (or single-mutation plain/reversed variant)."""
    if plain_line:
        # Plain horizontal road bar + horizontal top line with ZERO horizontal texture variation
        shapes = (
            f'<rect x="-2000" y="{_f(ROAD_Y)}" width="6000" height="{_f(900.0 - ROAD_Y)}" fill="#475569"/>'
            f'<line x1="-2000" y1="{_f(ROAD_Y)}" x2="4000" y2="{_f(ROAD_Y)}" '
            f'stroke="#1e293b" stroke-width="4"/>'
        )
    else:
        # Rich periodic tiled road markings, curb blocks, and pebbles across wide span
        elems: list[str] = [
            f'<rect x="-1800" y="{_f(ROAD_Y)}" width="5400" height="{_f(900.0 - ROAD_Y)}" fill="#475569"/>',
            f'<rect x="-1800" y="{_f(ROAD_Y)}" width="5400" height="8" fill="#334155"/>',
        ]
        start_k = -14
        end_k = 28
        for k in range(start_k, end_k):
            x0 = k * TILE_PERIOD
            # Alternating high-contrast curb segment
            elems.append(
                f'<rect x="{_f(x0)}" y="{_f(ROAD_Y)}" width="{_f(TILE_PERIOD * 0.45)}" '
                f'height="8" fill="#cbd5e1"/>'
            )
            # Crisp dashed road centerline
            elems.append(
                f'<rect x="{_f(x0 + 18.0)}" y="{_f(ROAD_Y + 42.0)}" width="56" '
                f'height="10" rx="3" fill="#f8fafc"/>'
            )
            # Distinct geometric road markers / pebbles for rich optical flow
            elems.append(
                f'<circle cx="{_f(x0 + 92.0)}" cy="{_f(ROAD_Y + 24.0)}" r="5" fill="#94a3b8"/>'
            )
            elems.append(
                f'<rect x="{_f(x0 + 62.0)}" y="{_f(ROAD_Y + 72.0)}" width="24" '
                f'height="8" rx="2" fill="#1e293b"/>'
            )
        shapes = ''.join(elems)

    if sway_amp:
        ts = _sample_times(6.0, 120)
        vals = ';'.join(
            f'{_f(sway_amp * math.sin(2.0 * math.pi * t / 6.0) - V_ROLL * t)} 0'
            for t in ts
        )
    else:
        shift = ROLL_DIST if reversed_dir else -ROLL_DIST
        vals = f'0 0;{_f(shift)} 0'

    return (
        f'<g id="ground">{shapes}'
        f'<animateTransform attributeName="transform" type="translate" dur="6s" '
        f'repeatCount="indefinite" values="{vals}"/></g>'
    )


def _build_wheel(
    *,
    symmetric_no_phase: bool = False,
    opaque_disc: bool = False,
    sway_amp: float = 0.0,
) -> str:
    """Build spoked wheel with id='rim' descendant (or symmetric/opaque-disc single mutation)."""
    rim_el = (
        f'<circle id="rim" cx="{_f(CX)}" cy="{_f(CY)}" r="{_f(WHEEL_R)}" '
        f'fill="none" stroke="#1e293b" stroke-width="14"/>'
    )
    if symmetric_no_phase:
        # Radially symmetric featureless disc + concentric hub: zero observable angular phase!
        inner = (
            f'<circle cx="{_f(CX)}" cy="{_f(CY)}" r="{_f(WHEEL_R - 7.0)}" fill="#94a3b8"/>'
            f'<circle cx="{_f(CX)}" cy="{_f(CY)}" r="16" fill="#334155"/>'
            f'{rim_el}'
        )
    else:
        parts: list[str] = []
        if opaque_disc:
            parts.append(
                f'<circle cx="{_f(CX)}" cy="{_f(CY)}" r="{_f(WHEEL_R - 5.0)}" fill="#475569"/>'
            )
        # 5 main spokes (72 deg spacing -> Nyquist 36 deg >> 12 deg/frame) + bold unique marker spoke
        spoke_color = '#e2e8f0' if opaque_disc else '#475569'
        for idx in range(5):
            ang = idx * (2.0 * math.pi / 5.0)
            sx = CX + (WHEEL_R - 8.0) * math.cos(ang)
            sy = CY + (WHEEL_R - 8.0) * math.sin(ang)
            if idx == 0:
                parts.append(
                    f'<line x1="{_f(CX)}" y1="{_f(CY)}" x2="{_f(sx)}" y2="{_f(sy)}" '
                    f'stroke="#ef4444" stroke-width="7" stroke-linecap="round"/>'
                )
                # Asymmetric yellow reflector tab on spoke 0 for unambiguous 360-deg phase
                rx = CX + (WHEEL_R - 30.0) * math.cos(ang)
                ry = CY + (WHEEL_R - 30.0) * math.sin(ang)
                parts.append(
                    f'<circle cx="{_f(rx)}" cy="{_f(ry)}" r="10" fill="#facc15" stroke="#1e293b" stroke-width="2"/>'
                )
            else:
                parts.append(
                    f'<line x1="{_f(CX)}" y1="{_f(CY)}" x2="{_f(sx)}" y2="{_f(sy)}" '
                    f'stroke="{spoke_color}" stroke-width="4" stroke-linecap="round"/>'
                )
        # Crank arms rotating with wheel (left at pi, right at 0)
        parts.append(
            f'<line x1="{_f(CX - CRANK_R)}" y1="{_f(CY)}" x2="{_f(CX + CRANK_R)}" y2="{_f(CY)}" '
            f'stroke="#1e293b" stroke-width="7" stroke-linecap="round"/>'
        )
        # Central hub
        parts.append(
            f'<circle cx="{_f(CX)}" cy="{_f(CY)}" r="15" fill="#64748b" stroke="#0f172a" stroke-width="3"/>'
        )
        parts.append(rim_el)
        inner = ''.join(parts)

    rot_anim = (
        f'<animateTransform attributeName="transform" type="rotate" dur="3s" '
        f'repeatCount="indefinite" values="0 {_f(CX)} {_f(CY)};360 {_f(CX)} {_f(CY)}"/>'
    )
    if sway_amp:
        ts = _sample_times(6.0, 120)
        sway_vals = ';'.join(
            f'{_f(sway_amp * math.sin(2.0 * math.pi * t / 6.0))} 0' for t in ts
        )
        return (
            f'<g id="wheel">'
            f'<animateTransform attributeName="transform" type="translate" dur="6s" '
            f'repeatCount="indefinite" values="{sway_vals}"/>'
            f'<g>{inner}{rot_anim}</g></g>'
        )
    return f'<g id="wheel">{inner}{rot_anim}</g>'


def _build_bill(*, camo: bool = False, stub: bool = False) -> str:
    """Build pelican long beak + deep throat pouch (or camo / stub single mutation)."""
    if stub:
        # Degenerate tiny flat stub with no lower pouch (~22x10 px, still clearly visible >180px)
        return (
            '<g id="bill">'
            '<polygon points="646,342 668,345 646,352" fill="#f59e0b" stroke="#9a3412" stroke-width="2"/>'
            '</g>'
        )
    if camo:
        # Identical geometry painted exact sky background color with no contrasting stroke -> deltaRGB == 0
        return (
            f'<g id="bill">'
            f'<path d="M645 330 L778 344 Q786 347 778 353 L648 352 Z" fill="{SKY_COLOR}"/>'
            f'<path d="M647 348 L768 351 Q738 408 668 394 Q648 384 645 366 Z" fill="{SKY_COLOR}"/>'
            f'</g>'
        )
    # Realistic pelican beak: sleek upper mandible + unmistakable deep orange throat pouch
    return (
        '<g id="bill">'
        '<path d="M647 348 L768 351 Q738 408 668 394 Q648 384 645 366 Z" '
        'fill="#ea580c" stroke="#9a3412" stroke-width="2.5" stroke-linejoin="round"/>'
        '<path d="M645 330 L778 344 Q786 347 778 353 L648 352 Z" '
        'fill="#f59e0b" stroke="#9a3412" stroke-width="2.5" stroke-linejoin="round"/>'
        '</g>'
    )


def _build_body_leaves(*, static_deco_wings: bool = False) -> str:
    """Pelican torso, S-neck, head, tail feathers, eye (leaves owned by body)."""
    deco = ''
    if static_deco_wings:
        # Decorative static stub wings painted on body (classic legacy-v1 failure style)
        deco = (
            '<path d="M546 420 Q495 405 478 442 Q508 468 552 456 Z" '
            'fill="#94a3b8" stroke="#334155" stroke-width="2.5"/>'
            '<path d="M648 420 Q696 405 712 442 Q682 468 642 456 Z" '
            'fill="#94a3b8" stroke="#334155" stroke-width="2.5"/>'
        )
    return (
        # Tail feathers
        '<path d="M525 472 L486 492 L500 510 L535 498 Z" '
        'fill="#cbd5e1" stroke="#334155" stroke-width="2.5" stroke-linejoin="round"/>'
        # Main plump pelican torso
        '<ellipse cx="598" cy="468" rx="90" ry="74" '
        'fill="#fdf6e3" stroke="#334155" stroke-width="3"/>'
        # Subtle belly shading feather arc
        '<path d="M530 492 Q598 538 662 496 Q620 514 530 492 Z" fill="#e2e8f0"/>'
        # Graceful upright neck + head (right edge at x=654 covers 8px bill root)
        '<path d="M582 412 Q584 352 606 322 Q632 300 652 328 Q660 352 648 380 Q644 405 654 428 Z" '
        'fill="#fdf6e3" stroke="#334155" stroke-width="3" stroke-linejoin="round"/>'
        # Head crest tuft
        '<path d="M604 322 Q586 308 594 328 Q580 322 592 336" '
        'fill="#fdf6e3" stroke="#334155" stroke-width="2.5" stroke-linecap="round"/>'
        # Expressive dark eye + highlight
        '<circle cx="634" cy="336" r="6" fill="#0f172a"/>'
        '<circle cx="636" cy="334" r="2" fill="#ffffff"/>'
        f'{deco}'
    )


def _build_wing(
    side: str,
    *,
    t_shift: float = 0.0,
    spline_easing: bool = False,
    detached_dot: bool = False,
) -> str:
    """Build articulated wing (or detached orbiting dot single mutation)."""
    shoulder = SHOULDER_LEFT if side == 'left' else SHOULDER_RIGHT
    wing_id = f'wing-{side}'
    fill = '#64748b' if side == 'left' else '#94a3b8'

    if detached_dot:
        # Classic legacy broken detached orbiting tip dot (unanchored to body, degenerate span)
        ts = _sample_times(1.0, 40)
        vals = ';'.join(
            f'{_f(wing_tip_pos(t, side, t_shift=t_shift)[0])} {_f(wing_tip_pos(t, side, t_shift=t_shift)[1])}'
            for t in ts
        )
        return (
            f'<circle id="{wing_id}" cx="0" cy="0" r="13" fill="{fill}" stroke="#1e293b" stroke-width="2">'
            f'<animateTransform attributeName="transform" type="translate" dur="1s" '
            f'repeatCount="indefinite" values="{vals}"/></circle>'
        )

    if spline_easing:
        # Genuine calcMode="spline" + keyTimes + keySplines on wing morph!
        # Return swing (0..0.65) uses ease-in-out cubic bezier; carry (0.65..1.0) uses fine splines locked to ball.
        kts = [0.0, 0.325, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.0]
        splines = [
            '0.42 0 0.58 1',
            '0.42 0 0.58 1',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
            '0.33 0.33 0.67 0.67',
        ]
        # Shift wing-right with begin="-0.5s" so left & right both start smoothly at u=0 in local time!
        begin_attr = ' begin="-0.5s"' if (side == 'right' and t_shift == 0.0) else ''
        d_vals: list[str] = []
        for kt in kts:
            t_local = kt + (0.5 if (side == 'right' and begin_attr) else 0.0)
            tip = wing_tip_pos(t_local, side, t_shift=t_shift)
            d_vals.append(wing_shape_path(shoulder, tip, side))
        kt_str = ';'.join(_f(k) for k in kts)
        sp_str = ';'.join(splines)
        val_str = ';'.join(d_vals)
        return (
            f'<path id="{wing_id}" d="{d_vals[0]}" fill="{fill}" stroke="#1e293b" '
            f'stroke-width="2.5" stroke-linejoin="round">'
            f'<animate attributeName="d" dur="1s"{begin_attr} repeatCount="indefinite" '
            f'calcMode="spline" keyTimes="{kt_str}" keySplines="{sp_str}" values="{val_str}"/></path>'
        )

    ts = _sample_times(1.0, 40)
    begin_attr = ' begin="-0.5s"' if (side == 'right' and t_shift == 0.0) else ''
    d_vals = []
    for t in ts:
        t_eval = t + (0.5 if (side == 'right' and begin_attr) else 0.0)
        tip = wing_tip_pos(t_eval, side, t_shift=t_shift)
        d_vals.append(wing_shape_path(shoulder, tip, side))
    return (
        f'<path id="{wing_id}" d="{d_vals[0]}" fill="{fill}" stroke="#1e293b" '
        f'stroke-width="2.5" stroke-linejoin="round">'
        f'<animate attributeName="d" dur="1s"{begin_attr} repeatCount="indefinite" '
        f'values="{";".join(d_vals)}"/></path>'
    )


def _build_pedal(side: str) -> str:
    """Sturdy horizontal pedal orbiting crank circle locked to wheel rotation."""
    ts = _sample_times(3.0, 60)
    vals = ';'.join(f'{_f(pedal_pos(t, side)[0])} {_f(pedal_pos(t, side)[1])}' for t in ts)
    fill = '#0f766e' if side == 'left' else '#0e7490'
    return (
        f'<g id="pedal-{side}">'
        f'<rect x="-17" y="-6" width="34" height="12" rx="4" fill="{fill}" stroke="#134e4a" stroke-width="2"/>'
        f'<rect x="-12" y="-3" width="24" height="3" rx="1" fill="#5eead4"/>'
        f'<animateTransform attributeName="transform" type="translate" dur="3s" '
        f'repeatCount="indefinite" values="{vals}"/></g>'
    )


def _build_foot(
    side: str,
    *,
    detached_pos: tuple[float, float] | None = None,
    hairline_bridge: bool = False,
) -> str:
    """Webbed pelican foot resting solidly on top of pedal (or detached/hairline mutation)."""
    fill = '#ea580c' if side == 'left' else '#f97316'
    # Webbed foot sits squarely overlapping top of pedal (-14..+22 in x, -12..+2 in y)
    foot_shape = (
        f'<path d="M-14 -10 L10 -10 Q24 -6 22 2 L-16 2 Q-20 -4 -14 -10 Z" '
        f'fill="{fill}" stroke="#7c2d12" stroke-width="2" stroke-linejoin="round"/>'
    )
    if detached_pos is not None:
        fx, fy = detached_pos
        bridge = ''
        if hairline_bridge:
            ts = _sample_times(3.0, 60)
            x2_vals = ';'.join(_f(pedal_pos(t, side)[0]) for t in ts)
            y2_vals = ';'.join(_f(pedal_pos(t, side)[1]) for t in ts)
            p0 = pedal_pos(0.0, side)
            bridge = (
                f'<line x1="{_f(fx)}" y1="{_f(fy + 2.0)}" x2="{_f(p0[0])}" y2="{_f(p0[1])}" '
                f'stroke="{fill}" stroke-width="1">'
                f'<animate attributeName="x2" dur="3s" repeatCount="indefinite" values="{x2_vals}"/>'
                f'<animate attributeName="y2" dur="3s" repeatCount="indefinite" values="{y2_vals}"/>'
                f'</line>'
            )
        return (
            f'<g id="foot-{side}">'
            f'<g transform="translate({_f(fx)},{_f(fy)})">{foot_shape}</g>'
            f'{bridge}</g>'
        )

    ts = _sample_times(3.0, 60)
    vals = ';'.join(f'{_f(pedal_pos(t, side)[0])} {_f(pedal_pos(t, side)[1] - 2.0)}' for t in ts)
    return (
        f'<g id="foot-{side}">{foot_shape}'
        f'<animateTransform attributeName="transform" type="translate" dur="3s" '
        f'repeatCount="indefinite" values="{vals}"/></g>'
    )


def _build_leg(
    side: str,
    *,
    hip: tuple[float, float],
    filled: bool = False,
    nested_foot_xml: str = '',
    stroke_width: float = 14.0,
    static_ankle: tuple[float, float] | None = None,
    giant_blob: bool = False,
) -> str:
    """2-bone IK leg (stroke or filled, optionally nesting foot, or giant-blob/static mutation)."""
    leg_id = f'leg-{side}'
    color = '#b45309' if side == 'left' else '#d97706'

    if giant_blob:
        # Huge static rectangle spanning hip across entire crank circle
        return (
            f'<g id="{leg_id}">'
            f'<rect x="525" y="515" width="160" height="235" rx="8" '
            f'fill="{color}" stroke="#78350f" stroke-width="3"/>'
            f'{nested_foot_xml}</g>'
        )

    if static_ankle is not None:
        knee = solve_2bone_ik(hip, static_ankle)
        d0 = stroke_leg_path(hip, knee, static_ankle)
        return (
            f'<g id="{leg_id}">'
            f'<path d="{d0}" fill="none" stroke="{color}" stroke-width="{_f(stroke_width)}" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
            f'{nested_foot_xml}</g>'
        )

    ts = _sample_times(3.0, 60)
    d_vals: list[str] = []
    for t in ts:
        px, py = pedal_pos(t, side)
        ankle = (px - 4.0, py - 8.0)
        knee = solve_2bone_ik(hip, ankle)
        d_vals.append(filled_leg_path(hip, knee, ankle) if filled else stroke_leg_path(hip, knee, ankle))

    if filled:
        path_el = (
            f'<path d="{d_vals[0]}" fill="{color}" stroke="#78350f" stroke-width="2.5" stroke-linejoin="round">'
            f'<animate attributeName="d" dur="3s" repeatCount="indefinite" values="{";".join(d_vals)}"/></path>'
        )
    else:
        path_el = (
            f'<path d="{d_vals[0]}" fill="none" stroke="{color}" stroke-width="{_f(stroke_width)}" '
            f'stroke-linecap="round" stroke-linejoin="round">'
            f'<animate attributeName="d" dur="3s" repeatCount="indefinite" values="{";".join(d_vals)}"/></path>'
        )
    return f'<g id="{leg_id}">{path_el}{nested_foot_xml}</g>'


def _build_balls(
    *,
    t_shift: float = 0.0,
    sway_amp: float = 0.0,
    serial_one_ball: bool = False,
    teleport_jump: bool = False,
) -> str:
    """Build red, yellow, blue juggling balls."""
    specs = (
        ('ball-red', 0, '#ef4444', '#991b1b'),
        ('ball-yellow', 1, '#facc15', '#a16207'),
        ('ball-blue', 2, '#2563eb', '#1e3a8a'),
    )
    out: list[str] = []

    if serial_one_ball:
        # 6 disjoint 1.0s slots (0.8s flight + 0.2s pause) so max_simultaneous_airborne == 1!
        # Schedule: (start_s, ball_idx, src_side, dst_side)
        slots = [
            (0.0, 0, 'left', 'right'),
            (1.0, 1, 'right', 'left'),
            (2.0, 2, 'left', 'right'),
            (3.0, 0, 'right', 'left'),
            (4.0, 1, 'left', 'right'),
            (5.0, 2, 'right', 'left'),
        ]
        # Initial side at t=0 before first throw: ball 0=left, ball 1=right, ball 2=left
        ts = _sample_times(6.0, 240)
        for name, b_idx, fill, stroke in specs:
            pts: list[tuple[float, float]] = []
            for t in ts:
                t_mod = t % 6.0
                active = None
                for st, bi, s_side, d_side in slots:
                    if bi == b_idx and st <= t_mod < st + 0.8:
                        active = (t_mod - st, s_side, d_side)
                        break
                if active is not None:
                    dt, s_side, d_side = active
                    p0 = wing_tip_pos(t_mod - dt, s_side)
                    p1 = wing_tip_pos(t_mod - dt + 0.8, d_side)
                    p0 = (p0[0], p0[1] + BALL_CARRY_DY)
                    p1 = (p1[0], p1[1] + BALL_CARRY_DY)
                    pts.append(parabolic_point(p0, p1, dt, 0.8, g=3100.0))
                else:
                    # Determine which side currently holds this ball
                    if b_idx == 0:
                        side = 'right' if (0.8 <= t_mod < 3.0) else 'left'
                    elif b_idx == 1:
                        side = 'left' if (1.8 <= t_mod < 4.0) else 'right'
                    else:
                        side = 'right' if (2.8 <= t_mod < 5.0) else 'left'
                    wx, wy = wing_tip_pos(t_mod, side)
                    pts.append((wx, wy + BALL_CARRY_DY))
            vals = ';'.join(f'{_f(x)} {_f(y)}' for x, y in pts)
            out.append(
                f'<circle id="{name}" cx="0" cy="0" r="{_f(BALL_R)}" fill="{fill}" '
                f'stroke="{stroke}" stroke-width="2.5">'
                f'<animateTransform attributeName="transform" type="translate" dur="6s" '
                f'repeatCount="indefinite" values="{vals}"/></circle>'
            )
        return ''.join(out)

    dur = 6.0 if (sway_amp or teleport_jump) else 3.0
    steps = 240 if dur == 6.0 else 120
    ts = _sample_times(dur, steps)

    for name, b_idx, fill, stroke in specs:
        if teleport_jump and name == 'ball-red':
            # Inject an unmistakable mid-air teleport discontinuity at t=2.075s..2.085s (+175px, +85px)
            # and snap back at t=2.250s..2.260s, while keeping t=0/6s seam 100% smooth!
            raw_times = sorted(set(ts) | {2.075, 2.085, 2.250, 2.260})
            kt_list = [t / 6.0 for t in raw_times]
            val_items: list[str] = []
            for t in raw_times:
                bx, by = ball_pos_cascade(t, b_idx, t_shift=t_shift, sway_amp=sway_amp)
                if 2.085 <= t <= 2.250:
                    bx += 175.0
                    by += 85.0
                val_items.append(f'{_f(bx)} {_f(by)}')
            kt_str = ';'.join(f'{k:.5f}'.rstrip('0').rstrip('.') or '0' for k in kt_list)
            vals = ';'.join(val_items)
            out.append(
                f'<circle id="{name}" cx="0" cy="0" r="{_f(BALL_R)}" fill="{fill}" '
                f'stroke="{stroke}" stroke-width="2.5">'
                f'<animateTransform attributeName="transform" type="translate" dur="6s" '
                f'repeatCount="indefinite" keyTimes="{kt_str}" values="{vals}"/></circle>'
            )
        else:
            vals = ';'.join(
                f'{_f(ball_pos_cascade(t, b_idx, t_shift=t_shift, sway_amp=sway_amp)[0])} '
                f'{_f(ball_pos_cascade(t, b_idx, t_shift=t_shift, sway_amp=sway_amp)[1])}'
                for t in ts
            )
            out.append(
                f'<circle id="{name}" cx="0" cy="0" r="{_f(BALL_R)}" fill="{fill}" '
                f'stroke="{stroke}" stroke-width="2.5">'
                f'<animateTransform attributeName="transform" type="translate" dur="{_f(dur)}s" '
                f'repeatCount="indefinite" values="{vals}"/></circle>'
            )
    return ''.join(out)


def _wrap_sway(inner: str, sway_amp: float) -> str:
    if not sway_amp:
        return inner
    ts = _sample_times(6.0, 120)
    vals = ';'.join(f'{_f(sway_amp * math.sin(2.0 * math.pi * t / 6.0))} 0' for t in ts)
    return (
        f'<g>{inner}'
        f'<animateTransform attributeName="transform" type="translate" dur="6s" '
        f'repeatCount="indefinite" values="{vals}"/></g>'
    )


def build_scene(
    *,
    title: str,
    filled_legs: bool = False,
    nested_roles: bool = False,
    brief_occlusion: bool = False,
    spline_easing: bool = False,
    sway_amp: float = 0.0,
    t_shift: float = 0.0,
    camo_bill: bool = False,
    stub_bill: bool = False,
    hairline_bridge: bool = False,
    giant_blob: bool = False,
    always_occluded_leg: bool = False,
    symmetric_wheel: bool = False,
    reversed_ground: bool = False,
    plain_ground: bool = False,
    serial_one_ball: bool = False,
    teleport_jump: bool = False,
    subcycle_reset_jump: bool = False,
    static_wings_dot: bool = False,
    detached_foot: bool = False,
) -> bytes:
    """Assemble a complete Layer-A-valid HTML/SVG fixture document."""
    # Decorative sky + distant clouds well clear of bill & juggling zone
    sky = (
        f'<rect x="0" y="0" width="1200" height="{_f(ROAD_Y)}" fill="{SKY_COLOR}"/>'
        '<g fill="#ffffff">'
        '<ellipse cx="140" cy="120" rx="52" ry="22"/>'
        '<ellipse cx="180" cy="112" rx="38" ry="20"/>'
        '<ellipse cx="1050" cy="145" rx="58" ry="24"/>'
        '<ellipse cx="1095" cy="138" rx="40" ry="18"/>'
        '</g>'
    )

    ground = _build_ground(
        reversed_dir=reversed_ground,
        plain_line=plain_ground,
        sway_amp=sway_amp,
    )
    wheel = _build_wheel(
        symmetric_no_phase=symmetric_wheel,
        opaque_disc=always_occluded_leg,
        sway_amp=sway_amp,
    )

    # Unicycle fork & saddle (__other__ decorative support)
    fork_back = (
        f'<g>'
        f'<line x1="{_f(CX)}" y1="538" x2="{_f(CX)}" y2="{_f(CY)}" '
        f'stroke="#334155" stroke-width="10" stroke-linecap="round"/>'
        f'<rect x="572" y="530" width="56" height="14" rx="6" fill="#78350f" stroke="#451a03" stroke-width="2"/>'
        f'</g>'
    )

    hip_l = (594.0, 520.0) if brief_occlusion else HIP_LEFT
    hip_r = (604.0, 520.0) if brief_occlusion else HIP_RIGHT

    pedal_l = _build_pedal('left')
    pedal_r = _build_pedal('right')

    detached_anchor = (545.0, 595.0)
    if hairline_bridge:
        foot_l = _build_foot('left', detached_pos=detached_anchor, hairline_bridge=True)
        leg_l = _build_leg('left', hip=hip_l, static_ankle=(detached_anchor[0] - 4.0, detached_anchor[1] - 8.0))
    elif detached_foot:
        foot_l = _build_foot('left', detached_pos=detached_anchor, hairline_bridge=False)
        leg_l = _build_leg('left', hip=hip_l, static_ankle=(detached_anchor[0] - 4.0, detached_anchor[1] - 8.0))
    elif nested_roles:
        foot_l_xml = _build_foot('left')
        leg_l = _build_leg('left', hip=hip_l, filled=filled_legs, nested_foot_xml=foot_l_xml)
        foot_l = ''
    else:
        foot_l = _build_foot('left')
        leg_l = _build_leg('left', hip=hip_l, filled=filled_legs, giant_blob=giant_blob)

    if nested_roles:
        foot_r_xml = _build_foot('right')
        leg_r = _build_leg('right', hip=hip_r, filled=filled_legs, nested_foot_xml=foot_r_xml)
        foot_r = ''
    else:
        foot_r = _build_foot('right')
        leg_r = _build_leg(
            'right',
            hip=hip_r,
            filled=filled_legs,
            stroke_width=22.0 if brief_occlusion else 14.0,
        )

    bill = _build_bill(camo=camo_bill, stub=stub_bill)
    body_leaves = _build_body_leaves(static_deco_wings=static_wings_dot)
    wing_l = _build_wing('left', t_shift=t_shift, spline_easing=spline_easing, detached_dot=static_wings_dot)
    wing_r = _build_wing('right', t_shift=t_shift, spline_easing=spline_easing, detached_dot=static_wings_dot)

    # Optional gentle spline body breathing bob for pos_spline_easing, or dur="2s" snap for neg_subcycle_reset_jump
    body_anim = ''
    if spline_easing:
        body_anim = (
            '<animateTransform attributeName="transform" type="translate" dur="1.5s" '
            'repeatCount="indefinite" calcMode="spline" keyTimes="0;0.5;1" '
            'keySplines="0.42 0 0.58 1;0.42 0 0.58 1" values="0 0;0 -6;0 0"/>'
        )
    elif subcycle_reset_jump:
        body_anim = (
            '<animateTransform attributeName="transform" type="translate" dur="2s" '
            'repeatCount="indefinite" values="-24 0;24 0"/>'
        )

    if nested_roles:
        # Nest bill, wing-left, wing-right inside body (nearest-role-ancestor ownership!)
        pelican_upper = f'<g id="body">{wing_l}{bill}{body_leaves}{wing_r}{body_anim}</g>'
    elif subcycle_reset_jump or spline_easing:
        # Move body and bill together while keeping wings anchored in body
        pelican_upper = (
            f'{wing_l}'
            f'<g>{bill}<g id="body">{body_leaves}</g>{body_anim}</g>'
            f'{wing_r}'
        )
    else:
        pelican_upper = f'{wing_l}{bill}<g id="body">{body_leaves}</g>{wing_r}'

    # Assemble unicycle + pelican layer order cleanly
    if always_occluded_leg:
        # Place leg-left completely behind opaque fairing + opaque wheel disc; wheel spokes & pedal/foot on top!
        occluder = (
            '<path d="M525 505 L715 505 L715 745 L525 745 Z" fill="#334155"/>'
        )
        rider_and_bike = (
            f'{leg_l}{occluder}{wheel}{fork_back}'
            f'{pedal_l}{foot_l}{pelican_upper}{pedal_r}{leg_r}{foot_r}'
        )
    elif giant_blob:
        # Place giant static leg-left blob behind open spoked wheel so wheel spokes stay 100% visible!
        rider_and_bike = (
            f'{leg_l}{wheel}{fork_back}'
            f'{pedal_l}{foot_l}{pelican_upper}{pedal_r}{leg_r}{foot_r}'
        )
    elif brief_occlusion:
        # Add crisp vertical front fork tube crossing briefly in front of leg-left/pedal-left,
        # and thick near leg-right crossing briefly in front of leg-left/pedal-left.
        front_fork = (
            f'<line x1="{_f(CX)}" y1="548" x2="{_f(CX)}" y2="{_f(CY)}" '
            f'stroke="#1e293b" stroke-width="14" stroke-linecap="round"/>'
        )
        rider_and_bike = (
            f'{fork_back}{wheel}{pedal_l}{leg_l}{foot_l}{front_fork}'
            f'{pelican_upper}{pedal_r}{leg_r}{foot_r}'
        )
    else:
        if sway_amp:
            # wheel already includes sway translation; wrap remaining bike & pelican parts in matching sway
            non_wheel = _wrap_sway(
                f'{fork_back}{pedal_l}{leg_l}{foot_l}{pelican_upper}{pedal_r}{leg_r}{foot_r}',
                sway_amp,
            )
            rider_and_bike = f'{wheel}{non_wheel}'
        else:
            rider_and_bike = (
                f'{fork_back}{wheel}{pedal_l}{leg_l}{foot_l}'
                f'{pelican_upper}{pedal_r}{leg_r}{foot_r}'
            )

    balls = _build_balls(
        t_shift=t_shift,
        sway_amp=sway_amp,
        serial_one_ball=serial_one_ball,
        teleport_jump=teleport_jump,
    )

    safe_title = _xml_escape(title)
    html = (
        '<!doctype html>'
        f'<html lang="en"><head><meta charset="utf-8"/><title>{safe_title}</title></head>'
        '<body style="margin:0">'
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900">'
        f'<desc>{safe_title}</desc>'
        f'{sky}{ground}{rider_and_bike}{balls}'
        '</svg></body></html>'
    )
    return html.encode('utf-8')


FIXTURES: dict[str, dict] = {
    # 6 Positive Fixtures (must pass Layer A AND all 9 Layer B gates)
    'pos_stroke_legs.html': dict(
        title='PPM v1 Positive: Stroke 2-Bone Legs',
    ),
    'pos_fill_nested_feet.html': dict(
        title='PPM v1 Positive: Filled Legs & Nested Semantic Roles',
        filled_legs=True,
        nested_roles=True,
    ),
    'pos_brief_occlusion.html': dict(
        title='PPM v1 Positive: Brief Near-Leg & Fork Occlusion',
        brief_occlusion=True,
    ),
    'pos_spline_easing.html': dict(
        title='PPM v1 Positive: SMIL Spline Easing',
        spline_easing=True,
    ),
    'pos_translating_wheel.html': dict(
        title='PPM v1 Positive: Swaying Wheel With Exact v_ground = v_center - wR',
        sway_amp=42.0,
    ),
    'pos_cross_seam_catch.html': dict(
        title='PPM v1 Positive: Ball Catch Impulse Across t=0/6s Seam',
        t_shift=1.65,
    ),

    # 13 Single-Mutation Negative Fixtures (pass Layer A, fail exact intended Layer B gate)
    'neg_same_color_camo.html': dict(
        title='PPM v1 Negative: Same-Color Camouflaged Bill',
        camo_bill=True,
    ),
    'neg_hairline_bridge.html': dict(
        title='PPM v1 Negative: Detached Foot With 1px Hairline Bridge To Pedal',
        hairline_bridge=True,
    ),
    'neg_giant_blob.html': dict(
        title='PPM v1 Negative: Giant Static Rectangle Leg Covering Crank Circle',
        giant_blob=True,
    ),
    'neg_always_occluded_leg.html': dict(
        title='PPM v1 Negative: Leg-Left Always Occluded Behind Opaque Wheel Disc',
        always_occluded_leg=True,
    ),
    'neg_symmetric_wheel_no_phase.html': dict(
        title='PPM v1 Negative: Featureless Symmetric Wheel With No Observable Phase',
        symmetric_wheel=True,
    ),
    'neg_reversed_ground.html': dict(
        title='PPM v1 Negative: Ground Scrolls Right Instead Of Left',
        reversed_ground=True,
    ),
    'neg_plain_line_ground.html': dict(
        title='PPM v1 Negative: Plain Horizontal Road With No Moving Texture',
        plain_ground=True,
    ),
    'neg_serial_one_ball.html': dict(
        title='PPM v1 Negative: Serial Single-Ball Juggling (No Multi-Ball Airborne Window)',
        serial_one_ball=True,
    ),
    'neg_teleport_jump.html': dict(
        title='PPM v1 Negative: Mid-Air Ball Teleport Discontinuity',
        teleport_jump=True,
    ),
    'neg_subcycle_reset_jump.html': dict(
        title='PPM v1 Negative: dur=2s Sub-Cycle Reset Jump At t=2s',
        subcycle_reset_jump=True,
    ),
    'neg_stub_bill.html': dict(
        title='PPM v1 Negative: Tiny Degenerate Stub Bill With No Pouch',
        stub_bill=True,
    ),
    'neg_static_wings_dot.html': dict(
        title='PPM v1 Negative: Static Wings With Detached Orbiting Tip Dots',
        static_wings_dot=True,
    ),
    'neg_detached_foot.html': dict(
        title='PPM v1 Negative: Static Detached Leg And Foot While Pedal Orbits Below',
        detached_foot=True,
    ),
}


def generate_all(out_dir: Path = OUT_DIR) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for filename, kwargs in FIXTURES.items():
        path = out_dir / filename
        path.write_bytes(build_scene(**kwargs))
        written[filename] = path
    return written


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(ROOT / 'scripts'))
    from svg_v1 import sanitize_and_preflight

    paths = generate_all()
    for name, path in paths.items():
        raw = path.read_bytes()
        res = sanitize_and_preflight(raw)
        status = 'OK' if res.ok else f'FAIL: {res.error}'
        print(
            f'{name:36s} {len(raw):6d}B  {status:4s}  '
            f'elems={res.stats.get("elements", 0):3d} '
            f'anims={res.stats.get("animations", 0):2d} '
            f'segs={res.stats.get("keyframe_segments", 0):4d} '
            f'bp={len(res.breakpoint_times_ms):2d}'
        )
        if not res.ok:
            sys.exit(1)
