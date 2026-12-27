"""PPM v1 public acceptance evaluator (Layer A preflight + Layer B Chromium motion verification).

Never executes raw contributor HTML. Layer A (`svg_v1.py`) sanitizes and
rebuilds the SVG cleanly; Layer B (`render_probe.py`) renders only the
sanitized SVG inside an isolated offline headless Chromium context.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore[assignment]

try:
    from PIL import Image, ImageFilter
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageFilter = None  # type: ignore[assignment]

from render_probe import (
    ALL_ROLES,
    BASE_TC_TIMES_MS,
    CH3_MIN_AREA_PX2,
    ISO_16_TIMES_MS,
    ISO_8_TIMES_MS,
    ROLE_TO_IDX,
    SEAM_TIMES_MS,
    UNIFORM_TIMES_MS,
    WHEEL_24_TIMES_MS,
    BrowserSession,
    BrowserUnavailableError,
    ProbeData,
    ProbeInfraError,
    check_browser_runtime,
    render_previews,
)
from svg_v1 import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    CYCLE_MS,
    PINNED_CHROMIUM_REVISION,
    PINNED_PLAYWRIGHT_VERSION,
    ROLE_IDS,
    SVG,
    PreflightResult,
    check_html,
    sanitize_and_preflight,
)

GATES: tuple[str, ...] = (
    'structure',
    'visibility',
    'bird_beak',
    'wheel_road',
    'pedals',
    'pedaling',
    'wings',
    'juggling',
    'loop',
)

GATE_LABELS: dict[str, str] = {
    'structure': '结构与安全',
    'visibility': '可见性',
    'bird_beak': '体型与喙袋',
    'wheel_road': '车轮与滚动',
    'pedals': '踏板曲柄',
    'pedaling': '腿脚蹬踏',
    'wings': '双翼摆动',
    'juggling': '三球抛接',
    'loop': '六秒循环',
}

PROFILE_KEYS: tuple[str, ...] = (
    'wing_sweep_r',
    'ball_airborne_ratio',
    'max_simultaneous_airborne',
    'mean_simultaneous_airborne',
    'velocity_smoothness_r_per_s',
    'post_catch_wing_response_r',
    'wheel_radius_px',
    'eval_ms',
)

BALL_ROLES: tuple[str, ...] = ('ball-red', 'ball-yellow', 'ball-blue')
SIDES: tuple[str, ...] = ('left', 'right')


class EvaluationResult(dict):
    """Dict-compatible evaluation result supporting both `res['field']` and `res.field`."""

    @property
    def status(self) -> str:
        return self['status']

    @property
    def exit_code(self) -> int:
        return self['exit_code']

    @property
    def checks(self) -> dict[str, str | None]:
        return self['checks']

    @property
    def profile(self) -> dict[str, float | int | None]:
        return self['profile']

    @property
    def preflight(self) -> PreflightResult:
        return self['preflight']

    @property
    def previews(self) -> dict[str, str] | None:
        return self['previews']

    @property
    def error(self) -> str | None:
        return self['error']

    @property
    def passed(self) -> bool:
        return self['status'] == 'pass' and all(v is None for v in self['checks'].values())

    def to_json_dict(self) -> dict[str, Any]:
        pf: PreflightResult = self['preflight']
        return {
            'status': self['status'],
            'exit_code': self['exit_code'],
            'checks': dict(self['checks']),
            'profile': dict(self['profile']),
            'previews': dict(self['previews']) if self['previews'] else None,
            'error': self['error'],
            'preflight': {
                'ok': pf.ok,
                'error': pf.error,
                'stats': dict(pf.stats),
                'breakpoint_count': len(pf.breakpoint_times_ms),
            },
        }


def _empty_profile(eval_ms: int | None = None) -> dict[str, float | int | None]:
    prof: dict[str, float | int | None] = {k: None for k in PROFILE_KEYS}
    prof['eval_ms'] = eval_ms
    return prof


def _wrap_pi(angle: float) -> float:
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    """Fast exact separable square dilation in numpy (<0.5ms vs 150ms in PIL MaxFilter)."""
    if radius <= 0 or not mask.any():
        return mask.copy()
    out = mask.copy()
    for _ in range(radius):
        prev = out
        out = prev.copy()
        out[1:, :] |= prev[:-1, :]
        out[:-1, :] |= prev[1:, :]
    for _ in range(radius):
        prev = out
        out = prev.copy()
        out[:, 1:] |= prev[:, :-1]
        out[:, :-1] |= prev[:, 1:]
    return out


def _erode(mask: np.ndarray, radius: int) -> np.ndarray:
    """Fast exact separable square erosion in numpy."""
    if radius <= 0 or not mask.any():
        return mask.copy()
    out = mask.copy()
    for _ in range(radius):
        prev = out
        out = np.zeros_like(prev)
        out[1:-1, :] = prev[:-2, :] & prev[1:-1, :] & prev[2:, :]
    for _ in range(radius):
        prev = out
        out = np.zeros_like(prev)
        out[:, 1:-1] = prev[:, :-2] & prev[:, 1:-1] & prev[:, 2:]
    return out


def _mask_stats(
    mask: np.ndarray,
    scale: float,
) -> tuple[float, float | None, float | None, tuple[float, float, float, float] | None]:
    """Return (area_px2, cx, cy, (xmin, ymin, xmax, ymax)) in canonical 1200x900 coordinates."""
    ys, xs = np.nonzero(mask)
    n = int(xs.size)
    if n == 0:
        return 0.0, None, None, None
    inv = 1.0 / scale
    area = float(n) * inv * inv
    cx = (float(np.mean(xs)) + 0.5) * inv
    cy = (float(np.mean(ys)) + 0.5) * inv
    bbox = (
        float(np.min(xs)) * inv,
        float(np.min(ys)) * inv,
        (float(np.max(xs)) + 1.0) * inv,
        (float(np.max(ys)) + 1.0) * inv,
    )
    return area, cx, cy, bbox


def _mask_iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = int(np.count_nonzero(a & b))
    union = int(np.count_nonzero(a | b))
    if union == 0:
        return 1.0
    return float(inter) / float(union)


def _connected_components(mask: np.ndarray) -> tuple[np.ndarray, dict[int, int]]:
    """Fast 8-connected components via horizontal run-length union-find (zero scipy)."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    if not mask.any():
        return labels, {}

    # Restrict to tight bounding box for speed.
    ys, xs = np.nonzero(mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    sub = mask[y0:y1, x0:x1]
    sh, sw = sub.shape

    parent: list[int] = [0]

    def _find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    prev_runs: list[tuple[int, int, int]] = []  # (start, end_excl, label)
    row_runs_all: list[list[tuple[int, int, int]]] = []

    for r in range(sh):
        row = sub[r]
        if not row.any():
            prev_runs = []
            row_runs_all.append([])
            continue
        padded = np.empty(sw + 2, dtype=np.int8)
        padded[0] = 0
        padded[1:-1] = row
        padded[-1] = 0
        diff = np.diff(padded)
        starts = np.nonzero(diff == 1)[0]
        ends = np.nonzero(diff == -1)[0]
        cur_runs: list[tuple[int, int, int]] = []
        p_idx = 0
        n_prev = len(prev_runs)
        for s_i, e_i in zip(starts.tolist(), ends.tolist()):
            # Advance prev_runs to first run that could 8-touch [s_i, e_i)
            while p_idx < n_prev and prev_runs[p_idx][1] < s_i:
                p_idx += 1
            lbl = 0
            q = p_idx
            while q < n_prev and prev_runs[q][0] <= e_i:
                p_lbl = _find(prev_runs[q][2])
                if lbl == 0:
                    lbl = p_lbl
                else:
                    _union(lbl, p_lbl)
                    lbl = _find(lbl)
                q += 1
            if lbl == 0:
                lbl = len(parent)
                parent.append(lbl)
            cur_runs.append((s_i, e_i, lbl))
        prev_runs = cur_runs
        row_runs_all.append(cur_runs)

    # Remap root labels to dense 1..K and write into output labels array.
    root_map: dict[int, int] = {}
    areas: dict[int, int] = {}
    next_id = 1
    for r, runs in enumerate(row_runs_all):
        for s_i, e_i, lbl in runs:
            root = _find(lbl)
            cid = root_map.get(root)
            if cid is None:
                cid = next_id
                root_map[root] = cid
                areas[cid] = 0
                next_id += 1
            labels[y0 + r, x0 + s_i : x0 + e_i] = cid
            areas[cid] += (e_i - s_i)
    return labels, areas


def _fit_circle_gn(mask: np.ndarray, scale: float) -> dict[str, float] | None:
    """Geometric Gauss-Newton circle fit on rim pixels with angular coverage & hollowness metrics."""
    ys, xs = np.nonzero(mask)
    if xs.size < 24:
        return None
    inv = 1.0 / scale
    x = (xs.astype(np.float64) + 0.5) * inv
    y = (ys.astype(np.float64) + 0.5) * inv

    # Algebraic Kasa initial guess.
    A = np.column_stack((2.0 * x, 2.0 * y, np.ones_like(x)))
    b = x * x + y * y
    try:
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy, c = float(sol[0]), float(sol[1]), float(sol[2])
    r2 = c + cx * cx + cy * cy
    if r2 <= 1.0:
        return None
    R = math.sqrt(r2)

    # 5 Gauss-Newton geometric refinement steps.
    for _ in range(5):
        dx = x - cx
        dy = y - cy
        d = np.hypot(dx, dy)
        valid = d > 1e-6
        if np.count_nonzero(valid) < 20:
            break
        dxv, dyv, dv = dx[valid], dy[valid], d[valid]
        res = dv - R
        J = np.column_stack((-dxv / dv, -dyv / dv, -np.ones_like(dv)))
        try:
            step, *_ = np.linalg.lstsq(J, -res, rcond=None)
        except np.linalg.LinAlgError:
            break
        cx += float(step[0])
        cy += float(step[1])
        R += float(step[2])
        if R <= 5.0 or not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(R)):
            return None
        if float(np.max(np.abs(step))) < 1e-3:
            break

    dx = x - cx
    dy = y - cy
    d = np.hypot(dx, dy)
    dev = np.abs(d - R)
    rms_r = float(np.sqrt(np.mean(dev * dev)))
    p95_r = float(np.percentile(dev, 95))
    inner_frac = float(np.mean(d < 0.50 * R))
    angles = np.mod(np.arctan2(dy, dx), 2.0 * math.pi)
    bins = np.floor(angles / (2.0 * math.pi) * 36.0).astype(np.int32)
    bins = np.clip(bins, 0, 35)
    ang_covered = int(np.unique(bins).size)
    return {
        'cx': cx,
        'cy': cy,
        'R': R,
        'rms_r': rms_r,
        'p95_r': p95_r,
        'inner_frac': inner_frac,
        'ang_covered': float(ang_covered),
        'ymax': float(np.max(y)),
    }


def _polar_wheel_strip(
    rgba: np.ndarray,
    cx: float,
    cy: float,
    R: float,
    scale: float,
    *,
    n_r: int = 24,
    n_theta: int = 360,
) -> np.ndarray:
    """Sample RGBA wheel interior [0.16R, 0.87R] in polar (r, theta) coordinates."""
    h, w = rgba.shape[:2]
    rs = np.linspace(0.16 * R, 0.87 * R, n_r) * scale
    thetas = np.linspace(0.0, 2.0 * math.pi, n_theta, endpoint=False)
    gx = np.rint(cx * scale + np.outer(rs, np.cos(thetas)) - 0.5).astype(np.int32)
    gy = np.rint(cy * scale + np.outer(rs, np.sin(thetas)) - 0.5).astype(np.int32)
    valid = (gx >= 0) & (gx < w) & (gy >= 0) & (gy < h)
    gx = np.clip(gx, 0, w - 1)
    gy = np.clip(gy, 0, h - 1)
    strip = rgba[gy, gx].astype(np.float64)
    strip[~valid] = 0.0
    return strip


def _wheel_angular_metrics(strip: np.ndarray) -> tuple[float, int]:
    """Return (angular_contrast_rms, rotational_symmetry_fold) for a polar RGBA wheel strip."""
    ac_strip = strip - strip.mean(axis=1, keepdims=True)
    contrast_rms = float(np.sqrt(np.mean(ac_strip * ac_strip)))
    n_theta = strip.shape[1]
    energy = float(np.sum(ac_strip * ac_strip))
    if energy < 1e-3:
        return contrast_rms, 360
    F = np.fft.rfft(ac_strip, axis=1)
    ac = np.fft.irfft(np.sum(F * np.conj(F), axis=(0, 2)), n=n_theta)
    ac = ac / max(float(ac[0]), 1e-9)
    above = ac > 0.80
    if bool(np.all(above)):
        return contrast_rms, 360
    # Count distinct circular contiguous runs above threshold (immune to flat plateaus).
    transitions = int(np.count_nonzero(above & (~np.roll(above, 1))))
    return contrast_rms, max(1, transitions)


def _wheel_delta_deg(
    strip_a: np.ndarray,
    strip_b: np.ndarray,
    *,
    max_search_deg: float | None = None,
) -> tuple[float, float, float]:
    """Signed clockwise rotation delta (deg) from strip_a to strip_b via FFT cross-correlation.

    Returns (delta_deg, peak_corr, sharpness). Positive delta_deg = clockwise in SVG (+y down).
    """
    A = strip_a - strip_a.mean(axis=1, keepdims=True)
    B = strip_b - strip_b.mean(axis=1, keepdims=True)
    denom = math.sqrt(float(np.sum(A * A) * np.sum(B * B)))
    if denom < 1e-3:
        return 0.0, 0.0, 0.0
    n_theta = A.shape[1]
    Fa = np.fft.rfft(A, axis=1)
    Fb = np.fft.rfft(B, axis=1)
    cc = np.fft.irfft(np.sum(np.conj(Fa) * Fb, axis=(0, 2)), n=n_theta) / denom

    deg_per_bin = 360.0 / float(n_theta)
    if max_search_deg is None:
        max_bins = n_theta // 2
    else:
        max_bins = max(2, min(n_theta // 2, int(math.floor(max_search_deg / deg_per_bin))))

    # Search symmetric window [-max_bins, +max_bins] around 0 shift.
    shifts = np.arange(-max_bins, max_bins + 1, dtype=np.int32)
    vals = cc[shifts % n_theta]
    best_pos = int(np.argmax(vals))
    best_shift = int(shifts[best_pos])
    peak = float(vals[best_pos])
    p25 = float(np.percentile(cc, 25))
    sharpness = peak - p25

    # Sub-bin parabolic interpolation.
    c_m = float(cc[(best_shift - 1) % n_theta])
    c_0 = float(cc[best_shift % n_theta])
    c_p = float(cc[(best_shift + 1) % n_theta])
    den = c_m - 2.0 * c_0 + c_p
    frac = 0.0
    if abs(den) > 1e-9:
        frac = max(-0.5, min(0.5, 0.5 * (c_m - c_p) / den))
    delta_deg = (float(best_shift) + frac) * deg_per_bin
    return delta_deg, peak, sharpness


def _ground_horizontal_shift(
    rgba_a: np.ndarray,
    rgba_b: np.ndarray,
    scale: float,
    *,
    max_shift_canvas_px: float = 65.0,
) -> tuple[float | None, float, float]:
    """Measure signed horizontal shift dx (canvas px, negative=leftward) of visible ground texture.

    Picks the nearest-to-zero peak among periodic aliases so repeating tiled roads never jump by L_tile.
    Returns (dx_canvas_px, peak_corr, active_tex_std).
    """
    alpha_union = (rgba_a[:, :, 3] > 0) | (rgba_b[:, :, 3] > 0)
    if not alpha_union.any():
        return None, 0.0, 0.0
    ys = np.where(alpha_union.any(axis=1))[0]
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    w = rgba_a.shape[1]
    max_s = max(6, min(w // 4, int(math.ceil(max_shift_canvas_px * scale))))
    margin = max(int(w * 0.10), max_s + 2)
    x0, x1 = margin, w - margin
    if x1 - x0 < 60:
        return None, 0.0, 0.0

    band_a = rgba_a[y0:y1, :, :].astype(np.float64)
    band_b = rgba_b[y0:y1, :, :].astype(np.float64)
    win_a = band_a[:, x0:x1, :]
    win_a_zm = win_a - win_a.mean(axis=1, keepdims=True)
    row_var = np.mean(win_a_zm * win_a_zm, axis=(1, 2))
    max_rv = float(np.max(row_var)) if row_var.size else 0.0
    if max_rv < 10.0:
        return None, 0.0, math.sqrt(max(0.0, max_rv))

    active_rows = row_var >= max(8.0, 0.12 * max_rv)
    A = win_a_zm[active_rows]
    tex_std = float(np.sqrt(np.mean(A * A)))
    if tex_std < 5.0:
        return None, 0.0, tex_std

    B_rows = band_b[active_rows]
    norm_a = float(np.sum(A * A))
    if norm_a < 1e-3:
        return None, 0.0, tex_std

    corrs = np.empty(2 * max_s + 1, dtype=np.float64)
    for idx, s in enumerate(range(-max_s, max_s + 1)):
        B_win = B_rows[:, x0 + s : x1 + s, :]
        B_zm = B_win - B_win.mean(axis=1, keepdims=True)
        denom = math.sqrt(norm_a * float(np.sum(B_zm * B_zm)))
        corrs[idx] = float(np.sum(A * B_zm)) / denom if denom > 1e-6 else 0.0

    peak_max = float(np.max(corrs))
    # Find all local maxima within 0.03 of peak_max and pick the one closest to shift 0
    # (prevents periodic repeating road tiles from aliasing by ±L_tile!).
    cand_idxs: list[int] = []
    n_c = len(corrs)
    for idx in range(n_c):
        val = float(corrs[idx])
        if val < peak_max - 0.03:
            continue
        left_ok = idx == 0 or val >= float(corrs[idx - 1])
        right_ok = idx == n_c - 1 or val >= float(corrs[idx + 1])
        if left_ok and right_ok:
            cand_idxs.append(idx)
    if cand_idxs:
        best_idx = min(cand_idxs, key=lambda idx: (abs(idx - max_s), -float(corrs[idx])))
    else:
        best_idx = int(np.argmax(corrs))

    best_s = best_idx - max_s
    peak = float(corrs[best_idx])

    frac = 0.0
    if 0 < best_idx < n_c - 1:
        cm, c0, cp = float(corrs[best_idx - 1]), float(corrs[best_idx]), float(corrs[best_idx + 1])
        den = cm - 2.0 * c0 + cp
        if abs(den) > 1e-9:
            frac = max(-0.5, min(0.5, 0.5 * (cm - cp) / den))

    dx_canvas = (float(best_s) + frac) / scale
    return dx_canvas, peak, tex_std


def _get_role_mask_at_ch1_time(probe: ProbeData, role: str, t_ms: int, ch1_idx: int) -> np.ndarray:
    """Return isolated mask if captured on demand, else Channel-1 mask for (role, t_ms)."""
    extra = probe.iso_extra.get((role, t_ms))
    if extra is not None:
        return extra
    return probe.ch1_labels[ch1_idx] == ROLE_TO_IDX[role]


def _interp_periodic(ts: list[int], vals: list[float], t_ms: float) -> float:
    """Periodic linear interpolation on [0, CYCLE_MS) for sorted timestamps `ts`."""
    n = len(ts)
    t_mod = t_ms % CYCLE_MS
    for i in range(n):
        t0 = ts[i]
        t1 = ts[(i + 1) % n]
        span = (t1 - t0) % CYCLE_MS
        if span <= 0:
            continue
        off = (t_mod - t0) % CYCLE_MS
        if off <= span:
            u = off / span
            return vals[i] * (1.0 - u) + vals[(i + 1) % n] * u
    return vals[0]


# ---------------------------------------------------------------------------
# Gate 2: Visibility (True-color independent contribution + anti-occlusion)
# ---------------------------------------------------------------------------
def _eval_visibility(probe: ProbeData) -> str | None:
    inv2 = (1.0 / probe.scale) ** 2
    n_uni = len(probe.ch1_uniform_indices)

    for role in ROLE_IDS:
        r_idx = ROLE_TO_IDX[role]
        min_area = CH3_MIN_AREA_PX2[role]

        # 1) Channel 1 visible fraction across the 60 uniform frames (allows brief occlusion).
        ch1_areas = [
            float(np.count_nonzero(probe.ch1_labels[ui] == r_idx)) * inv2
            for ui in probe.ch1_uniform_indices
        ]
        vis_frames = sum(a >= 0.45 * min_area for a in ch1_areas)
        vis_ratio = vis_frames / max(1, n_uni)
        if vis_ratio < 0.20:
            return f'{role} 在周期内可见帧占比过低（{vis_ratio * 100:.0f}%），疑似持续被遮挡或出画'
        ch1_med_area = float(np.median([a for a in ch1_areas if a > 0])) if any(a > 0 for a in ch1_areas) else 0.0

        # 2) Channel 3 true-color composite diff (kills same-color camouflage completely,
        #    checking BOTH absolute area AND fraction of unoccluded Channel-1 area!).
        recs = probe.ch3_diffs.get(role, [])
        if not recs:
            return f'{role} 缺少真彩差分可见性采样'
        diffs = sorted((float(r['diff_px2']) for r in recs), reverse=True)
        peak_diff = diffs[0]
        second_diff = diffs[1] if len(diffs) > 1 else peak_diff
        vis_contrast_ratio = peak_diff / max(ch1_med_area, 1.0)
        if peak_diff < min_area or second_diff < 0.40 * min_area or vis_contrast_ratio < 0.25:
            return (
                f'{role} 真彩画面有效可见像素不足（峰值 {peak_diff:.0f} px² / 次高 {second_diff:.0f} px²，'
                f'占轮廓 {vis_contrast_ratio * 100:.0f}%），疑似同色隐身或被遮挡'
            )

    return None


# ---------------------------------------------------------------------------
# Gate 4: Wheel & Road (Circular rim, ground contact, phase, rolling law)
# ---------------------------------------------------------------------------
def _eval_wheel_road(probe: ProbeData) -> tuple[str | None, dict[str, Any]]:
    state: dict[str, Any] = {'R': None}
    rim_masks = probe.iso_masks_24['rim']
    fits: list[dict[str, float]] = []
    valid_ts: list[int] = []

    for i, t_ms in enumerate(probe.iso_times_24_ms):
        fit = _fit_circle_gn(rim_masks[i], probe.scale)
        if fit is not None:
            fits.append(fit)
            valid_ts.append(t_ms)

    if len(fits) < max(12, int(0.80 * len(probe.iso_times_24_ms))):
        return 'rim 无法拟合稳定圆形轮廓', state

    Rs = [f['R'] for f in fits]
    R_med = float(np.median(Rs))
    state['R'] = R_med
    cxs = [f['cx'] for f in fits]
    cys = [f['cy'] for f in fits]
    state['rim_ts'] = valid_ts
    state['rim_cx'] = cxs
    state['rim_cy'] = cys
    state['rim_ymax'] = [f['ymax'] for f in fits]

    if not (38.0 <= R_med <= 270.0):
        return f'rim 拟合半径超出合理范围（R={R_med:.1f} px）', state

    r_cv = float(np.std(Rs)) / max(R_med, 1.0)
    if r_cv > 0.05:
        return f'rim 半径在周期内波动过大（CV={r_cv:.3f}）', state

    med_rms = float(np.median([f['rms_r'] for f in fits]))
    med_p95 = float(np.median([f['p95_r'] for f in fits]))
    med_cov = float(np.median([f['ang_covered'] for f in fits]))
    med_inner = float(np.median([f['inner_frac'] for f in fits]))
    if med_cov < 31.0:
        return f'rim 圆周覆盖不完整（仅覆盖 {med_cov:.0f}/36 扇区）', state
    if med_inner > 0.08:
        return 'rim 应为中空轮圈而非实心圆盘', state
    if med_rms > 0.10 * R_med or med_p95 > 0.22 * R_med:
        return f'rim 轮廓偏离圆形过大（RMS={med_rms / R_med:.2f}R）', state

    # 2) Ground horizontal span & wheel bottom touching/resting near ground.
    if not probe.ground_mask_ref:
        return '未检测到 ground 可见像素', state

    ground_gaps: list[float] = []
    ground_widths: list[float] = []
    inv = 1.0 / probe.scale
    for t_ms, gmask in probe.ground_mask_ref.items():
        ys, xs = np.nonzero(gmask)
        if xs.size < 20:
            continue
        ground_widths.append((float(xs.max() - xs.min()) + 1.0) * inv)
        cx_t = _interp_periodic(valid_ts, cxs, t_ms)
        cy_t = _interp_periodic(valid_ts, cys, t_ms)
        rim_bot = cy_t + R_med
        x_lo = max(0, int((cx_t - 0.50 * R_med) * probe.scale))
        x_hi = min(gmask.shape[1], int((cx_t + 0.50 * R_med) * probe.scale) + 1)
        band = gmask[:, x_lo:x_hi]
        if not band.any():
            ground_gaps.append(999.0)
            continue
        # Check wheel bottom rests on/near ground (no air gap below tire; tolerate roadside grass/curb behind lower tire,
        # while rejecting a ground blob that fills the upper region above wheel center).
        y_lo_band = max(0, int((rim_bot - 0.20 * R_med) * probe.scale))
        y_hi_band = min(gmask.shape[0], int((rim_bot + 0.20 * R_med) * probe.scale) + 1)
        upper_fill = float(np.mean(band[: max(1, int(cy_t * probe.scale)), :]))
        contact_band = band[y_lo_band:y_hi_band, :]
        if upper_fill > 0.75:
            ground_gaps.append(999.0)
        elif contact_band.any():
            ground_gaps.append(0.0)
        else:
            col_tops = []
            for c in range(band.shape[1]):
                col_ys = np.nonzero(band[:, c])[0]
                if col_ys.size:
                    col_tops.append((float(col_ys[0]) + 0.5) * inv)
            if not col_tops:
                ground_gaps.append(999.0)
            else:
                g_top = float(np.median(col_tops))
                ground_gaps.append(abs(g_top - rim_bot))

    if not ground_widths or float(np.median(ground_widths)) < 650.0:
        return 'ground 路面横向跨度不足', state
    if not ground_gaps or float(np.median(ground_gaps)) > max(20.0, 0.20 * R_med):
        gap_med = float(np.median(ground_gaps)) if ground_gaps else 999.0
        return f'车轮底部未贴近路面（间隙 {gap_med:.1f} px）', state

    # 3) Trackable wheel angular phase & signed clockwise velocity omega(t).
    # Build polar strips at 24 uniform timestamps.
    wheel_ts = list(WHEEL_24_TIMES_MS)
    strips: list[np.ndarray] = []
    contrasts: list[float] = []
    for t_ms in wheel_ts:
        rgba = probe.wheel_tc_frames.get(t_ms)
        if rgba is None:
            return '缺少 wheel 真彩采样帧', state
        cx_t = _interp_periodic(valid_ts, cxs, t_ms)
        cy_t = _interp_periodic(valid_ts, cys, t_ms)
        st = _polar_wheel_strip(rgba, cx_t, cy_t, R_med, probe.scale)
        strips.append(st)
        c_rms, _ = _wheel_angular_metrics(st)
        contrasts.append(c_rms)

    med_contrast = float(np.median(contrasts))
    _, sym_fold = _wheel_angular_metrics(strips[0])
    if med_contrast < 7.5 or sym_fold >= 36:
        return f'wheel 缺少可追踪的角向纹理特征（角对比度 {med_contrast:.1f}，对称折数 {sym_fold}）', state

    # Estimate angular velocity from 25ms micro-step burst pairs (unaliased up to 16 spokes!)
    # and cross-check against 24 uniform steps (dt=250ms).
    sym_period_deg = 360.0 / float(sym_fold)
    nyquist_deg = 0.48 * sym_period_deg
    dt_24 = 0.250

    step_omegas_rad: list[float] = []
    step_ts_mid: list[int] = []
    step_corrs: list[float] = []
    step_sharps: list[float] = []

    for i in range(len(wheel_ts)):
        j = (i + 1) % len(wheel_ts)
        ddeg, pk, sh = _wheel_delta_deg(strips[i], strips[j], max_search_deg=min(150.0, nyquist_deg))
        step_omegas_rad.append(math.radians(ddeg) / dt_24)
        step_ts_mid.append((wheel_ts[i] + 125) % CYCLE_MS)
        step_corrs.append(pk)
        step_sharps.append(sh)

    burst_omegas: list[tuple[int, float]] = []
    burst_corrs: list[float] = []
    burst_sharps: list[float] = []
    for t1, t2, im1, im2 in probe.wheel_burst_pairs:
        dt_b = (t2 - t1) / 1000.0
        cx1, cy1 = _interp_periodic(valid_ts, cxs, t1), _interp_periodic(valid_ts, cys, t1)
        cx2, cy2 = _interp_periodic(valid_ts, cxs, t2), _interp_periodic(valid_ts, cys, t2)
        s1 = _polar_wheel_strip(im1, cx1, cy1, R_med, probe.scale)
        s2 = _polar_wheel_strip(im2, cx2, cy2, R_med, probe.scale)
        ddeg, pk, sh = _wheel_delta_deg(s1, s2, max_search_deg=min(60.0, nyquist_deg))
        burst_corrs.append(pk)
        burst_sharps.append(sh)
        if pk >= 0.65 and sh >= 0.12:
            burst_omegas.append(((t1 + t2) // 2, math.radians(ddeg) / dt_b))

    if (
        (not burst_corrs or float(np.median(burst_corrs)) < 0.65)
        and (float(np.median(step_corrs)) < 0.65 or float(np.median(step_sharps)) < 0.14)
    ):
        return 'wheel 旋转相位相关性不足或发生混叠，无法稳定追踪转动', state

    # Prefer unaliased micro-step burst_omegas whenever dt_24 approaches/hits Nyquist or disagrees!
    med_step_deg = float(np.median([abs(math.degrees(w * dt_24)) for w in step_omegas_rad]))
    step_med_w = float(np.median(step_omegas_rad))
    burst_med_w = float(np.median([w for _, w in burst_omegas])) if burst_omegas else None
    use_burst = False
    if len(burst_omegas) >= 4 and burst_med_w is not None:
        if (
            sym_fold >= 4
            or med_step_deg > 0.50 * nyquist_deg
            or abs(burst_med_w - step_med_w) > max(0.30, 0.20 * abs(burst_med_w))
        ):
            use_burst = True
    if use_burst:
        omega_ts = [t for t, _ in burst_omegas]
        omega_vals = [w for _, w in burst_omegas]
    else:
        omega_ts = step_ts_mid
        omega_vals = step_omegas_rad

    omega_med = float(np.median(omega_vals))
    theta_total_rad = float(np.mean(omega_vals)) * (CYCLE_MS / 1000.0)
    state['omega_ts'] = omega_ts
    state['omega_rad_s'] = omega_vals
    state['omega_med'] = omega_med
    state['theta_total_rad'] = theta_total_rad
    state['sym_fold'] = sym_fold

    if omega_med <= 0.15 or theta_total_rad < math.radians(300.0):
        return (
            f'wheel 须顺时针持续完整转动（实测总转角 {math.degrees(theta_total_rad):.0f}°）',
            state,
        )

    # 4) Trackable ground texture motion v_ground(t) & signed rolling law: v_ground ≈ v_center - omega * R.
    if not probe.ground_tc_pairs:
        return '缺少 ground 真彩配对采样', state

    v_grounds: list[float] = []
    v_expecteds: list[float] = []
    rel_errs: list[float] = []
    tex_stds: list[float] = []
    g_corrs: list[float] = []
    leftward_ok = 0

    g_max_shift = 65.0
    if probe.ground_tile_period_px is not None:
        g_max_shift = max(18.0, min(65.0, 0.45 * probe.ground_tile_period_px))

    for t1, t2, im1, im2 in probe.ground_tc_pairs:
        dt_g = (t2 - t1) / 1000.0
        t_mid = 0.5 * (t1 + t2)
        dx_g, pk_g, tex_std = _ground_horizontal_shift(
            im1, im2, probe.scale, max_shift_canvas_px=g_max_shift
        )
        tex_stds.append(tex_std)
        g_corrs.append(pk_g)
        if dx_g is None or pk_g < 0.65:
            continue
        v_g = dx_g / dt_g

        # Wheel center horizontal velocity v_center(t_mid) via finite difference across [t_mid-125, t_mid+125].
        cx_a = _interp_periodic(valid_ts, cxs, t_mid - 125.0)
        cx_b = _interp_periodic(valid_ts, cxs, t_mid + 125.0)
        v_center = (cx_b - cx_a) / 0.250
        omega_t = _interp_periodic(omega_ts, omega_vals, t_mid)
        v_exp = v_center - omega_t * R_med

        v_grounds.append(v_g)
        v_expecteds.append(v_exp)
        denom = max(abs(omega_t * R_med), 40.0)
        rel_errs.append(abs(v_g - v_exp) / denom)
        if (v_g - v_center) < -15.0:
            leftward_ok += 1

    med_tex = float(np.median(tex_stds)) if tex_stds else 0.0
    if med_tex < 5.5 or len(v_grounds) < max(6, len(probe.ground_tc_pairs) // 2):
        return f'ground 缺少可观测的横向移动纹理（横向纹理对比度 {med_tex:.1f}）', state

    med_vg = float(np.median(v_grounds))
    med_vexp = float(np.median(v_expecteds))
    med_rel_err = float(np.median(rel_errs))
    state['v_ground_med'] = med_vg
    state['v_expected_med'] = med_vexp
    state['rolling_rel_err'] = med_rel_err

    if leftward_ok < 0.75 * len(v_grounds):
        return f'ground 相对车轮中心须向左滚动（实测中位速度 {med_vg:.0f} px/s，期望 {med_vexp:.0f} px/s）', state

    if med_rel_err > 0.24 or sum(e <= 0.38 for e in rel_errs) < 0.70 * len(rel_errs):
        return (
            f'地面滚动速度与车轮不匹配（实测 {med_vg:.0f} px/s，理论 v_center-ωR={med_vexp:.0f} px/s，'
            f'误差 {med_rel_err * 100:.0f}%）',
            state,
        )

    return None, state


# ---------------------------------------------------------------------------
# Gate 3: Bird & Beak (body above wheel, continuous upper bill + pouch)
# ---------------------------------------------------------------------------
def _eval_bird_beak(probe: ProbeData, wheel_state: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    R = wheel_state.get('R') or 110.0
    rim_ts = wheel_state.get('rim_ts') or [0]
    rim_cx = wheel_state.get('rim_cx') or [600.0]
    rim_cy = wheel_state.get('rim_cy') or [690.0]

    body_masks = probe.iso_masks_12['body']
    bill_masks = probe.iso_masks_12['bill']
    dil_r = max(3, int(round(0.055 * R * probe.scale)))
    inv = 1.0 / probe.scale

    body_cx_list: list[float] = []
    body_cy_list: list[float] = []
    body_ymin_list: list[float] = []
    body_ts_valid: list[int] = []

    above_ok = 0
    attach_ok = 0
    upper_ok = 0
    protrude_xs: list[float] = []
    bill_ws: list[float] = []
    bill_hs: list[float] = []
    bill_areas: list[float] = []
    pouch_max_hs: list[float] = []
    pouch_mean_hs: list[float] = []
    pouch_drops: list[float] = []

    for i, t_ms in enumerate(probe.iso_times_12_ms):
        bm = body_masks[i]
        lm = bill_masks[i]
        b_area, bcx, bcy, b_box = _mask_stats(bm, probe.scale)
        l_area, lcx, lcy, l_box = _mask_stats(lm, probe.scale)
        if b_box is None or bcx is None or bcy is None:
            continue
        body_ts_valid.append(t_ms)
        body_cx_list.append(bcx)
        body_cy_list.append(bcy)
        body_ymin_list.append(b_box[1])

        wcx = _interp_periodic(rim_ts, rim_cx, t_ms)
        wcy = _interp_periodic(rim_ts, rim_cy, t_ms)
        if (
            b_area >= 0.14 * R * R
            and bcy < wcy - 0.50 * R
            and b_box[1] < wcy - 0.90 * R
            and abs(bcx - wcx) <= 1.25 * R
        ):
            above_ok += 1

        if l_box is None or lcx is None or lcy is None:
            continue

        bill_areas.append(l_area)
        bill_w = l_box[2] - l_box[0]
        bill_h = l_box[3] - l_box[1]
        bill_ws.append(bill_w)
        bill_hs.append(bill_h)

        # Painted area-support attachment between bill and dilated body.
        contact = lm & _dilate(bm, dil_r)
        c_area, ccx, ccy, _ = _mask_stats(contact, probe.scale)
        if c_area >= max(24.0, 0.0025 * R * R) and ccx is not None and ccy is not None:
            attach_ok += 1
            b_h = max(1.0, b_box[3] - b_box[1])
            if ccy <= b_box[1] + 0.72 * b_h and lcy <= bcy + 0.25 * b_h:
                upper_ok += 1

            # Protrusion outside body horizontally to one side.
            bill_ext = lm & (~bm)
            ext_ys, ext_xs = np.nonzero(bill_ext)
            if ext_xs.size > 0:
                ex_min = float(ext_xs.min()) * inv
                ex_max = (float(ext_xs.max()) + 1.0) * inv
                right_pro = max(0.0, ex_max - ccx)
                left_pro = max(0.0, ccx - ex_min)
                protrude_xs.append(max(right_pro, left_pro))
            else:
                protrude_xs.append(0.0)

            # Column-wise vertical thickness & lower pouch drop along the beak from base to tip.
            l_ys, l_xs = np.nonzero(lm)
            facing_right = (l_box[2] - ccx) >= (ccx - l_box[0])
            x_base = int(round(ccx * probe.scale))
            x_tip = int(l_xs.max()) if facing_right else int(l_xs.min())
            span_cols = abs(x_tip - x_base)
            if span_cols >= 4:
                step = 1 if facing_right else -1
                col_cols: list[int] = []
                col_ytop: list[float] = []
                col_ybot: list[float] = []
                col_h: list[float] = []
                for col in range(x_base, x_tip + step, step):
                    if 0 <= col < lm.shape[1]:
                        cy_idx = np.nonzero(lm[:, col])[0]
                        if cy_idx.size:
                            yt = float(cy_idx.min()) * inv
                            yb = (float(cy_idx.max()) + 1.0) * inv
                            col_cols.append(col)
                            col_ytop.append(yt)
                            col_ybot.append(yb)
                            col_h.append(yb - yt)
                if len(col_h) >= 4:
                    n_c = len(col_h)
                    inner_slice = col_h[max(0, int(0.08 * n_c)) : max(2, int(0.78 * n_c))]
                    pouch_max_hs.append(max(inner_slice) if inner_slice else max(col_h))
                    pouch_mean_hs.append(float(np.mean(inner_slice)) if inner_slice else float(np.mean(col_h)))
                    # Lower pouch belly depth below upper-base -> tip chord.
                    y_upper_0 = float(np.median(col_ytop[: min(3, n_c)]))
                    y_tip_mid = 0.5 * (col_ytop[-1] + col_ybot[-1])
                    drops = []
                    for k_c, yb in enumerate(col_ybot):
                        u = k_c / max(1, n_c - 1)
                        chord_y = y_upper_0 * (1.0 - u) + y_tip_mid * u
                        drops.append(yb - chord_y)
                    pouch_drops.append(max(drops) if drops else 0.0)

    bird_state = {
        'body_ts': body_ts_valid,
        'body_cx': body_cx_list,
        'body_cy': body_cy_list,
        'body_ymin': body_ymin_list,
    }

    n_total = len(probe.iso_times_12_ms)
    if len(body_ts_valid) < max(6, int(0.75 * n_total)) or above_ok < int(0.75 * n_total):
        return 'body 未稳定位于车轮上方或尺寸过小', bird_state
    if attach_ok < int(0.75 * n_total):
        return 'bill 未与 body 保持连续贴合', bird_state
    if upper_ok < int(0.75 * n_total):
        return 'bill 未连接在 body 上部区域', bird_state

    med_pro = float(np.median(protrude_xs)) if protrude_xs else 0.0
    med_bw = float(np.median(bill_ws)) if bill_ws else 0.0
    med_bh = float(np.median(bill_hs)) if bill_hs else 0.0
    med_barea = float(np.median(bill_areas)) if bill_areas else 0.0
    med_pmax = float(np.median(pouch_max_hs)) if pouch_max_hs else 0.0
    med_pmean = float(np.median(pouch_mean_hs)) if pouch_mean_hs else 0.0
    med_pdrop = float(np.median(pouch_drops)) if pouch_drops else 0.0

    if med_pro < max(24.0, 0.24 * R) or med_bw < max(30.0, 0.28 * R):
        return f'bill 横向伸出不足（伸出 {med_pro:.1f} px，宽 {med_bw:.1f} px）', bird_state
    if (
        med_bh < max(18.0, 0.16 * R)
        or med_barea < max(360.0, 0.038 * R * R)
        or med_pmax < max(18.0, 0.16 * R)
        or med_pmean < max(10.0, 0.095 * R)
        or med_pdrop < max(15.0, 0.13 * R)
    ):
        return (
            f'bill 缺少明显的鹈鹕下喙喉囊轮廓（高 {med_bh:.1f} px，喉囊深度 {med_pdrop:.1f} px）',
            bird_state,
        )

    return None, bird_state


# ---------------------------------------------------------------------------
# Gate 5: Pedals (Crank radius, symmetry, 180 deg phase, wheel lock, revolution)
# ---------------------------------------------------------------------------
def _eval_pedals(probe: ProbeData, wheel_state: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    R = wheel_state.get('R') or 110.0
    rim_ts = wheel_state.get('rim_ts') or [0]
    rim_cx = wheel_state.get('rim_cx') or [600.0]
    rim_cy = wheel_state.get('rim_cy') or [690.0]
    theta_wheel = wheel_state.get('theta_total_rad')

    p_state: dict[str, Any] = {'centroids': {}, 'r_crank': {}}
    radii: dict[str, list[float]] = {}
    angles: dict[str, list[float]] = {}
    angle_times: dict[str, list[int]] = {}

    for side in SIDES:
        role = f'pedal-{side}'
        masks = probe.iso_masks_24[role]
        pts: list[tuple[float, float] | None] = []
        rs: list[float] = []
        phis: list[float] = []
        ts_valid: list[int] = []
        for i, t_ms in enumerate(probe.iso_times_24_ms):
            _, px, py, _ = _mask_stats(masks[i], probe.scale)
            if px is None or py is None:
                pts.append(None)
                continue
            pts.append((px, py))
            wcx = _interp_periodic(rim_ts, rim_cx, t_ms)
            wcy = _interp_periodic(rim_ts, rim_cy, t_ms)
            dx, dy = px - wcx, py - wcy
            rs.append(math.hypot(dx, dy))
            phis.append(math.atan2(dy, dx))
            ts_valid.append(t_ms)
        p_state['centroids'][side] = pts
        if len(rs) < max(12, int(0.80 * len(probe.iso_times_24_ms))):
            return f'{role} 在周期内缺失过多采样帧', p_state
        radii[side] = rs
        angles[side] = phis
        angle_times[side] = ts_valid
        r_med = float(np.median(rs))
        p_state['r_crank'][side] = r_med
        if not (0.18 * R <= r_med <= 0.85 * R):
            return f'{role} 曲柄半径超出合理范围（{r_med / R:.2f}R，要求 0.18R..0.85R）', p_state
        r_cv = float(np.std(rs)) / max(r_med, 1.0)
        if r_cv > 0.16:
            return f'{role} 曲柄轨道半径不稳定（CV={r_cv:.2f}）', p_state

    r_l, r_r = p_state['r_crank']['left'], p_state['r_crank']['right']
    if abs(r_l - r_r) / max(r_l, r_r, 1.0) > 0.20:
        return f'左右踏板曲柄半径差异过大（左 {r_l / R:.2f}R，右 {r_r / R:.2f}R）', p_state

    # Check opposing ~180 deg phase across all shared timestamps.
    phase_errs: list[float] = []
    for i in range(len(probe.iso_times_24_ms)):
        pl = p_state['centroids']['left'][i]
        pr = p_state['centroids']['right'][i]
        if pl is None or pr is None:
            continue
        t_ms = probe.iso_times_24_ms[i]
        wcx = _interp_periodic(rim_ts, rim_cx, t_ms)
        wcy = _interp_periodic(rim_ts, rim_cy, t_ms)
        phi_l = math.atan2(pl[1] - wcy, pl[0] - wcx)
        phi_r = math.atan2(pr[1] - wcy, pr[0] - wcx)
        phase_errs.append(abs(_wrap_pi(phi_l - phi_r - math.pi)))

    if not phase_errs or float(np.median(phase_errs)) > math.radians(24.0) or float(np.percentile(phase_errs, 90)) > math.radians(38.0):
        med_deg = math.degrees(float(np.median(phase_errs))) if phase_errs else 180.0
        return f'左右踏板未保持约 180° 反相（中位相位偏差 {med_deg:.1f}°）', p_state

    # Check full clockwise revolution(s) and phase lock to wheel angular rotation.
    omega_ts = wheel_state.get('omega_ts')
    omega_vals = wheel_state.get('omega_rad_s')

    for side in SIDES:
        phis = angles[side]
        unwrapped = [phis[0]]
        for k in range(1, len(phis)):
            unwrapped.append(unwrapped[-1] + _wrap_pi(phis[k] - phis[k - 1]))
        # Close loop from last sample (5750ms) back to 0ms.
        total_rad = (unwrapped[-1] - unwrapped[0]) + _wrap_pi(phis[0] - phis[-1])
        p_state[f'total_rad_{side}'] = total_rad
        if total_rad < math.radians(300.0):
            return f'pedal-{side} 未顺时针完成完整曲柄旋转（总转角 {math.degrees(total_rad):.0f}°）', p_state
        if theta_wheel is not None and theta_wheel > math.radians(180.0):
            rel_diff = abs(total_rad - theta_wheel) / max(theta_wheel, 2.0 * math.pi)
            if rel_diff > 0.18:
                return (
                    f'pedal-{side} 转速未与车轮刚性同步（踏板 {math.degrees(total_rad):.0f}°，'
                    f'车轮 {math.degrees(theta_wheel):.0f}°）',
                    p_state,
                )
        # Local angular velocity lock check if omega(t) is available.
        if omega_ts and omega_vals and len(phis) >= 2:
            ts_valid = angle_times[side]
            phase_drift = []
            wheel_cum = 0.0
            for k in range(len(phis) - 1):
                dt_ms = ts_valid[k + 1] - ts_valid[k]
                if dt_ms <= 0:
                    continue
                n_sub = max(1, int(round(dt_ms / 125.0)))
                sub_dt_ms = dt_ms / float(n_sub)
                sub_dt_s = sub_dt_ms / 1000.0
                for s_idx in range(n_sub):
                    t_mid = (ts_valid[k] + (s_idx + 0.5) * sub_dt_ms) % CYCLE_MS
                    wheel_cum += _interp_periodic(omega_ts, omega_vals, t_mid) * sub_dt_s
                phase_drift.append(_wrap_pi((unwrapped[k + 1] - unwrapped[0]) - wheel_cum))
            if phase_drift and float(np.std(phase_drift)) > math.radians(28.0):
                return f'pedal-{side} 相位与车轮存在明显滑移', p_state

    return None, p_state


# ---------------------------------------------------------------------------
# Gate 6: Pedaling (Hip anchor, ankle-foot contact, foot-pedal area support,
#         crank-orbiting leg distal end; kills hairline bridge, giant blob, detached foot)
# ---------------------------------------------------------------------------
def _eval_pedaling(
    probe: ProbeData,
    wheel_state: dict[str, Any],
    pedal_state: dict[str, Any],
) -> str | None:
    R = wheel_state.get('R') or 110.0
    rim_ts = wheel_state.get('rim_ts') or [0]
    rim_cx = wheel_state.get('rim_cx') or [600.0]
    rim_cy = wheel_state.get('rim_cy') or [690.0]
    inv = 1.0 / probe.scale
    inv2 = inv * inv
    dil_body = max(3, int(round(0.08 * R * probe.scale)))
    dil_joint = max(3, int(round(0.075 * R * probe.scale)))
    dil_pedal = max(3, int(round(0.065 * R * probe.scale)))
    body_masks_12 = probe.iso_masks_12['body']

    for side in SIDES:
        leg_role = f'leg-{side}'
        foot_role = f'foot-{side}'
        pedal_role = f'pedal-{side}'
        leg_masks = probe.iso_masks_24[leg_role]
        foot_masks = probe.iso_masks_24[foot_role]
        pedal_masks = probe.iso_masks_24[pedal_role]
        r_crank = pedal_state.get('r_crank', {}).get(side, 0.40 * R)

        hip_supports: list[float] = []
        ankle_supports: list[float] = []
        fp_supports: list[float] = []
        fp_dists: list[float] = []
        leg_areas_r2: list[float] = []
        distal_pts: list[tuple[float, float]] = []
        pedal_pts_for_distal: list[tuple[float, float]] = []
        foot_pts: list[tuple[float, float]] = []
        pedal_pts_for_foot: list[tuple[float, float]] = []

        for i in range(len(probe.iso_times_24_ms)):
            lm = leg_masks[i]
            fm = foot_masks[i]
            pm = pedal_masks[i]
            bm = body_masks_12[(i // 2) % len(body_masks_12)]

            l_area, lcx, lcy, _ = _mask_stats(lm, probe.scale)
            f_area, fcx, fcy, _ = _mask_stats(fm, probe.scale)
            _, pcx, pcy, _ = _mask_stats(pm, probe.scale)
            if l_area <= 0 or f_area <= 0 or pcx is None or pcy is None:
                hip_supports.append(0.0)
                ankle_supports.append(0.0)
                fp_supports.append(0.0)
                continue

            leg_areas_r2.append(l_area / (R * R))

            # 1) Hip anchor: leg painted area inside dilated body.
            hip_ov = lm & _dilate(bm, dil_body)
            hip_sup = (float(np.count_nonzero(hip_ov)) * inv2) / (R * R)
            hip_supports.append(hip_sup)

            # 2) Ankle connection: leg painted area inside dilated foot.
            ank_ov = lm & _dilate(fm, dil_joint)
            ank_sup = (float(np.count_nonzero(ank_ov)) * inv2) / (R * R)
            ankle_supports.append(ank_sup)

            # 3) Foot-to-pedal local-neighborhood painted area support.
            fp_ov = fm & _dilate(pm, dil_pedal)
            fp_sup = (float(np.count_nonzero(fp_ov)) * inv2) / (R * R)
            fp_supports.append(fp_sup)

            wcx = _interp_periodic(rim_ts, rim_cx, probe.iso_times_24_ms[i])
            wcy = _interp_periodic(rim_ts, rim_cy, probe.iso_times_24_ms[i])
            if fcx is not None and fcy is not None:
                fp_dists.append(math.hypot(fcx - pcx, fcy - pcy) / R)
                foot_pts.append((fcx - wcx, fcy - wcy))
                pedal_pts_for_foot.append((pcx - wcx, pcy - wcy))

            # 4) Leg distal end: furthest 15% of leg pixels from hip anchor (or top of leg).
            lys, lxs = np.nonzero(lm)
            lx_c = (lxs.astype(np.float64) + 0.5) * inv
            ly_c = (lys.astype(np.float64) + 0.5) * inv
            _, hcx, hcy, _ = _mask_stats(hip_ov, probe.scale)
            if hcx is None or hcy is None:
                top_cut = float(np.percentile(ly_c, 15))
                top_sel = ly_c <= top_cut
                hcx = float(np.mean(lx_c[top_sel]))
                hcy = float(np.mean(ly_c[top_sel]))
            dists_from_hip = np.hypot(lx_c - hcx, ly_c - hcy)
            cut85 = float(np.percentile(dists_from_hip, 85))
            far_sel = dists_from_hip >= cut85
            dcx = float(np.mean(lx_c[far_sel]))
            dcy = float(np.mean(ly_c[far_sel]))
            distal_pts.append((dcx - wcx, dcy - wcy))
            pedal_pts_for_distal.append((pcx - wcx, pcy - wcy))

        if not leg_areas_r2:
            return f'{leg_role} / {foot_role} 缺少有效渲染区域'

        # Reject giant blob covering the crank circle.
        med_leg_r2 = float(np.median(leg_areas_r2))
        if med_leg_r2 > 1.25:
            return f'{leg_role} 面积异常过大（{med_leg_r2:.2f}R²），疑似大块静态遮盖物'

        # Check hip anchor continuity.
        hip_ok_frac = sum(s >= 0.0025 for s in hip_supports) / len(hip_supports)
        if hip_ok_frac < 0.80:
            return f'{leg_role} 髋端未持续锚定在 body 附近（有效帧 {hip_ok_frac * 100:.0f}%）'

        # Check ankle-foot continuity.
        ank_ok_frac = sum(s >= 0.0025 for s in ankle_supports) / len(ankle_supports)
        if ank_ok_frac < 0.80:
            return f'{leg_role} 末端未持续连接 {foot_role}（有效帧 {ank_ok_frac * 100:.0f}%）'

        # Check foot-pedal painted area support across crank phases.
        fp_ok_frac = sum(s >= 0.0040 for s in fp_supports) / len(fp_supports)
        med_fp = float(np.median(fp_supports))
        if fp_ok_frac < 0.80 or med_fp < 0.0045:
            return (
                f'{foot_role} 与 {pedal_role} 未保持持续面积支撑接触'
                f'（中位支撑 {med_fp:.4f}R²，达标帧 {fp_ok_frac * 100:.0f}%）'
            )

        # If full-res morphological opening was triggered for thin/borderline foot contact, enforce it!
        fr_recs = probe.fullres_foot_contact.get(side)
        if fr_recs:
            opened_ok = sum(r['opened_px2'] >= max(24.0, 0.0025 * R * R) for r in fr_recs)
            if opened_ok < int(0.75 * len(fr_recs)):
                med_op = float(np.median([r['opened_px2'] for r in fr_recs]))
                return (
                    f'{foot_role} 与 {pedal_role} 接触区域过细（全分辨率开运算后仅 {med_op:.0f} px²），'
                    '疑似细线桥接作弊'
                )

        # Foot centroid must actually ride with the pedal (kills detached static foot + thin bridge!).
        if not fp_dists or float(np.median(fp_dists)) > 0.38 or float(np.percentile(fp_dists, 85)) > 0.52:
            med_d = float(np.median(fp_dists)) if fp_dists else 9.9
            return f'{foot_role} 质心未紧随 {pedal_role} 运动（中位偏离 {med_d:.2f}R）'

        if len(foot_pts) >= 12:
            fp_arr = np.array(foot_pts, dtype=np.float64)
            pp_arr = np.array(pedal_pts_for_foot, dtype=np.float64)
            foot_span = float(np.max(np.hypot(fp_arr[:, 0] - fp_arr[:, 0].mean(), fp_arr[:, 1] - fp_arr[:, 1].mean())))
            if foot_span < 0.55 * r_crank:
                return f'{foot_role} 轨道运动幅度不足（半径 {foot_span / R:.2f}R，曲柄 {r_crank / R:.2f}R）'
            # Correlation of foot displacement with pedal displacement.
            df = fp_arr - fp_arr.mean(axis=0)
            dp = pp_arr - pp_arr.mean(axis=0)
            denom = math.sqrt(float(np.sum(df * df) * np.sum(dp * dp)))
            corr_fp = float(np.sum(df * dp)) / denom if denom > 1e-6 else 0.0
            if corr_fp < 0.70:
                return f'{foot_role} 运动相位未跟随 {pedal_role}（相关系数 {corr_fp:.2f}）'

        # Reject static leg / static blob: leg mask must genuinely deform/swing across crank phases!
        n_iso = len(probe.iso_times_24_ms)
        ious = []
        for i in range(0, n_iso, 2):
            ious.append(_mask_iou(leg_masks[i], leg_masks[(i + n_iso // 2) % n_iso]))
            ious.append(_mask_iou(leg_masks[i], leg_masks[(i + n_iso // 4) % n_iso]))
        min_iou = min(ious) if ious else 1.0
        if min_iou > 0.86:
            return f'{leg_role} 像素形态基本静止（跨相位最小 IoU={min_iou:.2f}），未形成真实蹬踏摆动'

        # Leg distal end must follow crank orbit (not stay fixed like a static blob or detached leg).
        if len(distal_pts) >= 12:
            d_arr = np.array(distal_pts, dtype=np.float64)
            p_arr = np.array(pedal_pts_for_distal, dtype=np.float64)
            distal_to_pedal = np.hypot(d_arr[:, 0] - p_arr[:, 0], d_arr[:, 1] - p_arr[:, 1]) / R
            dd = d_arr - d_arr.mean(axis=0)
            dp = p_arr - p_arr.mean(axis=0)
            distal_orbit_r = float(np.percentile(np.hypot(dd[:, 0], dd[:, 1]), 90))
            denom = math.sqrt(float(np.sum(dd * dd) * np.sum(dp * dp)))
            corr_dp = float(np.sum(dd * dp)) / denom if denom > 1e-6 else 0.0
            if (
                float(np.median(distal_to_pedal)) > 0.55
                or distal_orbit_r < 0.45 * r_crank
                or corr_dp < 0.60
            ):
                return (
                    f'{leg_role} 末端未跟随曲柄轨道蹬踏（轨幅 {distal_orbit_r / R:.2f}R，'
                    f'与踏板相关性 {corr_dp:.2f}）'
                )

    return None


# ---------------------------------------------------------------------------
# Gate 7: Wings (Body-attached connected component, span, sweep, L/R regions)
# ---------------------------------------------------------------------------
def _eval_wings(
    probe: ProbeData,
    wheel_state: dict[str, Any],
    bird_state: dict[str, Any],
) -> tuple[str | None, dict[str, Any]]:
    R = wheel_state.get('R') or 110.0
    rim_ts = wheel_state.get('rim_ts') or [0]
    rim_cx = wheel_state.get('rim_cx') or [600.0]
    rim_cy = wheel_state.get('rim_cy') or [690.0]
    inv = 1.0 / probe.scale
    inv2 = inv * inv
    dil_body = max(3, int(round(0.08 * R * probe.scale)))
    body_masks_12 = probe.iso_masks_12['body']
    body_ts = bird_state.get('body_ts') or [0]
    body_cx_arr = bird_state.get('body_cx') or [600.0]
    body_cy_arr = bird_state.get('body_cy') or [420.0]

    w_state: dict[str, Any] = {
        'tips': {},
        'rel_tips': {},
        'attached_masks': {},
        'wing_sweep_r': None,
    }
    sweeps_r: list[float] = []

    for side in SIDES:
        role = f'wing-{side}'
        masks = probe.iso_masks_24[role]
        attached_ratios: list[float] = []
        shoulder_supports: list[float] = []
        spans: list[float] = []
        areas_r2: list[float] = []
        tips: list[tuple[float, float] | None] = []
        rel_tips: list[tuple[float, float]] = []
        att_masks: list[np.ndarray] = []

        for i, t_ms in enumerate(probe.iso_times_24_ms):
            wm = masks[i]
            bm = body_masks_12[(i // 2) % len(body_masks_12)]
            total_px = int(np.count_nonzero(wm))
            if total_px == 0:
                attached_ratios.append(0.0)
                shoulder_supports.append(0.0)
                tips.append(None)
                att_masks.append(wm)
                continue

            # Slight 1px closing merges single-pixel antialias gaps inside a single drawn wing,
            # while keeping detached floating dots completely separate!
            labels, comp_areas = _connected_components(wm)
            b_halo = _dilate(bm, dil_body)
            touching_ids = set(np.unique(labels[b_halo]).tolist()) - {0}
            if not touching_ids:
                attached_ratios.append(0.0)
                shoulder_supports.append(0.0)
                tips.append(None)
                att_masks.append(np.zeros_like(wm))
                continue

            att_mask = np.isin(labels, list(touching_ids))
            att_px = int(np.count_nonzero(att_mask))
            attached_ratios.append(att_px / float(total_px))
            att_masks.append(att_mask)

            sh_ov = att_mask & b_halo
            sh_sup = (float(np.count_nonzero(sh_ov)) * inv2) / (R * R)
            shoulder_supports.append(sh_sup)
            areas_r2.append((att_px * inv2) / (R * R))

            _, scx, scy, _ = _mask_stats(sh_ov, probe.scale)
            wys, wxs = np.nonzero(att_mask)
            wx_c = (wxs.astype(np.float64) + 0.5) * inv
            wy_c = (wys.astype(np.float64) + 0.5) * inv
            if scx is None or scy is None:
                scx = _interp_periodic(body_ts, body_cx_arr, t_ms)
                scy = _interp_periodic(body_ts, body_cy_arr, t_ms)
            dists = np.hypot(wx_c - scx, wy_c - scy)
            span_px = float(np.percentile(dists, 98))
            spans.append(span_px)

            cut85 = float(np.percentile(dists, 85))
            far = dists >= cut85
            tcx = float(np.mean(wx_c[far]))
            tcy = float(np.mean(wy_c[far]))
            tips.append((tcx, tcy))

            bcx = _interp_periodic(body_ts, body_cx_arr, t_ms)
            bcy = _interp_periodic(body_ts, body_cy_arr, t_ms)
            rel_tips.append((tcx - bcx, tcy - bcy))

        w_state['tips'][side] = tips
        w_state['rel_tips'][side] = rel_tips
        w_state['attached_masks'][side] = att_masks

        att_ok = sum(r >= 0.85 for r in attached_ratios) / max(1, len(attached_ratios))
        sh_ok = sum(s >= 0.0025 for s in shoulder_supports) / max(1, len(shoulder_supports))
        if att_ok < 0.80:
            med_att = float(np.median(attached_ratios)) if attached_ratios else 0.0
            return (
                f'{role} 未整体连续锚定在 body 上（连通附着率 {med_att * 100:.0f}%），'
                '禁止脱离身体的孤立翅尖圆点',
                w_state,
            )
        if sh_ok < 0.80:
            med_sh = float(np.median(shoulder_supports)) if shoulder_supports else 0.0
            return (
                f'{role} 肩部与 body 的连接支撑面积不足（中位支撑 {med_sh:.4f}R²，达标帧 {sh_ok * 100:.0f}%）',
                w_state,
            )

        med_span = float(np.median(spans)) if spans else 0.0
        med_area_r2 = float(np.median(areas_r2)) if areas_r2 else 0.0
        if med_span < max(42.0, 0.42 * R) or med_area_r2 < 0.035:
            return f'{role} 翼展或面积过小（翼展 {med_span / R:.2f}R，面积 {med_area_r2:.3f}R²）', w_state

        # Peak-to-peak sweep amplitude of body-attached distal tip relative to body!
        if len(rel_tips) < 12:
            return f'{role} 有效摆动采样不足', w_state
        rt = np.array(rel_tips, dtype=np.float64)
        # Pairwise max distance between relative distal tip positions across the cycle.
        diff = rt[:, None, :] - rt[None, :, :]
        max_sweep_px = float(np.max(np.hypot(diff[:, :, 0], diff[:, :, 1])))
        sweep_r = max_sweep_px / R
        sweeps_r.append(sweep_r)

        if sweep_r < 0.22:
            return f'{role} 翼端摆动幅度过小（{sweep_r:.2f}R < 0.22R），疑似静态翅膀', w_state

        # Also check that the body-attached wing pixels genuinely move across the cycle.
        n_iso = len(probe.iso_times_24_ms)
        ious = [_mask_iou(att_masks[i], att_masks[(i + n_iso // 4) % n_iso]) for i in range(0, n_iso, 2)]
        ious += [_mask_iou(att_masks[i], att_masks[(i + n_iso // 2) % n_iso]) for i in range(0, n_iso, 2)]
        if min(ious) > 0.90:
            return f'{role} 附着主体翼面几乎静止（最小 IoU={min(ious):.2f}）', w_state

    if len(sweeps_r) == 2:
        w_state['wing_sweep_r'] = round(0.5 * (sweeps_r[0] + sweeps_r[1]), 3)

    # Distinguishable left/right catch regions.
    l_pts = [p for p in w_state['tips']['left'] if p is not None]
    r_pts = [p for p in w_state['tips']['right'] if p is not None]
    if not l_pts or not r_pts:
        return '双翼接球区域无法定位', w_state
    lx_mean = float(np.mean([p[0] for p in l_pts]))
    rx_mean = float(np.mean([p[0] for p in r_pts]))
    if rx_mean - lx_mean < 0.55 * R:
        return f'左右翼接球区横向分离不足（右翼 {rx_mean:.0f} - 左翼 {lx_mean:.0f} = {rx_mean - lx_mean:.0f} px）', w_state

    return None, w_state


# ---------------------------------------------------------------------------
# Gate 8: Juggling (3 distinct colored balls, circular hysteretic state machine,
#         parabolic gravity arcs, sustained carry, simultaneous multi-ball window)
# ---------------------------------------------------------------------------
def _min_surface_dist_to_wing(
    ball_cx: float,
    ball_cy: float,
    ball_r: float,
    wing_mask: np.ndarray,
    scale: float,
) -> float:
    """Euclidean distance from ball surface to nearest pixel of `wing_mask` (canvas px)."""
    ys, xs = np.nonzero(wing_mask)
    if xs.size == 0:
        return 9999.0
    inv = 1.0 / scale
    wx = (xs.astype(np.float64) + 0.5) * inv
    wy = (ys.astype(np.float64) + 0.5) * inv
    d_min = float(np.min(np.hypot(wx - ball_cx, wy - ball_cy)))
    return max(0.0, d_min - ball_r)


def _eval_juggling(
    probe: ProbeData,
    wheel_state: dict[str, Any],
    bird_state: dict[str, Any],
    wing_state: dict[str, Any],
) -> tuple[str | None, dict[str, Any]]:
    R = wheel_state.get('R') or 110.0
    rim_ts = wheel_state.get('rim_ts') or [0]
    rim_cx = wheel_state.get('rim_cx') or [600.0]
    rim_cy = wheel_state.get('rim_cy') or [690.0]
    inv = 1.0 / probe.scale
    n_uni = len(probe.ch1_uniform_indices)
    dt = 0.100  # 100ms uniform step

    j_state: dict[str, Any] = {
        'ball_tracks': {},
        'ball_states': {},
        'ball_d_wing': {},
        'ball_airborne_ratio': None,
        'max_simultaneous_airborne': None,
        'mean_simultaneous_airborne': None,
        'velocity_smoothness_r_per_s': None,
        'post_catch_wing_response_r': None,
    }

    # 1) Verify 3 balls have distinct true colors matching red / yellow / blue semantics.
    # Match each base true-color timestamp to its nearest exact Ch1 uniform frame (0, 500, 1000, ...).
    ball_rgbs: dict[str, tuple[float, float, float]] = {}
    aligned_base_pairs = [
        (bi, probe.ch1_times_ms.index(t))
        for bi, t in enumerate(probe.tc_base_times_ms)
        if t in probe.ch1_times_ms
    ]
    for b_role in BALL_ROLES:
        r_idx = ROLE_TO_IDX[b_role]
        best_px = 0
        best_bi = 0
        best_ci = 0
        for bi, ci in aligned_base_pairs:
            cnt = int(np.count_nonzero(probe.ch1_labels[ci] == r_idx))
            if cnt > best_px:
                best_px = cnt
                best_bi = bi
                best_ci = ci
        if best_px < 6:
            return f'{b_role} 在真彩画面中不可见', j_state
        bmask = probe.ch1_labels[best_ci] == r_idx
        eroded = _erode(bmask, 1)
        sample_mask = eroded if np.count_nonzero(eroded) >= 4 else bmask
        pix = probe.tc_base_frames[best_bi][sample_mask].astype(np.float64)
        ball_rgbs[b_role] = (
            float(np.median(pix[:, 0])),
            float(np.median(pix[:, 1])),
            float(np.median(pix[:, 2])),
        )

    # Distinct pairwise RGB distance >= 55 + loose semantic hue checks.
    for i_a in range(3):
        for i_b in range(i_a + 1, 3):
            ca = ball_rgbs[BALL_ROLES[i_a]]
            cb = ball_rgbs[BALL_ROLES[i_b]]
            dist_rgb = math.sqrt(sum((x - y) ** 2 for x, y in zip(ca, cb)))
            if dist_rgb < 55.0:
                return f'{BALL_ROLES[i_a]} 与 {BALL_ROLES[i_b]} 颜色过于接近（ΔRGB={dist_rgb:.0f}）', j_state

    rr, rg, rb = ball_rgbs['ball-red']
    yr, yg, yb = ball_rgbs['ball-yellow']
    br, bg, bb = ball_rgbs['ball-blue']
    if not (rr > rg + 25 and rr > rb + 25 and rr >= 120):
        return f'ball-red 颜色偏离红色系（RGB={tuple(int(v) for v in ball_rgbs["ball-red"])}）', j_state
    if not (yr >= 150 and yg >= 110 and yb < yr - 35 and yb < yg - 20):
        return f'ball-yellow 颜色偏离黄色系（RGB={tuple(int(v) for v in ball_rgbs["ball-yellow"])}）', j_state
    if not (bb > br + 25 and bb >= 110):
        return f'ball-blue 颜色偏离蓝色系（RGB={tuple(int(v) for v in ball_rgbs["ball-blue"])}）', j_state

    # 2) Extract 60-frame trajectories for all 3 balls & body-attached wing masks.
    # Build body-attached wing masks at each of the 60 frames: use nearest iso_24 attached wing
    # intersected/guided by Channel 1 wing so detached dots NEVER qualify as a catching wing!
    attached_24 = wing_state.get('attached_masks', {})
    body_masks_12 = probe.iso_masks_12['body']
    dil_body = max(3, int(round(0.08 * R * probe.scale)))

    n_iso_w = len(probe.iso_times_24_ms)
    step_iso_w = CYCLE_MS / float(n_iso_w)
    n_iso_b = len(probe.iso_times_12_ms)
    step_iso_b = CYCLE_MS / float(n_iso_b)
    body_halos_b = [_dilate(body_masks_12[i], dil_body) for i in range(n_iso_b)]

    wing_masks_60: dict[str, list[np.ndarray]] = {'left': [], 'right': []}
    for ui in probe.ch1_uniform_indices:
        t_ms = probe.ch1_times_ms[ui]
        b_halo = body_halos_b[int(round(t_ms / step_iso_b)) % n_iso_b]
        idx_w = int(round(t_ms / step_iso_w)) % n_iso_w
        for side in SIDES:
            w_ch1 = probe.ch1_labels[ui] == ROLE_TO_IDX[f'wing-{side}']
            if w_ch1.any():
                # Keep only components of wing touching body (or overlapping known attached wing).
                labels, _ = _connected_components(w_ch1)
                touch = set(np.unique(labels[b_halo]).tolist()) - {0}
                if touch:
                    wing_masks_60[side].append(np.isin(labels, list(touch)))
                elif side in attached_24 and len(attached_24[side]) == n_iso_w:
                    wing_masks_60[side].append(attached_24[side][idx_w])
                else:
                    wing_masks_60[side].append(np.zeros_like(w_ch1))
            elif side in attached_24 and len(attached_24[side]) == n_iso_w:
                wing_masks_60[side].append(attached_24[side][idx_w])
            else:
                wing_masks_60[side].append(np.zeros_like(w_ch1))

    # Track ball positions & surface distances to left/right wings across the 60-frame ring.
    d_enter = max(14.0, 0.18 * R)
    d_exit = max(24.0, 0.30 * R)
    body_ts = bird_state.get('body_ts') or [0]
    body_ymin_arr = bird_state.get('body_ymin') or [340.0]
    body_cx_arr = bird_state.get('body_cx') or [600.0]
    body_cy_arr = bird_state.get('body_cy') or [420.0]
    bird_top_med = float(np.median(body_ymin_arr))

    all_non_impulse_dv_r: list[float] = []
    post_catch_responses_r: list[float] = []
    airborne_counts = np.zeros(n_uni, dtype=np.int32)
    gate_error: str | None = None

    for b_role in BALL_ROLES:
        pts: list[tuple[float, float] | None] = []
        radii: list[float] = []
        d_left = np.full(n_uni, 9999.0, dtype=np.float64)
        d_right = np.full(n_uni, 9999.0, dtype=np.float64)

        for k, ui in enumerate(probe.ch1_uniform_indices):
            t_ms = probe.ch1_times_ms[ui]
            bm = _get_role_mask_at_ch1_time(probe, b_role, t_ms, ui)
            area, cx, cy, _ = _mask_stats(bm, probe.scale)
            if cx is None or cy is None or area < 20.0:
                pts.append(None)
                continue
            r_b = math.sqrt(area / math.pi)
            pts.append((cx, cy))
            radii.append(r_b)
            d_left[k] = _min_surface_dist_to_wing(cx, cy, r_b, wing_masks_60['left'][k], probe.scale)
            d_right[k] = _min_surface_dist_to_wing(cx, cy, r_b, wing_masks_60['right'][k], probe.scale)

        j_state['ball_tracks'][b_role] = pts
        j_state['ball_d_wing'][b_role] = (d_left, d_right)

        valid_count = sum(p is not None for p in pts)
        if valid_count < int(0.90 * n_uni):
            if gate_error is None:
                gate_error = f'{b_role} 在周期内缺失过多帧（有效 {valid_count}/{n_uni}）'
            continue
        r_ball_med = float(np.median(radii))
        if not (0.05 * R <= r_ball_med <= 0.36 * R):
            if gate_error is None:
                gate_error = f'{b_role} 球体尺寸不合理（半径 {r_ball_med / R:.2f}R）'
            continue

        # Fill rare single-frame missing centroids by circular linear interpolation.
        pts_filled: list[tuple[float, float]] = []
        for k in range(n_uni):
            if pts[k] is not None:
                pts_filled.append(pts[k])  # type: ignore[arg-type]
            else:
                prev_k = next(((k - s) % n_uni for s in range(1, n_uni) if pts[(k - s) % n_uni] is not None), k)
                next_k = next(((k + s) % n_uni for s in range(1, n_uni) if pts[(k + s) % n_uni] is not None), k)
                pa, pb = pts[prev_k], pts[next_k]
                if pa is not None and pb is not None:
                    pts_filled.append((0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1])))
                else:
                    pts_filled.append((600.0, 400.0))
        j_state['ball_tracks'][b_role] = pts_filled

        # Hysteretic circular state machine: left_carry / right_carry / airborne.
        # Initialize state at a frame clearly airborne or clearly in carry.
        init_k = int(np.argmax(np.minimum(d_left, d_right)))
        cur = 'airborne'
        if min(d_left[init_k], d_right[init_k]) <= d_enter:
            cur = 'left_carry' if d_left[init_k] <= d_right[init_k] else 'right_carry'

        states = ['airborne'] * n_uni
        for pass_idx in range(2):
            for step in range(n_uni):
                k = (init_k + step) % n_uni
                dl, dr = float(d_left[k]), float(d_right[k])
                if cur == 'airborne':
                    if dl <= d_enter and dl <= dr:
                        cur = 'left_carry'
                    elif dr <= d_enter and dr < dl:
                        cur = 'right_carry'
                elif cur == 'left_carry':
                    if dr <= d_enter and dr < dl - 6.0:
                        cur = 'right_carry'
                    elif dl > d_exit:
                        cur = 'airborne'
                else:  # right_carry
                    if dl <= d_enter and dl < dr - 6.0:
                        cur = 'left_carry'
                    elif dr > d_exit:
                        cur = 'airborne'
                if pass_idx == 1:
                    states[k] = cur

        # Suppress isolated 1-frame state flicker when flanked by identical states.
        cleaned = list(states)
        for k in range(n_uni):
            prev_s = states[(k - 1) % n_uni]
            next_s = states[(k + 1) % n_uni]
            if states[k] != prev_s and prev_s == next_s:
                cleaned[k] = prev_s
        states = cleaned
        j_state['ball_states'][b_role] = states

        for k, st in enumerate(states):
            if st == 'airborne':
                airborne_counts[k] += 1

        # Compute continuous non-impulse airborne velocity jumps for telemetry.
        for k in range(n_uni):
            k_prev = (k - 1) % n_uni
            k_next = (k + 1) % n_uni
            if states[k_prev] == 'airborne' and states[k] == 'airborne' and states[k_next] == 'airborne':
                p0, p1, p2 = pts_filled[k_prev], pts_filled[k], pts_filled[k_next]
                vel_a = ((p1[0] - p0[0]) / dt, (p1[1] - p0[1]) / dt)
                vel_b = ((p2[0] - p1[0]) / dt, (p2[1] - p1[1]) / dt)
                dv = math.hypot(vel_b[0] - vel_a[0], vel_b[1] - vel_a[1])
                all_non_impulse_dv_r.append(dv / R)

        # Segment circular ring into contiguous state runs.
        if len(set(states)) == 1:
            if gate_error is None:
                gate_error = f'{b_role} 未发生抛接状态切换（始终为 {states[0]}）'
            continue

        # Find first transition index so runs don't split across index 0.
        first_change = next(k for k in range(n_uni) if states[k] != states[(k - 1) % n_uni])
        runs: list[tuple[str, list[int]]] = []
        cur_s = states[first_change]
        cur_idxs = [first_change]
        for step in range(1, n_uni):
            k = (first_change + step) % n_uni
            if states[k] == cur_s:
                cur_idxs.append(k)
            else:
                runs.append((cur_s, cur_idxs))
                cur_s = states[k]
                cur_idxs = [k]
        runs.append((cur_s, cur_idxs))

        lr_valid = 0
        rl_valid = 0
        l_carry_sustained = 0
        r_carry_sustained = 0
        arc_fail_reason: str | None = None

        n_runs = len(runs)
        for ri, (st, idxs) in enumerate(runs):
            if st in ('left_carry', 'right_carry'):
                side = 'left' if st == 'left_carry' else 'right'
                d_arr = d_left if side == 'left' else d_right
                med_d = float(np.median([d_arr[k] for k in idxs]))
                if len(idxs) >= 2 and med_d <= d_exit:
                    # Verify carry co-motion: ball doesn't fly wildly across a stationary wing.
                    w_tips = wing_state.get('tips', {}).get(side, [])
                    if len(idxs) >= 2 and w_tips:
                        k_start, k_end = idxs[0], idxs[-1]
                        t0_ms, t1_ms = k_start * 100, k_end * 100
                        wt0 = w_tips[int(round(t0_ms / step_iso_w)) % n_iso_w]
                        wt1 = w_tips[int(round(t1_ms / step_iso_w)) % n_iso_w]
                        if wt0 is not None and wt1 is not None:
                            # Record post-catch wing response relative to body for telemetry!
                            b0x = _interp_periodic(body_ts, body_cx_arr, t0_ms)
                            b0y = _interp_periodic(body_ts, body_cy_arr, t0_ms)
                            b1x = _interp_periodic(body_ts, body_cx_arr, t1_ms)
                            b1y = _interp_periodic(body_ts, body_cy_arr, t1_ms)
                            resp = math.hypot((wt1[0] - b1x) - (wt0[0] - b0x), (wt1[1] - b1y) - (wt0[1] - b0y))
                            post_catch_responses_r.append(resp / R)
                    if side == 'left':
                        l_carry_sustained += 1
                    else:
                        r_carry_sustained += 1
            elif st == 'airborne':
                prev_st, prev_idxs = runs[(ri - 1) % n_runs]
                next_st, next_idxs = runs[(ri + 1) % n_runs]
                if not (
                    (prev_st == 'left_carry' and next_st == 'right_carry')
                    or (prev_st == 'right_carry' and next_st == 'left_carry')
                ):
                    continue
                if len(idxs) < 4:
                    arc_fail_reason = f'{b_role} 腾空弧线时间过短（仅 {len(idxs) * dt:.1f}s）'
                    continue

                # Include boundary launch/catch points for span & apex; fit parabola on airborne frames.
                k_launch = prev_idxs[-1]
                k_catch = next_idxs[0]
                p_launch = pts_filled[k_launch]
                p_catch = pts_filled[k_catch]
                arc_pts = [pts_filled[k] for k in idxs]
                xs_a = np.array([p[0] for p in arc_pts], dtype=np.float64)
                ys_a = np.array([p[1] for p in arc_pts], dtype=np.float64)
                ts_a = np.arange(len(idxs), dtype=np.float64) * dt

                # Horizontal span & correct transfer direction.
                dx_span = p_catch[0] - p_launch[0]
                if prev_st == 'left_carry' and dx_span < 0.60 * R:
                    arc_fail_reason = f'{b_role} 左→右抛投水平跨度不足（{dx_span / R:.2f}R）'
                    continue
                if prev_st == 'right_carry' and -dx_span < 0.60 * R:
                    arc_fail_reason = f'{b_role} 右→左抛投水平跨度不足（{-dx_span / R:.2f}R）'
                    continue

                # Upward apex above both launch/catch AND bird top.
                y_apex = float(np.min(ys_a))
                y_ref = min(p_launch[1], p_catch[1])
                if y_ref - y_apex < 0.40 * R:
                    arc_fail_reason = f'{b_role} 抛投弧高不足（相对起抛点仅抬升 {(y_ref - y_apex) / R:.2f}R）'
                    continue
                if y_apex > bird_top_med + 0.10 * R:
                    arc_fail_reason = f'{b_role} 抛投顶点未越过鹈鹕头顶（y_apex={y_apex:.0f}，头顶={bird_top_med:.0f}）'
                    continue

                # Parabolic gravity fit (trim 1 boundary frame if >= 6 airborne frames to ignore release blend).
                if len(idxs) >= 6:
                    t_fit, x_fit, y_fit = ts_a[1:-1], xs_a[1:-1], ys_a[1:-1]
                else:
                    t_fit, x_fit, y_fit = ts_a, xs_a, ys_a
                t_c = t_fit - t_fit.mean()
                # Linear fit for x(t) = ax + vx * t
                cx_poly = np.polyfit(t_c, x_fit, 1)
                vx_fit = float(cx_poly[0])
                x_pred = np.polyval(cx_poly, t_c)
                rms_x = float(np.sqrt(np.mean((x_fit - x_pred) ** 2)))

                # Quadratic fit for y(t) = 0.5*g*t^2 + vy*t + ay
                cy_poly = np.polyfit(t_c, y_fit, 2)
                g_fit = 2.0 * float(cy_poly[0])  # +y down => downward gravity has g_fit > 0
                y_pred = np.polyval(cy_poly, t_c)
                rms_y = float(np.sqrt(np.mean((y_fit - y_pred) ** 2)))

                # Check vx direction consistency & near-constant horizontal speed.
                expected_sign = 1.0 if prev_st == 'left_carry' else -1.0
                if vx_fit * expected_sign <= 0.30 * R:
                    arc_fail_reason = f'{b_role} 空中水平速度方向异常（vx={vx_fit / R:.2f}R/s）'
                    continue
                if g_fit < 1.2 * R:
                    arc_fail_reason = f'{b_role} 空中轨迹缺少向下重力加速度（g={g_fit / R:.2f}R/s²）'
                    continue
                if rms_y / R > 0.14 or rms_x / max(abs(dx_span), R) > 0.14:
                    arc_fail_reason = (
                        f'{b_role} 空中轨迹偏离重力抛物线（残差 x={rms_x / R:.2f}R, y={rms_y / R:.2f}R）'
                    )
                    continue

                if prev_st == 'left_carry':
                    lr_valid += 1
                else:
                    rl_valid += 1

        if gate_error is None:
            if lr_valid < 1 or rl_valid < 1:
                gate_error = (
                    arc_fail_reason
                    or f'{b_role} 未完成完整双侧抛接循环（L→R {lr_valid} 次，R→L {rl_valid} 次）'
                )
            elif l_carry_sustained < 1 or r_carry_sustained < 1:
                gate_error = f'{b_role} 在双翼缺少持续携球共动过程'

    # Populate continuous juggling telemetry (always computed if tracks exist).
    if len(j_state['ball_states']) == 3:
        j_state['ball_airborne_ratio'] = round(float(np.mean(airborne_counts)) / 3.0, 3)
        j_state['max_simultaneous_airborne'] = int(np.max(airborne_counts))
        j_state['mean_simultaneous_airborne'] = round(float(np.mean(airborne_counts)), 3)
    if all_non_impulse_dv_r:
        j_state['velocity_smoothness_r_per_s'] = round(float(np.median(all_non_impulse_dv_r)), 3)
    if post_catch_responses_r:
        j_state['post_catch_wing_response_r'] = round(float(np.mean(post_catch_responses_r)), 3)

    if gate_error is not None:
        return gate_error, j_state

    # Multi-ball simultaneous airborne window (kills serial 1-ball fake juggling!).
    max_sim = int(np.max(airborne_counts))
    multi_frac = float(np.mean(airborne_counts >= 2))
    if max_sim < 2 or multi_frac < 0.22:
        return (
            f'缺少多球同时腾空窗口（最大同时腾空 {max_sim} 球，>=2 球占比 {multi_frac * 100:.0f}%），'
            '禁止单球轮流串行抛接',
            j_state,
        )

    return None, j_state


# ---------------------------------------------------------------------------
# Gate 9: Loop (6s seam visual & kinematic continuity + no mid/sub-cycle teleports)
# ---------------------------------------------------------------------------
def _eval_loop(
    probe: ProbeData,
    wheel_state: dict[str, Any],
    jug_state: dict[str, Any],
) -> str | None:
    R = wheel_state.get('R') or 110.0
    non_ground_roles = [r for r in ROLE_IDS if r != 'ground']
    time_to_idx = {t: i for i, t in enumerate(probe.ch1_times_ms)}

    def _role_centroid_and_mask(role: str, t_ms: int) -> tuple[tuple[float, float] | None, np.ndarray]:
        ci = time_to_idx[t_ms]
        mask = _get_role_mask_at_ch1_time(probe, role, t_ms, ci)
        area, cx, cy, _ = _mask_stats(mask, probe.scale)
        if cx is None or cy is None or area < 12.0:
            return None, mask
        return (cx, cy), mask

    # 1) 6s Seam Visual Continuity (t = 5ms vs t = 5995ms, dt = 10ms).
    if 5 in probe.tc_seam_frames and 5995 in probe.tc_seam_frames:
        diff = probe.tc_seam_frames[5].astype(np.int32) - probe.tc_seam_frames[5995].astype(np.int32)
        l2 = np.sqrt(np.sum(diff * diff, axis=2))
        diff_frac = float(np.mean(l2 > 38.0))
        if diff_frac > 0.055:
            return f'6 秒首尾接缝画面存在明显跳变（差异像素占比 {diff_frac * 100:.1f}%）'

    # 2) Ground texture visual continuity across the 6s seam (allowing periodic tiled wrap!).
    if probe.ground_seam_pair is not None:
        g_a, g_b = probe.ground_seam_pair  # (t=5ms, t=5995ms)
        # Shift from 5995ms -> 5ms (dt = +10ms) should match smooth rolling without snapback.
        dx_seam, pk_seam, tex_seam = _ground_horizontal_shift(g_b, g_a, probe.scale, max_shift_canvas_px=45.0)
        v_g_med = wheel_state.get('v_ground_med')
        if tex_seam >= 5.5:
            if dx_seam is None or pk_seam < 0.65:
                return f'ground 在 6 秒接缝处发生纹理断层跳变（相关性 {pk_seam:.2f}）'
            if v_g_med is not None:
                expected_dx = v_g_med * 0.010
                if abs(dx_seam - expected_dx) > max(16.0, 0.16 * R):
                    return f'ground 在 6 秒接缝处位移不连续（跳变 {dx_seam:.1f} px）'

    # 3) Wheel angular phase continuity across the 6s seam (5995ms -> 5ms) when wheel has trackable phase.
    if (
        5 in probe.wheel_tc_frames
        and 5995 in probe.wheel_tc_frames
        and wheel_state.get('rim_ts')
        and wheel_state.get('sym_fold', 360) < 36
    ):
        rim_ts = wheel_state['rim_ts']
        rim_cx = wheel_state['rim_cx']
        rim_cy = wheel_state['rim_cy']
        s_prev = _polar_wheel_strip(
            probe.wheel_tc_frames[5995],
            _interp_periodic(rim_ts, rim_cx, 5995),
            _interp_periodic(rim_ts, rim_cy, 5995),
            R,
            probe.scale,
        )
        s_next = _polar_wheel_strip(
            probe.wheel_tc_frames[5],
            _interp_periodic(rim_ts, rim_cx, 5),
            _interp_periodic(rim_ts, rim_cy, 5),
            R,
            probe.scale,
        )
        sym_fold = wheel_state.get('sym_fold', 1)
        ddeg_s, pk_s, _ = _wheel_delta_deg(s_prev, s_next, max_search_deg=min(60.0, 170.0 / max(1, sym_fold)))
        omega_med = wheel_state.get('omega_med', 0.0)
        exp_deg = math.degrees(omega_med * 0.010)
        if pk_s < 0.65 or abs(ddeg_s - exp_deg) > 14.0:
            return f'wheel 在 6 秒接缝处相位不连续（跳变 {ddeg_s:.1f}°，期望 {exp_deg:.1f}°）'

    # 4) Seam position & one-sided velocity continuity for all 15 non-ground roles.
    for role in non_ground_roles:
        p_005, m_005 = _role_centroid_and_mask(role, 5)
        p_5995, m_5995 = _role_centroid_and_mask(role, 5995)
        if p_005 is None or p_5995 is None:
            continue
        dp_seam = math.hypot(p_005[0] - p_5995[0], p_005[1] - p_5995[1])
        if dp_seam > max(20.0, 0.20 * R):
            return f'{role} 在 6 秒首尾接缝发生位置跳变（{dp_seam:.1f} px）'

        # One-sided velocity continuity across seam (exempt balls inside legitimate catch/throw impulse!).
        if role in BALL_ROLES:
            p_020, _ = _role_centroid_and_mask(role, 20)
            p_5980, _ = _role_centroid_and_mask(role, 5980)
            if p_020 is not None and p_5980 is not None:
                d_wings = jug_state.get('ball_d_wing', {}).get(role)
                near_wing_at_seam = False
                if d_wings is not None:
                    dl, dr = d_wings
                    # Check t=0ms (idx 0) and t=5900ms (idx 59) for cross-seam catch impulse!
                    if min(dl[0], dr[0], dl[-1], dr[-1]) <= max(36.0, 0.40 * R):
                        near_wing_at_seam = True
                if not near_wing_at_seam:
                    v_minus = ((p_5995[0] - p_5980[0]) / 0.015, (p_5995[1] - p_5980[1]) / 0.015)
                    v_plus = ((p_020[0] - p_005[0]) / 0.015, (p_020[1] - p_005[1]) / 0.015)
                    dv_seam = math.hypot(v_plus[0] - v_minus[0], v_plus[1] - v_minus[1])
                    if dv_seam > max(320.0, 3.2 * R):
                        return f'{role} 在 6 秒接缝处空中速度不连续（速度跳变 {dv_seam / R:.1f}R/s）'

    # 5) Sub-cycle reset & SMIL breakpoint discontinuity detector (kills neg_subcycle_reset_jump!).
    for ta, tb in probe.breakpoint_pairs_ms:
        if ta not in time_to_idx or tb not in time_to_idx:
            continue
        dt_bp = max(0.001, (tb - ta) / 1000.0)
        # Visual check on true-color reset frames if captured.
        if ta in probe.tc_reset_frames and tb in probe.tc_reset_frames:
            diff = probe.tc_reset_frames[tb].astype(np.int32) - probe.tc_reset_frames[ta].astype(np.int32)
            l2 = np.sqrt(np.sum(diff * diff, axis=2))
            if float(np.mean(l2 > 38.0)) > 0.055:
                return f'在 t={(ta + tb) / 2000.0:.2f}s 子周期复位点出现明显画面瞬移跳变'
        # Wheel phase check at reset points (only when wheel has observable angular phase).
        if (
            ta in probe.wheel_tc_frames
            and tb in probe.wheel_tc_frames
            and wheel_state.get('rim_ts')
            and wheel_state.get('sym_fold', 360) < 36
        ):
            rim_ts = wheel_state['rim_ts']
            rim_cx = wheel_state['rim_cx']
            rim_cy = wheel_state['rim_cy']
            sa = _polar_wheel_strip(
                probe.wheel_tc_frames[ta],
                _interp_periodic(rim_ts, rim_cx, ta),
                _interp_periodic(rim_ts, rim_cy, ta),
                R,
                probe.scale,
            )
            sb = _polar_wheel_strip(
                probe.wheel_tc_frames[tb],
                _interp_periodic(rim_ts, rim_cx, tb),
                _interp_periodic(rim_ts, rim_cy, tb),
                R,
                probe.scale,
            )
            sym_fold = wheel_state.get('sym_fold', 1)
            ddeg_r, pk_r, _ = _wheel_delta_deg(sa, sb, max_search_deg=min(60.0, 170.0 / max(1, sym_fold)))
            exp_deg = math.degrees(wheel_state.get('omega_med', 0.0) * dt_bp)
            if pk_r < 0.60 or abs(ddeg_r - exp_deg) > 16.0:
                return f'wheel 在 t={(ta + tb) / 2000.0:.2f}s 断点处发生相位瞬移跳变（{ddeg_r:.1f}°）'
        # Per-role centroid jump across <=25ms breakpoint bracket.
        for role in non_ground_roles:
            pa, ma = _role_centroid_and_mask(role, ta)
            pb, mb = _role_centroid_and_mask(role, tb)
            if pa is None or pb is None:
                continue
            dp = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            if dp > max(24.0, 0.24 * R):
                return f'{role} 在 t={(ta + tb) / 2000.0:.2f}s 子周期断点处发生瞬移跳变（{dp:.1f} px）'

    # Ground texture continuity across sub-cycle reset pairs.
    for ta, tb, ga, gb in probe.ground_reset_pairs:
        dx_r, pk_r, tex_r = _ground_horizontal_shift(ga, gb, probe.scale, max_shift_canvas_px=45.0)
        if tex_r >= 5.5:
            if dx_r is None or pk_r < 0.60:
                return f'ground 在 t={(ta + tb) / 2000.0:.2f}s 子周期复位处发生纹理跳变'
            v_g_med = wheel_state.get('v_ground_med')
            if v_g_med is not None:
                exp_dx = v_g_med * ((tb - ta) / 1000.0)
                if abs(dx_r - exp_dx) > max(18.0, 0.18 * R):
                    return f'ground 在 t={(ta + tb) / 2000.0:.2f}s 子周期复位处发生位移跳变（{dx_r:.1f} px）'

    # 6) Mid-cycle teleportation detector on the 60-frame uniform grid (vectorized bincount centroid extraction!).
    dt_uni = 0.100
    n_uni = len(probe.ch1_uniform_indices)
    inv_s = 1.0 / probe.scale
    h_p, w_p = probe.height, probe.width
    x_grid = (np.broadcast_to(np.arange(w_p, dtype=np.float64)[None, :], (h_p, w_p)).ravel() + 0.5) * inv_s
    y_grid = (np.broadcast_to(np.arange(h_p, dtype=np.float64)[:, None], (h_p, w_p)).ravel() + 0.5) * inv_s
    uni_centroids: dict[str, list[tuple[float, float] | None]] = {r: [None] * n_uni for r in non_ground_roles}
    for k, ui in enumerate(probe.ch1_uniform_indices):
        flat = probe.ch1_labels[ui].ravel()
        cnts = np.bincount(flat, minlength=len(ALL_ROLES) + 1)
        sum_x = np.bincount(flat, weights=x_grid, minlength=len(ALL_ROLES) + 1)
        sum_y = np.bincount(flat, weights=y_grid, minlength=len(ALL_ROLES) + 1)
        t_ms = probe.ch1_times_ms[ui]
        for role in non_ground_roles:
            if (role, t_ms) in probe.iso_extra:
                p, _ = _role_centroid_and_mask(role, t_ms)
                uni_centroids[role][k] = p
            else:
                r_idx = ROLE_TO_IDX[role]
                c = int(cnts[r_idx])
                if c * inv_s * inv_s >= 12.0:
                    uni_centroids[role][k] = (float(sum_x[r_idx]) / c, float(sum_y[r_idx]) / c)

    for role in non_ground_roles:
        if role in BALL_ROLES and role in jug_state.get('ball_tracks', {}):
            pts = jug_state['ball_tracks'][role]
        else:
            pts = uni_centroids[role]
        n = len(pts)
        dps: list[float | None] = []
        for k in range(n):
            p0, p1 = pts[k], pts[(k + 1) % n]
            if p0 is None or p1 is None:
                dps.append(None)
            else:
                dps.append(math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
        valid_dps = [d for d in dps if d is not None]
        if len(valid_dps) < 20:
            continue
        med_dp = float(np.median(valid_dps))
        for k, dp in enumerate(dps):
            if dp is None:
                continue
            prev_dp = dps[(k - 1) % n]
            next_dp = dps[(k + 1) % n]
            nbr_max = max(prev_dp or 0.0, next_dp or 0.0)
            # Hard physical speed cap (> 1.7R in 0.1s) or sharp local spike vs both neighbors.
            if dp > 1.75 * R or (
                dp > max(0.55 * R, 2.5 * med_dp + 0.25 * R)
                and prev_dp is not None
                and next_dp is not None
                and dp > 2.0 * nbr_max + 0.22 * R
            ):
                t_jump = (k * 100 + 50) / 1000.0
                return f'{role} 在 t={t_jump:.2f}s 发生周期内瞬移跳变（单步位移 {dp:.0f} px = {dp / R:.2f}R）'

        # Also check airborne mid-flight parabolic jerk (3rd finite difference) for balls away from wings!
        # Any smooth gravity parabola has d^3 p / dt^3 == 0, while a teleport of J creates a 2*J spike!
        if role in BALL_ROLES and role in jug_state.get('ball_d_wing', {}):
            dl, dr = jug_state['ball_d_wing'][role]
            for k in range(n):
                idx4 = [(k - 1) % n, k, (k + 1) % n, (k + 2) % n]
                p4 = [pts[idx] for idx in idx4]
                if any(p is None for p in p4):
                    continue
                if min(min(dl[idx], dr[idx]) for idx in idx4) > max(36.0, 0.38 * R):
                    p0, p1, p2, p3 = p4  # type: ignore[misc]
                    # 3rd difference: p3 - 3*p2 + 3*p1 - p0 (0 for exact quadratic, ~2*J on step jump J)
                    d3x = p3[0] - 3.0 * p2[0] + 3.0 * p1[0] - p0[0]
                    d3y = p3[1] - 3.0 * p2[1] + 3.0 * p1[1] - p0[1]
                    d3 = math.hypot(d3x, d3y)
                    if d3 > 0.65 * R:
                        t_j = (k * 100 + 50) / 1000.0
                        return f'{role} 在 t={t_j:.2f}s 空中轨迹发生非物理瞬移/折点（三阶差分 {d3 / R:.2f}R）'
                    vel_a = ((p1[0] - p0[0]) / dt_uni, (p1[1] - p0[1]) / dt_uni)
                    vel_b = ((p2[0] - p1[0]) / dt_uni, (p2[1] - p1[1]) / dt_uni)
                    dv = math.hypot(vel_b[0] - vel_a[0], vel_b[1] - vel_a[1])
                    if dv > 9.5 * R:
                        return f'{role} 在 t={k * dt_uni:.2f}s 空中发生非物理速度突变（Δv={dv / R:.1f}R/s）'

    return None


# ---------------------------------------------------------------------------
# Public Entrypoints
# ---------------------------------------------------------------------------
def evaluate_bytes(
    raw: bytes,
    *,
    browser: bool = True,
    preview_dir: Path | str | None = None,
    sample_id: str | None = None,
    session: BrowserSession | None = None,
) -> EvaluationResult:
    """Evaluate a submitted pelican HTML byte string through Layer A + Layer B."""
    t0 = time.perf_counter()
    if isinstance(raw, (bytearray, memoryview)):
        raw = bytes(raw)

    preflight = sanitize_and_preflight(raw)
    if not preflight.ok:
        eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
        checks: dict[str, str | None] = {g: '未通过结构预检，跳过渲染验收' for g in GATES}
        checks['structure'] = preflight.error or '结构或安全预检未通过'
        return EvaluationResult(
            status='fail',
            exit_code=1,
            checks=checks,
            profile=_empty_profile(eval_ms),
            preflight=preflight,
            previews=None,
            error=None,
        )

    if not browser:
        eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
        checks = {g: '未运行浏览器运动验收' for g in GATES}
        checks['structure'] = None
        return EvaluationResult(
            status='preflight_only',
            exit_code=2,
            checks=checks,
            profile=_empty_profile(eval_ms),
            preflight=preflight,
            previews=None,
            error='仅运行 Layer A 预检（browser=False）',
        )

    ok_rt, rt_reason = check_browser_runtime()
    if not ok_rt:
        eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
        checks = {g: '未运行浏览器运动验收' for g in GATES}
        checks['structure'] = None
        return EvaluationResult(
            status='preflight_only',
            exit_code=2,
            checks=checks,
            profile=_empty_profile(eval_ms),
            preflight=preflight,
            previews=None,
            error=rt_reason or '未找到匹配的 Chromium 浏览器环境',
        )

    try:
        if session is not None:
            probe = session.probe_document(preflight, preview_dir=preview_dir, sample_id=sample_id)
        else:
            with BrowserSession() as local_session:
                probe = local_session.probe_document(preflight, preview_dir=preview_dir, sample_id=sample_id)
    except BrowserUnavailableError as exc:
        eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
        checks = {g: '未运行浏览器运动验收' for g in GATES}
        checks['structure'] = None
        return EvaluationResult(
            status='preflight_only',
            exit_code=2,
            checks=checks,
            profile=_empty_profile(eval_ms),
            preflight=preflight,
            previews=None,
            error=str(exc),
        )
    except (ProbeInfraError, Exception) as exc:
        eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
        checks = {g: f'渲染验收环境异常: {exc}' for g in GATES}
        checks['structure'] = None
        return EvaluationResult(
            status='infra_error',
            exit_code=3,
            checks=checks,
            profile=_empty_profile(eval_ms),
            preflight=preflight,
            previews=None,
            error=str(exc),
        )

    # Evaluate all 8 Layer B gates in dependency order.
    checks = {g: None for g in GATES}
    checks['visibility'] = _eval_visibility(probe)
    checks['wheel_road'], wheel_state = _eval_wheel_road(probe)
    checks['bird_beak'], bird_state = _eval_bird_beak(probe, wheel_state)
    checks['pedals'], pedal_state = _eval_pedals(probe, wheel_state)
    checks['pedaling'] = _eval_pedaling(probe, wheel_state, pedal_state)
    checks['wings'], wing_state = _eval_wings(probe, wheel_state, bird_state)
    checks['juggling'], jug_state = _eval_juggling(probe, wheel_state, bird_state, wing_state)
    checks['loop'] = _eval_loop(probe, wheel_state, jug_state)

    eval_ms = int(round((time.perf_counter() - t0) * 1000.0))
    profile: dict[str, float | int | None] = {
        'wing_sweep_r': wing_state.get('wing_sweep_r'),
        'ball_airborne_ratio': jug_state.get('ball_airborne_ratio'),
        'max_simultaneous_airborne': jug_state.get('max_simultaneous_airborne'),
        'mean_simultaneous_airborne': jug_state.get('mean_simultaneous_airborne'),
        'velocity_smoothness_r_per_s': jug_state.get('velocity_smoothness_r_per_s'),
        'post_catch_wing_response_r': jug_state.get('post_catch_wing_response_r'),
        'wheel_radius_px': round(wheel_state['R'], 2) if wheel_state.get('R') is not None else None,
        'eval_ms': eval_ms,
    }

    all_passed = all(v is None for v in checks.values())
    return EvaluationResult(
        status='pass' if all_passed else 'fail',
        exit_code=0 if all_passed else 1,
        checks=checks,
        profile=profile,
        preflight=preflight,
        previews=probe.previews,
        error=None,
    )


def evaluate(
    raw_or_path: bytes | bytearray | memoryview | str | Path,
    *,
    browser: bool = True,
    preview_dir: Path | str | None = None,
    sample_id: str | None = None,
    session: BrowserSession | None = None,
) -> EvaluationResult:
    """Evaluate a pelican HTML from raw bytes or a filesystem path."""
    if isinstance(raw_or_path, (bytes, bytearray, memoryview)):
        raw = bytes(raw_or_path)
    elif isinstance(raw_or_path, (str, Path)):
        raw = Path(raw_or_path).read_bytes()
    else:
        raise TypeError('evaluate() 仅接受 bytes 或文件路径')
    return evaluate_bytes(
        raw,
        browser=browser,
        preview_dir=preview_dir,
        sample_id=sample_id,
        session=session,
    )


def _cli(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(
        prog='acceptance.py',
        description='PPM v1 公开验收器（Layer A 结构安全预检 + Layer B 隔离 Chromium 运动验收）',
    )
    parser.add_argument('html', help='待验收的 pelican.html 文件路径')
    parser.add_argument('--preflight-only', action='store_true', help='仅运行 Layer A 预检（不启动浏览器）')
    parser.add_argument('--json', action='store_true', dest='as_json', help='以 JSON 格式输出验收结果')
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    path = Path(args.html)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        print(f'错误: 无法读取文件 {path}: {exc}', file=sys.stderr)
        return 1

    res = evaluate_bytes(raw, browser=not args.preflight_only)
    if args.preflight_only:
        out_code = 0 if res.preflight.ok else 1
        notice = '仅预检通过（未做浏览器运动验收）' if res.preflight.ok else f'预检未通过: {res.preflight.error}'
        if args.as_json:
            payload = res.to_json_dict()
            payload['exit_code'] = out_code
            payload['notice'] = notice
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(notice)
            print(f"structure {res.checks['structure'] or 'PASS'}")
        return out_code

    if args.as_json:
        print(json.dumps(res.to_json_dict(), ensure_ascii=False, indent=2))
        return res.exit_code

    if res.status == 'preflight_only':
        print('预检通过，运动未验证（未终审）')
        if res.error:
            print(f'原因: {res.error}', file=sys.stderr)
        return 2

    if res.status == 'infra_error':
        print(f'渲染验收环境异常: {res.error}', file=sys.stderr)
        return 3

    for gate in GATES:
        val = res.checks[gate]
        print(f'{gate} {val or "PASS"}')
    passed_cnt = sum(v is None for v in res.checks.values())
    print(f'{passed_cnt}/{len(GATES)}')
    return res.exit_code


if __name__ == '__main__':
    sys.exit(_cli())
