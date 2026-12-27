"""Layer B isolated Chromium render probe and raster preview generator for PPM v1.

Never executes raw contributor HTML: renders ONLY Layer A's sanitized
`canonical_svg_bytes` and `instrumented_svg_bytes` inside an offline,
network-aborted headless Chromium context with deterministic SMIL stepping.
"""
from __future__ import annotations

import base64
import importlib.metadata
import io
import math
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore[assignment]

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore[assignment]

from svg_v1 import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    CYCLE_MS,
    PINNED_CHROMIUM_REVISION,
    PINNED_PLAYWRIGHT_VERSION,
    ROLE_IDS,
    SVG,
    PreflightResult,
)

ALL_ROLES: tuple[str, ...] = ROLE_IDS + ('__other__',)
ROLE_TO_IDX: dict[str, int] = {role: idx + 1 for idx, role in enumerate(ALL_ROLES)}
IDX_TO_ROLE: dict[int, str] = {idx + 1: role for idx, role in enumerate(ALL_ROLES)}

# 17 maximally distinct crisp RGB IDs chosen from bucket centers {32, 96, 160, 224}
# so (r >> 6, g >> 6, b >> 6) maps 1-to-1 with zero collisions and never touches (0, 0, 0).
ROLE_COLOR_PALETTE: dict[str, tuple[int, int, int]] = {
    'body': (224, 32, 32),        # (3, 0, 0)
    'bill': (32, 224, 32),        # (0, 3, 0)
    'leg-left': (32, 32, 224),    # (0, 0, 3)
    'leg-right': (224, 224, 32),  # (3, 3, 0)
    'foot-left': (224, 32, 224),  # (3, 0, 3)
    'foot-right': (32, 224, 224), # (0, 3, 3)
    'wing-left': (224, 96, 32),   # (3, 1, 0)
    'wing-right': (96, 224, 32),  # (1, 3, 0)
    'wheel': (32, 96, 224),       # (0, 1, 3)
    'rim': (224, 32, 96),         # (3, 0, 1)
    'pedal-left': (96, 32, 224),  # (1, 0, 3)
    'pedal-right': (32, 224, 96), # (0, 3, 1)
    'ground': (160, 160, 32),     # (2, 2, 0)
    'ball-red': (160, 32, 160),   # (2, 0, 2)
    'ball-yellow': (32, 160, 160),# (0, 2, 2)
    'ball-blue': (160, 96, 96),   # (2, 1, 1)
    '__other__': (96, 96, 96),    # (1, 1, 1)
}

ROLE_HEX_PALETTE: dict[str, str] = {
    role: f'#{r:02x}{g:02x}{b:02x}' for role, (r, g, b) in ROLE_COLOR_PALETTE.items()
}

# Import-time invariant: all 17 palette colors occupy unique non-zero 6-bit buckets.
_LUT_6BIT: Any = np.zeros((4, 4, 4), dtype=np.uint8) if np is not None else None
_seen_buckets: set[tuple[int, int, int]] = {(0, 0, 0)}
for _role_name, (_cr, _cg, _cb) in ROLE_COLOR_PALETTE.items():
    _bkt = (_cr >> 6, _cg >> 6, _cb >> 6)
    assert _bkt not in _seen_buckets, f'Color-ID bucket collision for {_role_name}: {_bkt}'
    _seen_buckets.add(_bkt)
    if _LUT_6BIT is not None:
        _LUT_6BIT[_bkt] = ROLE_TO_IDX[_role_name]

HALF_W = CANVAS_WIDTH // 2   # 600
HALF_H = CANVAS_HEIGHT // 2  # 450

UNIFORM_TIMES_MS: tuple[int, ...] = tuple(i * 100 for i in range(60))
BASE_TC_TIMES_MS: tuple[int, ...] = tuple(i * 250 for i in range(24))
# Non-harmonic 6-frame strip indices within the 24-frame 6s cycle (0.25s step):
# t = [0.0, 0.5, 1.25, 2.25, 3.5, 4.75]s — avoids integer-second aliasing on
# 1s / 2s / 3s periodic wing, pedal, and juggling cycles.
STRIP_FRAME_INDICES_24: tuple[int, ...] = (0, 2, 5, 9, 14, 19)
ISO_16_TIMES_MS: tuple[int, ...] = tuple(i * 375 for i in range(16))
ISO_8_TIMES_MS: tuple[int, ...] = tuple(i * 750 for i in range(8))
WHEEL_24_TIMES_MS: tuple[int, ...] = tuple(i * 250 for i in range(24))
SEAM_TIMES_MS: tuple[int, ...] = (5, 20, 5980, 5995)

ISO_24_ROLES: tuple[str, ...] = (
    'rim',
    'pedal-left',
    'pedal-right',
    'leg-left',
    'leg-right',
    'foot-left',
    'foot-right',
    'wing-left',
    'wing-right',
)
ISO_12_ROLES: tuple[str, ...] = ('body', 'bill')

CH3_MIN_AREA_PX2: dict[str, float] = {
    'body': 220.0,
    'bill': 80.0,
    'leg-left': 70.0,
    'leg-right': 70.0,
    'foot-left': 40.0,
    'foot-right': 40.0,
    'wing-left': 80.0,
    'wing-right': 80.0,
    'wheel': 80.0,
    'rim': 80.0,
    'pedal-left': 36.0,
    'pedal-right': 36.0,
    'ground': 100.0,
    'ball-red': 60.0,
    'ball-yellow': 60.0,
    'ball-blue': 60.0,
}

_URL_REF_RE = re.compile(r'url\(\s*#([A-Za-z_][\w.-]*)\s*\)')
_RUNTIME_CACHE: tuple[str, tuple[bool, str | None]] | None = None


class BrowserUnavailableError(RuntimeError):
    """Raised when pinned Playwright or matching Chromium is unavailable."""


class ProbeInfraError(RuntimeError):
    """Raised when headless Chromium encounters an unexpected infrastructure error."""


@dataclass
class ProbeData:
    """All rendered multi-channel measurements for a single sanitized SVG."""

    scale: float
    width: int
    height: int
    ch1_times_ms: list[int]
    ch1_uniform_indices: list[int]
    ch1_seam_indices: dict[int, int]
    breakpoint_pairs_ms: list[tuple[int, int]]
    reset_times_ms: list[int]
    ch1_labels: np.ndarray  # uint8 (N_ch1, H, W), 0=bg, 1..17=ALL_ROLES
    iso_times_24_ms: list[int]
    iso_times_12_ms: list[int]
    iso_masks_24: dict[str, np.ndarray]
    iso_masks_12: dict[str, np.ndarray]
    iso_extra: dict[tuple[str, int], np.ndarray] = field(default_factory=dict)
    tc_base_times_ms: list[int] = field(default_factory=list)
    tc_base_frames: list[np.ndarray] = field(default_factory=list)
    tc_seam_frames: dict[int, np.ndarray] = field(default_factory=dict)
    tc_reset_frames: dict[int, np.ndarray] = field(default_factory=dict)
    ch3_diffs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    wheel_tc_times_ms: list[int] = field(default_factory=list)
    wheel_tc_frames: dict[int, np.ndarray] = field(default_factory=dict)
    wheel_burst_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = field(default_factory=list)
    ground_tc_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = field(default_factory=list)
    ground_seam_pair: tuple[np.ndarray, np.ndarray] | None = None
    ground_reset_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = field(default_factory=list)
    ground_mask_ref: dict[int, np.ndarray] = field(default_factory=dict)
    ground_tile_period_px: float | None = None
    fullres_foot_contact: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    previews: dict[str, str] | None = None
    probe_ms: int = 0


def _parse_smil_time_ms(raw: str | None) -> int | None:
    if not raw:
        return None
    s = raw.strip()
    if re.fullmatch(r'[+-]?0+(?:\.0+)?', s):
        return 0
    m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)(ms|s)?', s)
    if not m:
        return None
    val = float(m.group(1))
    if not math.isfinite(val):
        return None
    ms = val if m.group(2) == 'ms' else val * 1000.0
    return int(round(ms))


def extract_subcycle_resets(svg_root: ET.Element | None) -> list[int]:
    """Return sorted unique sub-cycle reset timestamps strictly inside (20, 5980) ms."""
    if svg_root is None:
        return []
    resets: set[int] = set()
    for elem in svg_root.iter():
        if elem.tag not in (SVG + 'animate', SVG + 'animateTransform'):
            continue
        dur_ms = _parse_smil_time_ms(elem.get('dur'))
        if dur_ms is None or dur_ms <= 0 or dur_ms >= CYCLE_MS:
            continue
        begin_ms = _parse_smil_time_ms(elem.get('begin')) or 0
        k_start = math.floor((20 - begin_ms) / dur_ms)
        k_end = math.ceil((CYCLE_MS - 20 - begin_ms) / dur_ms)
        for k in range(k_start, k_end + 1):
            t_ms = begin_ms + k * dur_ms
            if 20 < t_ms < CYCLE_MS - 20:
                resets.add(int(t_ms))
    return sorted(resets)


def build_breakpoint_pairs(
    preflight: PreflightResult,
    *,
    max_pairs: int = 12,
) -> tuple[list[int], list[tuple[int, int]]]:
    """Select critical (b-5ms, b+5ms) pairs prioritizing sub-cycle resets."""
    resets = extract_subcycle_resets(preflight.svg_root)
    selected_centers: list[int] = []
    seen_buckets: set[int] = set()

    def _try_add(t_ms: int) -> None:
        if len(selected_centers) >= max_pairs:
            return
        if t_ms <= 20 or t_ms >= CYCLE_MS - 20:
            return
        bucket = t_ms // 15
        if bucket in seen_buckets:
            return
        seen_buckets.add(bucket)
        selected_centers.append(int(t_ms))

    for r in resets:
        _try_add(r)

    bp_list = [int(t) for t in preflight.breakpoint_times_ms if 20 < int(t) < CYCLE_MS - 20]
    if bp_list:
        if len(bp_list) <= max_pairs - len(selected_centers):
            for t_ms in bp_list:
                _try_add(t_ms)
        else:
            off_grid = [t for t in bp_list if t % 100 != 0]
            for t_ms in off_grid[: max(0, max_pairs - len(selected_centers))]:
                _try_add(t_ms)
            if len(selected_centers) < max_pairs:
                step = max(1, len(bp_list) // max(1, max_pairs - len(selected_centers)))
                for t_ms in bp_list[::step]:
                    _try_add(t_ms)

    selected_centers.sort()
    pairs = [(max(5, c - 5), min(CYCLE_MS - 5, c + 5)) for c in selected_centers]
    return resets, pairs


def check_browser_runtime(*, use_cache: bool = True) -> tuple[bool, str | None]:
    """Check pinned Playwright + matching Chromium availability without downloading."""
    global _RUNTIME_CACHE
    cache_key = '|'.join((
        os.environ.get('PPM_NO_BROWSER', ''),
        os.environ.get('PLAYWRIGHT_BROWSERS_PATH', ''),
        os.environ.get('PPM_ALLOW_UNPINNED_BROWSER', ''),
    ))
    if use_cache and _RUNTIME_CACHE is not None and _RUNTIME_CACHE[0] == cache_key:
        return _RUNTIME_CACHE[1]

    def _finish(result: tuple[bool, str | None]) -> tuple[bool, str | None]:
        global _RUNTIME_CACHE
        _RUNTIME_CACHE = (cache_key, result)
        return result

    if os.environ.get('PPM_NO_BROWSER', '').strip().lower() in ('1', 'true', 'yes'):
        return _finish((False, '已设置 PPM_NO_BROWSER，跳过浏览器渲染验收'))

    if np is None:
        return _finish((False, '未安装 numpy（Layer B 渲染验收需要 requirements.txt 中的依赖）'))
    if Image is None:
        return _finish((False, '未安装 pillow（Layer B 渲染验收需要 requirements.txt 中的依赖）'))

    try:
        pw_ver = importlib.metadata.version('playwright')
    except importlib.metadata.PackageNotFoundError:
        return _finish((False, f'未安装 playwright（需要 {PINNED_PLAYWRIGHT_VERSION}）'))

    allow_unpinned = os.environ.get('PPM_ALLOW_UNPINNED_BROWSER', '').strip().lower() in ('1', 'true', 'yes')
    if not allow_unpinned and pw_ver != PINNED_PLAYWRIGHT_VERSION:
        return _finish((False, f'Playwright 版本不匹配（需要 {PINNED_PLAYWRIGHT_VERSION}，当前 {pw_ver}）'))

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return _finish((False, f'无法导入 playwright.sync_api: {exc}'))

    try:
        pw = sync_playwright().start()
    except Exception as exc:
        return _finish((False, f'无法启动 Playwright 驱动: {exc}'))

    try:
        exe_path = Path(pw.chromium.executable_path)
        rev_token = f'-{PINNED_CHROMIUM_REVISION}'
        candidates = [exe_path]
        if exe_path.parent.parent.exists():
            browsers_root = exe_path.parent.parent.parent
            if browsers_root.exists():
                for folder_name in (
                    f'chromium-{PINNED_CHROMIUM_REVISION}',
                    f'chromium_headless_shell-{PINNED_CHROMIUM_REVISION}',
                ):
                    cand_dir = browsers_root / folder_name
                    if cand_dir.exists():
                        candidates.append(cand_dir)

        exe_exists = exe_path.is_file()
        if not exe_exists:
            shell_ok = any(
                c.is_dir() and 'headless_shell' in c.name and any(c.rglob('*headless*'))
                for c in candidates[1:]
            )
            if not shell_ok:
                return _finish((False, f'未找到匹配的 Chromium 可执行文件（期望 revision {PINNED_CHROMIUM_REVISION}）'))

        if not allow_unpinned and rev_token not in str(exe_path):
            has_pinned_dir = any(c.is_dir() and rev_token in c.name for c in candidates[1:])
            if not has_pinned_dir:
                return _finish((
                    False,
                    f'Chromium 版本不匹配（需要 revision {PINNED_CHROMIUM_REVISION}，当前路径 {exe_path}）',
                ))
    finally:
        try:
            pw.stop()
        except Exception:
            pass

    return _finish((True, None))


def _decode_png_rgb(b64_data: str) -> np.ndarray:
    raw = base64.b64decode(b64_data)
    with Image.open(io.BytesIO(raw)) as im:
        return np.asarray(im.convert('RGB'), dtype=np.uint8)


def _decode_png_rgba(b64_data: str) -> np.ndarray:
    raw = base64.b64decode(b64_data)
    with Image.open(io.BytesIO(raw)) as im:
        return np.asarray(im.convert('RGBA'), dtype=np.uint8)


def _rgb_to_role_labels(rgb: np.ndarray) -> np.ndarray:
    """Decode crisp Color-ID RGB frame (H, W, 3) into uint8 role labels (0..17) via 6-bit LUT."""
    return _LUT_6BIT[rgb[:, :, 0] >> 6, rgb[:, :, 1] >> 6, rgb[:, :, 2] >> 6]


def _prepare_namespaced_tile_svg(
    svg_bytes: bytes,
    width: int,
    height: int,
    prefix: str,
) -> str:
    """Prepare a tile SVG copy with all IDs and `url(#...)` refs uniquely prefixed (`t0_..t3_`)."""
    root = ET.fromstring(svg_bytes)
    for elem in root.iter():
        elem.tag = elem.tag.removeprefix(SVG)
        if 'id' in elem.attrib:
            elem.set('id', f'{prefix}{elem.attrib["id"]}')
        for attr in ('fill', 'stroke'):
            val = elem.attrib.get(attr)
            if val and 'url(#' in val:
                elem.set(attr, _URL_REF_RE.sub(lambda m: f'url(#{prefix}{m.group(1)})', val))
    root.set('xmlns', 'http://www.w3.org/2000/svg')
    root.set('width', str(width))
    root.set('height', str(height))
    root.set('viewBox', f'0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}')
    return ET.tostring(root, encoding='unicode')


def _prepare_single_svg(svg_bytes: bytes, width: int, height: int) -> str:
    root = ET.fromstring(svg_bytes)
    for elem in root.iter():
        elem.tag = elem.tag.removeprefix(SVG)
    root.set('xmlns', 'http://www.w3.org/2000/svg')
    root.set('width', str(width))
    root.set('height', str(height))
    root.set('viewBox', f'0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}')
    return ET.tostring(root, encoding='unicode')


def _split_grid_tiles(full_img: np.ndarray, count: int) -> list[np.ndarray]:
    tiles: list[np.ndarray] = []
    for k in range(count):
        row, col = divmod(k, 2)
        tiles.append(full_img[row * HALF_H : (row + 1) * HALF_H, col * HALF_W : (col + 1) * HALF_W])
    return tiles


def _dilate_mask(mask: np.ndarray, radius: int) -> np.ndarray:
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


def _erode_mask(mask: np.ndarray, radius: int) -> np.ndarray:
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


def _fit_rim_quick(mask: np.ndarray, scale: float) -> tuple[float, float, float] | None:
    ys, xs = np.nonzero(mask)
    if xs.size < 20:
        return None
    inv = 1.0 / scale
    x = (xs.astype(np.float64) + 0.5) * inv
    y = (ys.astype(np.float64) + 0.5) * inv
    A = np.column_stack((2.0 * x, 2.0 * y, np.ones_like(x)))
    b = x * x + y * y
    try:
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy, c = float(sol[0]), float(sol[1]), float(sol[2])
    r2 = c + cx * cx + cy * cy
    if r2 <= 0:
        return None
    return cx, cy, math.sqrt(r2)


def _estimate_ground_tile_period_px(rgba: np.ndarray, scale: float) -> float | None:
    """Detect smallest repeating horizontal tile period L_tile (canvas px) in ground texture."""
    alpha = rgba[:, :, 3] > 0
    if not alpha.any():
        return None
    ys = np.where(alpha.any(axis=1))[0]
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    w = rgba.shape[1]
    x0, x1 = int(w * 0.12), int(w * 0.88)
    if x1 - x0 < 64:
        return None
    strip = rgba[y0:y1, x0:x1].astype(np.float64)
    strip -= strip.mean(axis=1, keepdims=True)
    row_energy = np.mean(strip * strip, axis=(1, 2))
    active = row_energy > max(12.0, float(np.max(row_energy)) * 0.15)
    if not np.any(active):
        return None
    act = strip[active]
    n_x = act.shape[1]
    max_lag = min(n_x // 3, int(220 * scale))
    if max_lag < 10:
        return None
    # Fast FFT autocorrelation along x (zero-padded to avoid wraparound)
    n_fft = 1 << (2 * n_x - 1).bit_length()
    F = np.fft.rfft(act, n=n_fft, axis=1)
    ac_raw = np.fft.irfft(np.sum(F * np.conj(F), axis=(0, 2)), n=n_fft)[: max_lag + 1]
    # Normalize by overlap energy
    e_cum = np.cumsum(np.sum(act * act, axis=(0, 2)))
    e_total = float(e_cum[-1])
    if e_total < 1e-6:
        return None
    corrs = np.zeros(max_lag + 1, dtype=np.float64)
    for lag in range(6, max_lag + 1):
        ea = float(e_cum[n_x - 1 - lag])
        eb = e_total - float(e_cum[lag - 1])
        denom = math.sqrt(max(1e-9, ea * eb))
        corrs[lag] = float(ac_raw[lag]) / denom
    for lag in range(7, max_lag):
        if corrs[lag] > 0.82 and corrs[lag] >= corrs[lag - 1] and corrs[lag] >= corrs[lag + 1]:
            return float(lag) / scale
    return None


_SAFE_SAMPLE_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')


def _safe_preview_paths(out_dir: Path | str, sample_id: str) -> tuple[Path, Path]:
    if not isinstance(sample_id, str) or not _SAFE_SAMPLE_ID_RE.fullmatch(sample_id) or '..' in sample_id:
        raise ValueError(f'非法的预览 sample_id: {sample_id!r}')
    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    webp_path = (out_path / f'{sample_id}.webp').resolve()
    strip_path = (out_path / f'{sample_id}_strip.png').resolve()
    if not (webp_path.is_relative_to(out_path) and strip_path.is_relative_to(out_path)):
        raise ValueError(f'预览输出路径越界: {sample_id!r}')
    return webp_path, strip_path


def _strip_frame_indices(frame_count: int) -> list[int]:
    """Select 6 non-harmonic frame indices spanning the cycle (exact `[0, 2, 5, 9, 14, 19]` for 24 frames)."""
    if frame_count < 6:
        raise ValueError('至少需要 6 帧真彩渲染图才能生成预览')
    base_n = len(BASE_TC_TIMES_MS)
    if frame_count == base_n:
        return list(STRIP_FRAME_INDICES_24)
    indices: list[int] = []
    prev = -1
    total = len(STRIP_FRAME_INDICES_24)
    for pos, ref_idx in enumerate(STRIP_FRAME_INDICES_24):
        scaled = int(round(ref_idx * frame_count / base_n))
        low = prev + 1
        high = frame_count - (total - pos)
        chosen = max(low, min(high, scaled))
        indices.append(chosen)
        prev = chosen
    return indices


def save_previews_from_frames(
    tc_frames: list[np.ndarray],
    out_dir: Path | str,
    sample_id: str,
) -> dict[str, Path]:
    """Write `<sample_id>.webp` (animated 6s) and `<sample_id>_strip.png` (6-frame 3x2 non-harmonic sheet)."""
    indices = _strip_frame_indices(len(tc_frames))
    webp_path, strip_path = _safe_preview_paths(out_dir, sample_id)
    pil_frames = [Image.fromarray(arr, mode='RGB') for arr in tc_frames]

    duration_ms = max(40, int(round(CYCLE_MS / len(pil_frames))))
    pil_frames[0].save(
        webp_path,
        format='WEBP',
        save_all=True,
        append_images=pil_frames[1:],
        duration=duration_ms,
        loop=0,
        quality=82,
        method=4,
    )

    tile_w, tile_h = 400, 300
    gap = 2
    sheet_w = tile_w * 3 + gap * 2
    sheet_h = tile_h * 2 + gap
    sheet = Image.new('RGB', (sheet_w, sheet_h), (226, 232, 240))
    for pos, idx in enumerate(indices):
        tile = pil_frames[idx].resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        row, col = divmod(pos, 3)
        sheet.paste(tile, (col * (tile_w + gap), row * (tile_h + gap)))

    sheet.save(strip_path, format='PNG', optimize=True)
    return {'webp': webp_path, 'strip': strip_path}


class BrowserSession:
    """Reusable isolated headless Chromium session shared across submissions.

    Lazily launches Chromium on first use so constructing or entering the context
    manager never crashes when Chromium is unavailable or `browser=False`.
    """

    def __init__(self, *, timeout_ms: int = 30000) -> None:
        self._timeout_ms = int(timeout_ms)
        self._pw: Any = None
        self._browser: Any = None
        self._closed = False

    def __enter__(self) -> 'BrowserSession':
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def available(self) -> bool:
        ok, _ = check_browser_runtime()
        return ok

    def close(self) -> None:
        self._closed = True
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def _ensure_browser(self) -> Any:
        if self._closed:
            raise ProbeInfraError('BrowserSession 已关闭')
        if self._browser is not None:
            return self._browser
        ok, reason = check_browser_runtime()
        if not ok:
            raise BrowserUnavailableError(reason or '未找到匹配的 Chromium 运行时')
        try:
            from playwright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                headless=True,
                args=[
                    '--no-sandbox',
                    '--disable-dev-shm-usage',
                    '--disable-background-networking',
                    '--disable-extensions',
                    '--disable-sync',
                    '--disable-default-apps',
                    '--mute-audio',
                ],
            )
            return self._browser
        except BrowserUnavailableError:
            raise
        except Exception as exc:
            self.close()
            raise ProbeInfraError(f'启动 headless Chromium 失败: {exc}') from exc

    def _open_isolated_context(self, width: int, height: int) -> Any:
        browser = self._ensure_browser()
        ctx = browser.new_context(
            viewport={'width': width, 'height': height},
            device_scale_factor=1,
            java_script_enabled=True,
            ignore_https_errors=False,
        )
        ctx.set_default_timeout(self._timeout_ms)
        ctx.route('**/*', lambda route: route.abort())
        return ctx

    def render_previews(
        self,
        canonical_svg_bytes: bytes,
        out_dir: Path | str,
        sample_id: str,
    ) -> dict[str, Path]:
        """Render 24 true-color frames of `canonical_svg_bytes` in 6 batched 2x2 captures."""
        ctx = self._open_isolated_context(CANVAS_WIDTH, CANVAS_HEIGHT)
        try:
            page = ctx.new_page()
            tiles_html = ''.join(
                _prepare_namespaced_tile_svg(canonical_svg_bytes, HALF_W, HALF_H, f'p{k}_')
                for k in range(4)
            )
            page.set_content(
                '<!doctype html><html><body style="margin:0;overflow:hidden;background:#ffffff;'
                'display:grid;grid-template-columns:600px 600px;grid-template-rows:450px 450px;">'
                + tiles_html
                + '</body></html>',
                wait_until='domcontentloaded',
            )
            page.evaluate('document.querySelectorAll("svg").forEach(s => s.pauseAnimations())')
            cdp = ctx.new_cdp_session(page)
            frames: list[np.ndarray] = []
            for start in range(0, len(BASE_TC_TIMES_MS), 4):
                chunk = BASE_TC_TIMES_MS[start : start + 4]
                ts_sec = [t / 1000.0 for t in chunk] + [0.0] * (4 - len(chunk))
                page.evaluate(
                    '(ts) => { const svgs = document.querySelectorAll("svg"); '
                    'ts.forEach((t, i) => svgs[i].setCurrentTime(t)); }',
                    ts_sec,
                )
                shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                frames.extend(_split_grid_tiles(_decode_png_rgb(shot['data']), len(chunk)))
            return save_previews_from_frames(frames, out_dir, sample_id)
        except BrowserUnavailableError:
            raise
        except Exception as exc:
            raise ProbeInfraError(f'生成预览失败: {exc}') from exc
        finally:
            try:
                ctx.close()
            except Exception:
                pass

    def probe_document(
        self,
        preflight: PreflightResult,
        *,
        preview_dir: Path | str | None = None,
        sample_id: str | None = None,
    ) -> ProbeData:
        """Run full 3-channel rendered verification on a Layer A PreflightResult via unified 2x2 grid."""
        if not preflight.ok or not preflight.instrumented_svg_bytes or not preflight.canonical_svg_bytes:
            raise ValueError('PreflightResult 无效，无法执行 Layer B 渲染探测')

        t_start = time.perf_counter()
        reset_times_ms, bp_pairs_ms = build_breakpoint_pairs(preflight)
        bp_flat = [t for pair in bp_pairs_ms for t in pair]
        ch1_times_ms = sorted(set(UNIFORM_TIMES_MS) | set(SEAM_TIMES_MS) | set(bp_flat))
        ch1_time_to_idx = {t: i for i, t in enumerate(ch1_times_ms)}
        ch1_uniform_indices = [ch1_time_to_idx[t] for t in UNIFORM_TIMES_MS]
        ch1_seam_indices = {t: ch1_time_to_idx[t] for t in SEAM_TIMES_MS}

        ctx = self._open_isolated_context(CANVAS_WIDTH, CANVAS_HEIGHT)
        try:
            # Unified 2x2 grid (1200x900) of 4 namespaced 600x450 intact instrumented SVGs.
            grid_page = ctx.new_page()
            tiles_html = ''.join(
                _prepare_namespaced_tile_svg(preflight.instrumented_svg_bytes, HALF_W, HALF_H, f't{k}_')
                for k in range(4)
            )
            grid_page.set_content(
                '<!doctype html><html><body style="margin:0;overflow:hidden;background:#ffffff;'
                'display:grid;grid-template-columns:600px 600px;grid-template-rows:450px 450px;">'
                + tiles_html
                + '</body></html>',
                wait_until='domcontentloaded',
            )
            cdp = ctx.new_cdp_session(grid_page)

            # Inspect effective computed fill/stroke once from tile 0 and index all 4 tiles by role.
            paint_map: dict[str, list[int]] = grid_page.evaluate(
                """(palette) => {
                    const svgs = Array.from(document.querySelectorAll('svg'));
                    svgs.forEach(s => { s.pauseAnimations(); s.setCurrentTime(0); });
                    const map = {};
                    const tile0Leaves = svgs[0].querySelectorAll('[data-ppm-uid]');
                    for (const el of tile0Leaves) {
                        const cs = getComputedStyle(el);
                        const tag = el.tagName.toLowerCase();
                        const hasFill = (tag !== 'line' && cs.fill && cs.fill !== 'none') ? 1 : 0;
                        const sw = parseFloat(cs.strokeWidth || '0');
                        const hasStroke = (cs.stroke && cs.stroke !== 'none' && sw > 0) ? 1 : 0;
                        map[el.dataset.ppmUid] = [hasFill, hasStroke];
                    }
                    const tileLeaves = [];
                    const tileByRole = [];
                    const tileState = ['original', 'original', 'original', 'original'];
                    for (const svg of svgs) {
                        const leaves = Array.from(svg.querySelectorAll('[data-ppm-uid]'));
                        const byRole = {};
                        for (const el of leaves) {
                            const f = map[el.dataset.ppmUid] || [0, 0];
                            el.dataset.ppmHf = f[0] ? '1' : '0';
                            el.dataset.ppmHs = f[1] ? '1' : '0';
                            const r = el.dataset.ppmRole || '__other__';
                            if (!byRole[r]) byRole[r] = [];
                            byRole[r].push(el);
                        }
                        tileLeaves.push(leaves);
                        tileByRole.push(byRole);
                    }
                    window.__svgs = svgs;
                    window.__tileLeaves = tileLeaves;
                    window.__tileByRole = tileByRole;
                    window.__tileState = tileState;
                    window.__palette = palette;

                    const setTileOriginal = (i) => {
                        if (window.__tileState[i] === 'original') return;
                        window.__svgs[i].style.shapeRendering = 'auto';
                        for (const el of window.__tileLeaves[i]) {
                            el.style.fill = '';
                            el.style.stroke = '';
                        }
                        window.__tileState[i] = 'original';
                    };

                    const flushFrame = () => new Promise(r => requestAnimationFrame(r));

                    window.__setAllOriginal = async (ts) => {
                        document.body.style.background = '#ffffff';
                        for (let i = 0; i < 4; i++) {
                            window.__svgs[i].style.visibility = i < ts.length ? 'visible' : 'hidden';
                            setTileOriginal(i);
                            if (i < ts.length) window.__svgs[i].setCurrentTime(ts[i]);
                        }
                        await flushFrame();
                    };

                    window.__setAllColorId = async (ts) => {
                        document.body.style.background = '#000000';
                        for (let i = 0; i < 4; i++) {
                            window.__svgs[i].style.visibility = i < ts.length ? 'visible' : 'hidden';
                            if (window.__tileState[i] !== '__colorid__') {
                                window.__svgs[i].style.shapeRendering = 'crispEdges';
                                for (const el of window.__tileLeaves[i]) {
                                    const role = el.dataset.ppmRole || '__other__';
                                    const col = window.__palette[role] || window.__palette['__other__'];
                                    el.style.fill = el.dataset.ppmHf === '1' ? col : 'none';
                                    el.style.stroke = el.dataset.ppmHs === '1' ? col : 'none';
                                }
                                window.__tileState[i] = '__colorid__';
                            }
                            if (i < ts.length) window.__svgs[i].setCurrentTime(ts[i]);
                        }
                        await flushFrame();
                    };

                    window.__setIsoBatch = async (specs) => {
                        document.body.style.background = '#000000';
                        for (let i = 0; i < 4; i++) {
                            const sp = specs[i];
                            const svg = window.__svgs[i];
                            if (!sp) { svg.style.visibility = 'hidden'; continue; }
                            svg.style.visibility = 'visible';
                            const key = 'iso:' + sp.role;
                            const prev = window.__tileState[i];
                            if (prev !== key) {
                                svg.style.shapeRendering = 'crispEdges';
                                if (prev.startsWith('iso:')) {
                                    const prevRole = prev.slice(4);
                                    for (const el of (window.__tileByRole[i][prevRole] || [])) {
                                        el.style.fill = 'none';
                                        el.style.stroke = 'none';
                                    }
                                } else {
                                    for (const el of window.__tileLeaves[i]) {
                                        el.style.fill = 'none';
                                        el.style.stroke = 'none';
                                    }
                                }
                                for (const el of (window.__tileByRole[i][sp.role] || [])) {
                                    el.style.fill = el.dataset.ppmHf === '1' ? '#ffffff' : 'none';
                                    el.style.stroke = el.dataset.ppmHs === '1' ? '#ffffff' : 'none';
                                }
                                window.__tileState[i] = key;
                            }
                            svg.setCurrentTime(sp.tSec);
                        }
                        await flushFrame();
                    };

                    window.__setHideBatch = async (specs) => {
                        document.body.style.background = '#ffffff';
                        for (let i = 0; i < 4; i++) {
                            const sp = specs[i];
                            const svg = window.__svgs[i];
                            if (!sp) { svg.style.visibility = 'hidden'; continue; }
                            svg.style.visibility = 'visible';
                            const key = 'hide:' + sp.role;
                            const prev = window.__tileState[i];
                            if (prev !== key) {
                                svg.style.shapeRendering = 'auto';
                                if (prev.startsWith('hide:')) {
                                    const prevRole = prev.slice(5);
                                    for (const el of (window.__tileByRole[i][prevRole] || [])) {
                                        el.style.fill = '';
                                        el.style.stroke = '';
                                    }
                                } else {
                                    for (const el of window.__tileLeaves[i]) {
                                        el.style.fill = '';
                                        el.style.stroke = '';
                                    }
                                }
                                for (const el of (window.__tileByRole[i][sp.role] || [])) {
                                    el.style.fill = 'none';
                                    el.style.stroke = 'none';
                                }
                                window.__tileState[i] = key;
                            }
                            svg.setCurrentTime(sp.tSec);
                        }
                        await flushFrame();
                    };

                    window.__setOnlyRolesAll = async (roles, ts) => {
                        document.body.style.background = 'transparent';
                        const key = 'only:' + roles.join(',');
                        const keep = new Set(roles);
                        for (let i = 0; i < 4; i++) {
                            const svg = window.__svgs[i];
                            svg.style.visibility = i < ts.length ? 'visible' : 'hidden';
                            if (window.__tileState[i] !== key) {
                                svg.style.shapeRendering = 'auto';
                                for (const el of window.__tileLeaves[i]) {
                                    const r = el.dataset.ppmRole || '__other__';
                                    if (keep.has(r)) {
                                        el.style.fill = '';
                                        el.style.stroke = '';
                                    } else {
                                        el.style.fill = 'none';
                                        el.style.stroke = 'none';
                                    }
                                }
                                window.__tileState[i] = key;
                            }
                            if (i < ts.length) svg.setCurrentTime(ts[i]);
                        }
                        await flushFrame();
                    };
                    return map;
                }""",
                ROLE_HEX_PALETTE,
            )

            # 1) Full-Scene True-Color Base (24 frames -> 6 captures) + Seam + Resets (1-2 captures).
            tc_base_frames: list[np.ndarray] = []
            for start in range(0, len(BASE_TC_TIMES_MS), 4):
                chunk = BASE_TC_TIMES_MS[start : start + 4]
                grid_page.evaluate('(ts) => window.__setAllOriginal(ts)', [t / 1000.0 for t in chunk])
                shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                tc_base_frames.extend(_split_grid_tiles(_decode_png_rgb(shot['data']), len(chunk)))

            # Seam (5, 5995) + up to 3 reset pairs (ta_k, tb_k): each pair shares the EXACT same tile slot!
            reset_pairs_tc = [
                (max(5, c - 5), min(CYCLE_MS - 5, c + 5)) for c in reset_times_ms[:3]
            ]
            slot_a_ts = [5] + [ta for ta, _ in reset_pairs_tc]
            slot_b_ts = [5995] + [tb for _, tb in reset_pairs_tc]
            grid_page.evaluate('(ts) => window.__setAllOriginal(ts)', [t / 1000.0 for t in slot_a_ts])
            tiles_a = _split_grid_tiles(
                _decode_png_rgb(cdp.send('Page.captureScreenshot', {'format': 'png'})['data']),
                len(slot_a_ts),
            )
            grid_page.evaluate('(ts) => window.__setAllOriginal(ts)', [t / 1000.0 for t in slot_b_ts])
            tiles_b = _split_grid_tiles(
                _decode_png_rgb(cdp.send('Page.captureScreenshot', {'format': 'png'})['data']),
                len(slot_b_ts),
            )
            tc_seam_frames: dict[int, np.ndarray] = {5: tiles_a[0], 5995: tiles_b[0]}
            tc_reset_frames: dict[int, np.ndarray] = {}
            reset_sample_ts: list[int] = []
            for idx_r, (ta, tb) in enumerate(reset_pairs_tc):
                tc_reset_frames[ta] = tiles_a[idx_r + 1]
                tc_reset_frames[tb] = tiles_b[idx_r + 1]
                reset_sample_ts.extend([ta, tb])
            reset_sample_ts = sorted(set(reset_sample_ts))

            # Save CI raster previews directly from the 24 already-captured true-color frames!
            previews_out: dict[str, str] | None = None
            if preview_dir is not None and sample_id:
                written = save_previews_from_frames(tc_base_frames, preview_dir, sample_id)
                previews_out = {k: v.name for k, v in written.items()}

            # 2) Channel 1 — Full-Scene Crisp Color-ID across all ch1_times_ms (4 per capture).
            ch1_labels = np.zeros((len(ch1_times_ms), HALF_H, HALF_W), dtype=np.uint8)
            for start in range(0, len(ch1_times_ms), 4):
                chunk = ch1_times_ms[start : start + 4]
                grid_page.evaluate('(ts) => window.__setAllColorId(ts)', [t / 1000.0 for t in chunk])
                shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                for k, tile in enumerate(_split_grid_tiles(_decode_png_rgb(shot['data']), len(chunk))):
                    ch1_labels[start + k] = _rgb_to_role_labels(tile)

            # 3) Channel 2 — Isolated Unoccluded Role Masks (batched 4 tiles per capture).
            def _capture_iso_specs(specs: list[tuple[str, int]]) -> list[np.ndarray]:
                out_masks: list[np.ndarray] = []
                for start in range(0, len(specs), 4):
                    chunk = specs[start : start + 4]
                    payload = [{'role': r, 'tSec': t / 1000.0} for r, t in chunk]
                    grid_page.evaluate('(specs) => window.__setIsoBatch(specs)', payload)
                    shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                    for tile in _split_grid_tiles(_decode_png_rgb(shot['data']), len(chunk)):
                        out_masks.append(tile[:, :, 0] > 127)
                return out_masks

            specs_16 = [(role, t_ms) for role in ISO_24_ROLES for t_ms in ISO_16_TIMES_MS]
            masks_16_flat = _capture_iso_specs(specs_16)
            iso_masks_24: dict[str, np.ndarray] = {}
            cursor = 0
            for role in ISO_24_ROLES:
                iso_masks_24[role] = np.stack(masks_16_flat[cursor : cursor + len(ISO_16_TIMES_MS)], axis=0)
                cursor += len(ISO_16_TIMES_MS)

            specs_8 = [(role, t_ms) for role in ISO_12_ROLES for t_ms in ISO_8_TIMES_MS]
            masks_8_flat = _capture_iso_specs(specs_8)
            iso_masks_12: dict[str, np.ndarray] = {}
            cursor = 0
            for role in ISO_12_ROLES:
                iso_masks_12[role] = np.stack(masks_8_flat[cursor : cursor + len(ISO_8_TIMES_MS)], axis=0)
                cursor += len(ISO_8_TIMES_MS)

            # On-demand isolated masks for occluded balls & occluded seam frames.
            extra_specs: list[tuple[str, int]] = []
            seen_extra: set[tuple[str, int]] = set()

            def _add_extra(role: str, t_ms: int) -> None:
                key = (role, t_ms)
                if key not in seen_extra:
                    seen_extra.add(key)
                    extra_specs.append(key)

            for ball_role in ('ball-red', 'ball-yellow', 'ball-blue'):
                idx = ROLE_TO_IDX[ball_role]
                counts = [int(np.count_nonzero(ch1_labels[i] == idx)) for i in ch1_uniform_indices]
                nonzero = [c for c in counts if c > 0]
                med = float(np.median(nonzero)) if nonzero else 0.0
                for ui, c in zip(ch1_uniform_indices, counts):
                    if med == 0.0 or c < 0.45 * med:
                        _add_extra(ball_role, ch1_times_ms[ui])
                for t_ms in SEAM_TIMES_MS:
                    _add_extra(ball_role, t_ms)
                for a_ms, b_ms in bp_pairs_ms:
                    for t_ms in (a_ms, b_ms):
                        c = int(np.count_nonzero(ch1_labels[ch1_time_to_idx[t_ms]] == idx))
                        if med == 0.0 or c < 0.45 * med:
                            _add_extra(ball_role, t_ms)

            for role in ('leg-left', 'leg-right', 'foot-left', 'foot-right', 'pedal-left', 'pedal-right', 'rim', 'wing-left', 'wing-right'):
                idx = ROLE_TO_IDX[role]
                for t_ms in (5, 5995):
                    if int(np.count_nonzero(ch1_labels[ch1_time_to_idx[t_ms]] == idx)) < 12:
                        _add_extra(role, t_ms)

            if len(extra_specs) > 64:
                extra_specs = extra_specs[:64]
            iso_extra: dict[tuple[str, int], np.ndarray] = {}
            if extra_specs:
                extra_masks = _capture_iso_specs(extra_specs)
                for key, m in zip(extra_specs, extra_masks):
                    iso_extra[key] = m

            # 4) Channel 3 — True-Color Composite Diff (batched 4 hide-one-role tiles per capture!).
            # Map each BASE_TC_TIMES_MS (0, 250, ..., 5750) to nearest ch1 uniform index for visibility ranking.
            px2_half = (CANVAS_WIDTH / HALF_W) * (CANVAS_HEIGHT / HALF_H)  # 4.0
            role_chosen_bis: dict[str, list[int]] = {}
            for role in ROLE_IDS:
                r_idx = ROLE_TO_IDX[role]
                ch1_counts = []
                for bi, t_ms in enumerate(BASE_TC_TIMES_MS):
                    nearest_u = ch1_uniform_indices[(t_ms // 100) % len(ch1_uniform_indices)]
                    ch1_counts.append((int(np.count_nonzero(ch1_labels[nearest_u] == r_idx)), bi))
                visible = sorted([(c, bi) for c, bi in ch1_counts if c > 0], reverse=True)
                chosen: list[int] = []
                for _, bi in visible:
                    if all(abs(bi - prev) >= 4 for prev in chosen):
                        chosen.append(bi)
                    if len(chosen) >= 4:
                        break
                if len(chosen) < 4:
                    for _, bi in visible:
                        if bi not in chosen:
                            chosen.append(bi)
                        if len(chosen) >= 4:
                            break
                if not chosen:
                    chosen = [0, 6, 12, 18]
                role_chosen_bis[role] = chosen

            # Pass 1: 2 spread timestamps per role (32 tiles -> ONLY 8 captures!).
            ch3_diffs: dict[str, list[dict[str, Any]]] = {r: [] for r in ROLE_IDS}
            pass1_jobs: list[tuple[str, int]] = [
                (role, bi) for role in ROLE_IDS for bi in role_chosen_bis[role][:2]
            ]

            def _run_ch3_jobs(jobs: list[tuple[str, int]]) -> None:
                # Schedule every (role, bi) strictly onto tile slot (bi % 4) so it matches
                # tc_base_frames[bi]'s exact Skia tile-origin rasterization (zero AA drift!).
                buckets: list[list[tuple[str, int]]] = [[], [], [], []]
                for role, bi in jobs:
                    buckets[bi % 4].append((role, bi))
                max_len = max((len(b) for b in buckets), default=0)
                for row_i in range(max_len):
                    slot_specs: list[dict[str, Any] | None] = []
                    slot_jobs: list[tuple[str, int] | None] = []
                    for s_i in range(4):
                        if row_i < len(buckets[s_i]):
                            role, bi = buckets[s_i][row_i]
                            slot_specs.append({'role': role, 'tSec': BASE_TC_TIMES_MS[bi] / 1000.0})
                            slot_jobs.append((role, bi))
                        else:
                            slot_specs.append(None)
                            slot_jobs.append(None)
                    grid_page.evaluate('(specs) => window.__setHideBatch(specs)', slot_specs)
                    shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                    tiles = _split_grid_tiles(_decode_png_rgb(shot['data']), 4)
                    for s_i, job in enumerate(slot_jobs):
                        if job is None:
                            continue
                        role, bi = job
                        hid = tiles[s_i]
                        diff = hid.astype(np.int32) - tc_base_frames[bi].astype(np.int32)
                        l2 = np.sqrt(np.sum(diff * diff, axis=2))
                        changed_px = int(np.count_nonzero(l2 >= 18.0))
                        ch3_diffs[role].append({
                            't_ms': BASE_TC_TIMES_MS[bi],
                            'diff_px2': round(changed_px * px2_half, 1),
                            'max_delta': round(float(np.max(l2)) if l2.size else 0.0, 1),
                            'scale': 0.5,
                        })

            _run_ch3_jobs(pass1_jobs)

            # Pass 2: For any role whose first 2 frames were not both strongly visible, check frames 3 & 4.
            pass2_jobs: list[tuple[str, int]] = []
            for role in ROLE_IDS:
                min_area = CH3_MIN_AREA_PX2[role]
                recs = ch3_diffs[role]
                if not all(rec['diff_px2'] >= 4.0 * min_area for rec in recs):
                    for bi in role_chosen_bis[role][2:4]:
                        pass2_jobs.append((role, bi))
            if pass2_jobs:
                _run_ch3_jobs(pass2_jobs)

            borderline_ch3_roles: list[tuple[str, list[int]]] = []
            for role in ROLE_IDS:
                min_area = CH3_MIN_AREA_PX2[role]
                peak_px2 = max((r['diff_px2'] for r in ch3_diffs[role]), default=0.0)
                if 0.0 < peak_px2 < 2.5 * min_area:
                    borderline_ch3_roles.append((role, [BASE_TC_TIMES_MS[bi] for bi in role_chosen_bis[role][:2]]))

            # 5) True-Color Isolated `wheel + rim` & `ground` (RGBA transparent background, 4 per capture!).
            cdp.send(
                'Emulation.setDefaultBackgroundColorOverride',
                {'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0}},
            )

            # 5a) Wheel + rim RGBA (24 uniform + 8 micro-step + seam + reset -> ~9-10 captures!).
            rim_fit0 = _fit_rim_quick(iso_masks_24['rim'][0], 0.5)
            delta_w = 25
            burst_t1s = [WHEEL_24_TIMES_MS[(j * 3) % len(WHEEL_24_TIMES_MS)] for j in range(8)] if rim_fit0 else []
            burst_t2s = [t1 + delta_w for t1 in burst_t1s]
            wheel_times = sorted(set(WHEEL_24_TIMES_MS) | set(burst_t2s) | {5, 5995} | set(reset_sample_ts))
            wheel_tc_frames: dict[int, np.ndarray] = {}
            for start in range(0, len(wheel_times), 4):
                chunk = wheel_times[start : start + 4]
                grid_page.evaluate(
                    '([roles, ts]) => window.__setOnlyRolesAll(roles, ts)',
                    [['wheel', 'rim'], [t / 1000.0 for t in chunk]],
                )
                shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                for t_ms, tile in zip(chunk, _split_grid_tiles(_decode_png_rgba(shot['data']), len(chunk))):
                    wheel_tc_frames[t_ms] = tile

            wheel_burst_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = [
                (t1, t1 + delta_w, wheel_tc_frames[t1], wheel_tc_frames[t1 + delta_w])
                for t1 in burst_t1s
            ]

            # 5b) Ground RGBA: capture t=0 + seam (5, 5995) in 1 shot, estimate tile period, then 10 pairs in 5 shots!
            init_g_ts = [0, 5, 5995]
            grid_page.evaluate(
                '([roles, ts]) => window.__setOnlyRolesAll(roles, ts)',
                [['ground'], [t / 1000.0 for t in init_g_ts]],
            )
            init_g_tiles = _split_grid_tiles(
                _decode_png_rgba(cdp.send('Page.captureScreenshot', {'format': 'png'})['data']),
                len(init_g_ts),
            )
            g0_rgba, g_seam_a, g_seam_b = init_g_tiles
            ground_seam_pair = (g_seam_a, g_seam_b)

            l_tile = _estimate_ground_tile_period_px(g0_rgba, 0.5)
            delta_g = 40
            if l_tile is not None:
                delta_g = int(max(18, min(55, round(0.26 * l_tile / 0.55))))

            pair_t1s = [150 + j * 570 for j in range(10) if 150 + j * 570 + delta_g < CYCLE_MS - 30]
            g_need_ts: list[int] = []
            for t1 in pair_t1s:
                g_need_ts.extend([t1, t1 + delta_g])
            for c in reset_times_ms[:3]:
                g_need_ts.extend([max(5, c - 5), min(CYCLE_MS - 5, c + 5)])
            g_unique_ts = sorted(set(g_need_ts))
            g_frames: dict[int, np.ndarray] = {}
            for start in range(0, len(g_unique_ts), 4):
                chunk = g_unique_ts[start : start + 4]
                grid_page.evaluate(
                    '([roles, ts]) => window.__setOnlyRolesAll(roles, ts)',
                    [['ground'], [t / 1000.0 for t in chunk]],
                )
                shot = cdp.send('Page.captureScreenshot', {'format': 'png'})
                for t_ms, tile in zip(chunk, _split_grid_tiles(_decode_png_rgba(shot['data']), len(chunk))):
                    g_frames[t_ms] = tile

            ground_tc_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = []
            ground_mask_ref: dict[int, np.ndarray] = {}
            for t1 in pair_t1s:
                im1, im2 = g_frames[t1], g_frames[t1 + delta_g]
                ground_tc_pairs.append((t1, t1 + delta_g, im1, im2))
                ground_mask_ref[t1] = im1[:, :, 3] > 0

            ground_reset_pairs: list[tuple[int, int, np.ndarray, np.ndarray]] = []
            for c in reset_times_ms[:3]:
                ta, tb = max(5, c - 5), min(CYCLE_MS - 5, c + 5)
                ground_reset_pairs.append((ta, tb, g_frames[ta], g_frames[tb]))

            # 6) Automatic Full-Res (1200x900) Fallback near Threshold Boundaries.
            need_fullres_feet: list[str] = []
            if rim_fit0 is not None:
                R_est = max(40.0, rim_fit0[2])
                dil_r = max(2, int(round(0.055 * R_est * 0.5)))
                n_iso = len(ISO_16_TIMES_MS)
                for side in ('left', 'right'):
                    f_masks = iso_masks_24[f'foot-{side}']
                    p_masks = iso_masks_24[f'pedal-{side}']
                    supports = []
                    for fi in range(0, n_iso, 2):
                        ov = np.count_nonzero(f_masks[fi] & _dilate_mask(p_masks[fi], dil_r))
                        supports.append((ov * px2_half) / (R_est * R_est))
                    med_sup = float(np.median(supports)) if supports else 0.0
                    max_sup = float(max(supports)) if supports else 0.0
                    if max_sup > 0.0 and med_sup < 0.025:
                        need_fullres_feet.append(side)

            fullres_foot_contact: dict[str, list[dict[str, Any]]] = {}
            if borderline_ch3_roles or need_fullres_feet:
                fr_page = ctx.new_page()
                fr_page.set_viewport_size({'width': CANVAS_WIDTH, 'height': CANVAS_HEIGHT})
                fr_svg = _prepare_single_svg(
                    preflight.instrumented_svg_bytes, CANVAS_WIDTH, CANVAS_HEIGHT
                )
                fr_page.set_content(
                    '<!doctype html><html><body style="margin:0;overflow:hidden;background:#ffffff">'
                    + fr_svg
                    + '</body></html>',
                    wait_until='domcontentloaded',
                )
                fr_cdp = ctx.new_cdp_session(fr_page)
                fr_page.evaluate(
                    """(paintMap) => {
                        const svg = document.querySelector('svg');
                        svg.pauseAnimations();
                        const leaves = Array.from(svg.querySelectorAll('[data-ppm-uid]'));
                        for (const el of leaves) {
                            const f = paintMap[el.dataset.ppmUid] || [0, 0];
                            el.dataset.ppmHf = f[0] ? '1' : '0';
                            el.dataset.ppmHs = f[1] ? '1' : '0';
                        }
                        window.__frSvg = svg;
                        window.__frLeaves = leaves;
                        window.__frMode = (mode, targetRole) => {
                            svg.style.shapeRendering = (mode === 'iso') ? 'crispEdges' : 'auto';
                            document.body.style.background = (mode === 'iso') ? '#000000' : '#ffffff';
                            for (const el of window.__frLeaves) {
                                const role = el.dataset.ppmRole || '__other__';
                                if (mode === 'original') {
                                    el.style.fill = '';
                                    el.style.stroke = '';
                                } else if (mode === 'hide') {
                                    if (role === targetRole) {
                                        el.style.fill = 'none';
                                        el.style.stroke = 'none';
                                    } else {
                                        el.style.fill = '';
                                        el.style.stroke = '';
                                    }
                                } else if (mode === 'iso') {
                                    if (role === targetRole) {
                                        el.style.fill = el.dataset.ppmHf === '1' ? '#ffffff' : 'none';
                                        el.style.stroke = el.dataset.ppmHs === '1' ? '#ffffff' : 'none';
                                    } else {
                                        el.style.fill = 'none';
                                        el.style.stroke = 'none';
                                    }
                                }
                            }
                        };
                    }""",
                    paint_map,
                )

                fr_base_cache: dict[int, np.ndarray] = {}
                for role, ts_list in borderline_ch3_roles:
                    fr_records: list[dict[str, Any]] = []
                    for t_ms in ts_list:
                        if t_ms not in fr_base_cache:
                            fr_page.evaluate('() => window.__frMode("original", "")')
                            fr_page.evaluate('async (t) => { window.__frSvg.setCurrentTime(t); await new Promise(r => requestAnimationFrame(r)); }', t_ms / 1000.0)
                            fr_base_cache[t_ms] = _decode_png_rgb(
                                fr_cdp.send('Page.captureScreenshot', {'format': 'png'})['data']
                            )
                        fr_page.evaluate('(r) => window.__frMode("hide", r)', role)
                        fr_page.evaluate('async (t) => { window.__frSvg.setCurrentTime(t); await new Promise(r => requestAnimationFrame(r)); }', t_ms / 1000.0)
                        hid = _decode_png_rgb(
                            fr_cdp.send('Page.captureScreenshot', {'format': 'png'})['data']
                        )
                        diff = hid.astype(np.int32) - fr_base_cache[t_ms].astype(np.int32)
                        l2 = np.sqrt(np.sum(diff * diff, axis=2))
                        changed = int(np.count_nonzero(l2 >= 18.0))
                        fr_records.append({
                            't_ms': t_ms,
                            'diff_px2': float(changed),
                            'max_delta': round(float(np.max(l2)) if l2.size else 0.0, 1),
                            'scale': 1.0,
                        })
                    ch3_diffs[role] = fr_records

                if need_fullres_feet and rim_fit0 is not None:
                    R_est = max(40.0, rim_fit0[2])
                    dil_fr = max(5, int(round(0.06 * R_est)))
                    sample_ts = [ISO_16_TIMES_MS[i] for i in (0, 2, 4, 6, 8, 10, 12, 14)]
                    for side in need_fullres_feet:
                        records: list[dict[str, Any]] = []
                        for t_ms in sample_ts:
                            fr_page.evaluate('(r) => window.__frMode("iso", r)', f'foot-{side}')
                            fr_page.evaluate('async (t) => { window.__frSvg.setCurrentTime(t); await new Promise(r => requestAnimationFrame(r)); }', t_ms / 1000.0)
                            f_mask = _decode_png_rgb(
                                fr_cdp.send('Page.captureScreenshot', {'format': 'png'})['data']
                            )[:, :, 0] > 127

                            fr_page.evaluate('(r) => window.__frMode("iso", r)', f'pedal-{side}')
                            fr_page.evaluate('async (t) => { window.__frSvg.setCurrentTime(t); await new Promise(r => requestAnimationFrame(r)); }', t_ms / 1000.0)
                            p_mask = _decode_png_rgb(
                                fr_cdp.send('Page.captureScreenshot', {'format': 'png'})['data']
                            )[:, :, 0] > 127

                            f_opened = _dilate_mask(_erode_mask(f_mask, 1), 1)
                            p_halo = _dilate_mask(p_mask, dil_fr)
                            raw_ov = int(np.count_nonzero(f_mask & p_halo))
                            opened_ov = int(np.count_nonzero(f_opened & p_halo))
                            records.append({
                                't_ms': t_ms,
                                'raw_px2': float(raw_ov),
                                'opened_px2': float(opened_ov),
                                'opened_r2': opened_ov / (R_est * R_est),
                                'raw_r2': raw_ov / (R_est * R_est),
                            })
                        fullres_foot_contact[side] = records

            elapsed_ms = int(round((time.perf_counter() - t_start) * 1000.0))
            return ProbeData(
                scale=0.5,
                width=HALF_W,
                height=HALF_H,
                ch1_times_ms=ch1_times_ms,
                ch1_uniform_indices=ch1_uniform_indices,
                ch1_seam_indices=ch1_seam_indices,
                breakpoint_pairs_ms=bp_pairs_ms,
                reset_times_ms=reset_times_ms,
                ch1_labels=ch1_labels,
                iso_times_24_ms=list(ISO_16_TIMES_MS),
                iso_times_12_ms=list(ISO_8_TIMES_MS),
                iso_masks_24=iso_masks_24,
                iso_masks_12=iso_masks_12,
                iso_extra=iso_extra,
                tc_base_times_ms=list(BASE_TC_TIMES_MS),
                tc_base_frames=tc_base_frames,
                tc_seam_frames=tc_seam_frames,
                tc_reset_frames=tc_reset_frames,
                ch3_diffs=ch3_diffs,
                wheel_tc_times_ms=wheel_times,
                wheel_tc_frames=wheel_tc_frames,
                wheel_burst_pairs=wheel_burst_pairs,
                ground_tc_pairs=ground_tc_pairs,
                ground_seam_pair=ground_seam_pair,
                ground_reset_pairs=ground_reset_pairs,
                ground_mask_ref=ground_mask_ref,
                ground_tile_period_px=l_tile,
                fullres_foot_contact=fullres_foot_contact,
                previews=previews_out,
                probe_ms=elapsed_ms,
            )
        except BrowserUnavailableError:
            raise
        except Exception as exc:
            raise ProbeInfraError(f'浏览器渲染探测异常: {exc}') from exc
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def render_previews(
    canonical_svg_bytes: bytes,
    out_dir: Path | str,
    sample_id: str,
    *,
    session: BrowserSession | None = None,
) -> dict[str, Path]:
    """Generate CI raster previews (`<sample_id>.webp` + `<sample_id>_strip.png`)."""
    if session is not None:
        return session.render_previews(canonical_svg_bytes, out_dir, sample_id)
    with BrowserSession() as local_session:
        return local_session.render_previews(canonical_svg_bytes, out_dir, sample_id)
