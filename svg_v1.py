"""PPM v1 Layer A: strict HTML/SVG sanitizer, semantic role ownership, SMIL validator, and preflight.

Pure Python 3.11+ standard library only. Never executes contributor documents.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import re
from statistics import median
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape, quoteattr as _xml_quoteattr

SVG_NS = 'http://www.w3.org/2000/svg'
SVG = f'{{{SVG_NS}}}'

ROLE_IDS: tuple[str, ...] = (
    'body',
    'bill',
    'leg-left',
    'leg-right',
    'foot-left',
    'foot-right',
    'wing-left',
    'wing-right',
    'wheel',
    'rim',
    'pedal-left',
    'pedal-right',
    'ground',
    'ball-red',
    'ball-yellow',
    'ball-blue',
)
ROLE_ID_SET = frozenset(ROLE_IDS)
OTHER_ROLE = '__other__'

CYCLE_MS = 6000
CANVAS_WIDTH = 1200
CANVAS_HEIGHT = 900

PINNED_PLAYWRIGHT_VERSION = '1.63.0'
PINNED_CHROMIUM_REVISION = '1243'

MAX_FILE_BYTES = 512000
MAX_ELEMENTS = 3000
MAX_DEPTH = 40
MAX_ANIMATIONS = 250
MAX_KEYFRAME_SEGMENTS = 4000
MAX_ANIMATED_PATH_COMMANDS = 2000
MAX_BREAKPOINTS = 64
MIN_DUR_MS = 50
MAX_COORD = 1e5
MIN_SCALE_ABS = 1e-3
MAX_SCALE_ABS = 100.0
MAX_SKEW_DEG = 85.0
MIN_MATRIX_DET = 1e-6

DRAWABLE_TAGS = frozenset({
    'path',
    'rect',
    'ellipse',
    'circle',
    'polygon',
    'polyline',
    'line',
})

ALLOWED_HTML_TAGS = frozenset({'html', 'head', 'meta', 'title', 'body'})
ALLOWED_SVG_TAGS = frozenset({
    'svg',
    'g',
    'defs',
    'path',
    'rect',
    'ellipse',
    'circle',
    'polygon',
    'polyline',
    'line',
    'desc',
    'linearGradient',
    'radialGradient',
    'stop',
    'animateTransform',
    'animate',
})

ANIMATE_ALLOWED_ATTRS: dict[str, frozenset[str]] = {
    'path': frozenset({'d', 'stroke-dashoffset'}),
    'polygon': frozenset({'points', 'stroke-dashoffset'}),
    'polyline': frozenset({'points', 'stroke-dashoffset'}),
    'circle': frozenset({'cx', 'cy', 'r', 'stroke-dashoffset'}),
    'ellipse': frozenset({'cx', 'cy', 'rx', 'ry', 'stroke-dashoffset'}),
    'rect': frozenset({'x', 'y', 'width', 'height', 'rx', 'ry', 'stroke-dashoffset'}),
    'line': frozenset({'x1', 'y1', 'x2', 'y2', 'stroke-dashoffset'}),
}

NONNEGATIVE_ANIMATE_ATTRS = frozenset({'r', 'rx', 'ry', 'width', 'height'})

PRESENTATION_ATTRS = frozenset({
    'fill',
    'stroke',
    'stroke-width',
    'stroke-linecap',
    'stroke-linejoin',
    'stroke-miterlimit',
    'stroke-dasharray',
    'stroke-dashoffset',
    'fill-rule',
    'vector-effect',
})

COMMON_SVG_ATTRS = frozenset({'id', 'aria-label', 'role'})

GEOMETRY_ATTRS: dict[str, frozenset[str]] = {
    'path': frozenset({'d', 'pathLength'}),
    'rect': frozenset({'x', 'y', 'width', 'height', 'rx', 'ry'}),
    'circle': frozenset({'cx', 'cy', 'r'}),
    'ellipse': frozenset({'cx', 'cy', 'rx', 'ry'}),
    'line': frozenset({'x1', 'y1', 'x2', 'y2'}),
    'polygon': frozenset({'points'}),
    'polyline': frozenset({'points'}),
}

ALLOWED_ATTRS_BY_TAG: dict[str, frozenset[str]] = {
    'svg': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | frozenset({'viewBox', 'width', 'height', 'preserveAspectRatio'}),
    'g': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | frozenset({'transform'}),
    'defs': COMMON_SVG_ATTRS,
    'desc': COMMON_SVG_ATTRS,
    'path': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['path'] | frozenset({'transform'}),
    'rect': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['rect'] | frozenset({'transform'}),
    'circle': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['circle'] | frozenset({'transform'}),
    'ellipse': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['ellipse'] | frozenset({'transform'}),
    'line': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['line'] | frozenset({'transform'}),
    'polygon': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['polygon'] | frozenset({'transform'}),
    'polyline': COMMON_SVG_ATTRS | PRESENTATION_ATTRS | GEOMETRY_ATTRS['polyline'] | frozenset({'transform'}),
    'linearGradient': frozenset({
        'id', 'x1', 'y1', 'x2', 'y2', 'gradientUnits', 'gradientTransform', 'spreadMethod',
    }),
    'radialGradient': frozenset({
        'id', 'cx', 'cy', 'r', 'fx', 'fy', 'fr', 'gradientUnits', 'gradientTransform', 'spreadMethod',
    }),
    'stop': frozenset({'offset', 'stop-color'}),
    'animateTransform': frozenset({
        'attributeName', 'type', 'values', 'dur', 'repeatCount',
        'begin', 'calcMode', 'keyTimes', 'keySplines',
    }),
    'animate': frozenset({
        'attributeName', 'values', 'dur', 'repeatCount',
        'begin', 'calcMode', 'keyTimes', 'keySplines',
    }),
}

# Standard W3C SVG 1.1 opaque named colors (+ rebeccapurple). Excludes transparent and currentColor.
NAMED_OPAQUE_COLORS = frozenset({
    'aliceblue', 'antiquewhite', 'aqua', 'aquamarine', 'azure', 'beige', 'bisque', 'black',
    'blanchedalmond', 'blue', 'blueviolet', 'brown', 'burlywood', 'cadetblue', 'chartreuse',
    'chocolate', 'coral', 'cornflowerblue', 'cornsilk', 'crimson', 'cyan', 'darkblue',
    'darkcyan', 'darkgoldenrod', 'darkgray', 'darkgreen', 'darkgrey', 'darkkhaki',
    'darkmagenta', 'darkolivegreen', 'darkorange', 'darkorchid', 'darkred', 'darksalmon',
    'darkseagreen', 'darkslateblue', 'darkslategray', 'darkslategrey', 'darkturquoise',
    'darkviolet', 'deeppink', 'deepskyblue', 'dimgray', 'dimgrey', 'dodgerblue', 'firebrick',
    'floralwhite', 'forestgreen', 'fuchsia', 'gainsboro', 'ghostwhite', 'gold', 'goldenrod',
    'gray', 'green', 'greenyellow', 'grey', 'honeydew', 'hotpink', 'indianred', 'indigo',
    'ivory', 'khaki', 'lavender', 'lavenderblush', 'lawngreen', 'lemonchiffon', 'lightblue',
    'lightcoral', 'lightcyan', 'lightgoldenrodyellow', 'lightgray', 'lightgreen', 'lightgrey',
    'lightpink', 'lightsalmon', 'lightseagreen', 'lightskyblue', 'lightslategray',
    'lightslategrey', 'lightsteelblue', 'lightyellow', 'lime', 'limegreen', 'linen', 'magenta',
    'maroon', 'mediumaquamarine', 'mediumblue', 'mediumorchid', 'mediumpurple',
    'mediumseagreen', 'mediumslateblue', 'mediumspringgreen', 'mediumturquoise',
    'mediumvioletred', 'midnightblue', 'mintcream', 'mistyrose', 'moccasin', 'navajowhite',
    'navy', 'oldlace', 'olive', 'olivedrab', 'orange', 'orangered', 'orchid', 'palegoldenrod',
    'palegreen', 'paleturquoise', 'palevioletred', 'papayawhip', 'peachpuff', 'peru', 'pink',
    'plum', 'powderblue', 'purple', 'rebeccapurple', 'red', 'rosybrown', 'royalblue',
    'saddlebrown', 'salmon', 'sandybrown', 'seagreen', 'seashell', 'sienna', 'silver',
    'skyblue', 'slateblue', 'slategray', 'slategrey', 'snow', 'springgreen', 'steelblue',
    'tan', 'teal', 'thistle', 'tomato', 'turquoise', 'violet', 'wheat', 'white', 'whitesmoke',
    'yellow', 'yellowgreen',
})

PRESERVE_ASPECT_RATIO_RE = re.compile(
    r'^(?:none|(?:xMin|xMid|xMax)(?:YMin|YMid|YMax)(?:\s+(?:meet|slice))?)$'
)
ID_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')
LANG_RE = re.compile(r'^[A-Za-z0-9-]+$')
BODY_STYLE_RE = re.compile(r'^\s*margin\s*:\s*0(?:px)?\s*;?\s*$', re.I)
HEX_COLOR_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')
RGB_COLOR_RE = re.compile(
    r'^rgb\(\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)%?)\s*,\s*'
    r'([+-]?(?:\d+(?:\.\d+)?|\.\d+)%?)\s*,\s*'
    r'([+-]?(?:\d+(?:\.\d+)?|\.\d+)%?)\s*\)$',
    re.I,
)
URL_GRAD_RE = re.compile(r'^url\(#([A-Za-z_][A-Za-z0-9_-]*)\)$')
NUM_RE = re.compile(r'^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$')
LEN_PX_RE = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(px)?$')
LEN_PX_PCT_RE = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(px|%)?$')
CLOCK_DUR_RE = re.compile(r'^([0-9]+(?:\.[0-9]+)?|\.[0-9]+)(ms|s)$')
CLOCK_BEGIN_RE = re.compile(r'^([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))(ms|s)?$')
TRANSFORM_FUNC_RE = re.compile(r'([A-Za-z]+)\s*\(([^()]*)\)')
PATH_NUM_RE = re.compile(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?')
WS_RE = re.compile(r'[\s]+')
COMMA_WS_SPLIT_RE = re.compile(r'[\s,]+')

PATH_CMD_ARITY: dict[str, int] = {
    'M': 2, 'm': 2,
    'L': 2, 'l': 2,
    'H': 1, 'h': 1,
    'V': 1, 'v': 1,
    'C': 6, 'c': 6,
    'S': 4, 's': 4,
    'Q': 4, 'q': 4,
    'T': 2, 't': 2,
    'A': 7, 'a': 7,
    'Z': 0, 'z': 0,
}


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    error: str | None
    svg_root: ET.Element | None
    canonical_svg_bytes: bytes | None
    instrumented_svg_bytes: bytes | None
    role_leaf_map: dict[str, list[str]]
    breakpoint_times_ms: list[int]
    stats: dict[str, int]


class _ValidationError(ValueError):
    pass


def _req(cond: bool, msg: str) -> None:
    if not cond:
        raise _ValidationError(msg)


def _fail(msg: str) -> PreflightResult:
    return PreflightResult(
        ok=False,
        error=msg,
        svg_root=None,
        canonical_svg_bytes=None,
        instrumented_svg_bytes=None,
        role_leaf_map={},
        breakpoint_times_ms=[],
        stats={},
    )


def _parse_finite_float(text: str, label: str, *, max_abs: float = MAX_COORD) -> float:
    s = text.strip()
    _req(bool(NUM_RE.fullmatch(s)), f'{label}: invalid number {text!r}')
    val = float(s)
    _req(math.isfinite(val) and abs(val) <= max_abs, f'{label}: out of range {text!r}')
    return val


def _parse_length(
    text: str,
    label: str,
    *,
    allow_pct: bool = False,
    non_negative: bool = False,
    max_abs: float = MAX_COORD,
) -> float:
    s = text.strip()
    pat = LEN_PX_PCT_RE if allow_pct else LEN_PX_RE
    m = pat.fullmatch(s)
    _req(m is not None, f'{label}: invalid length {text!r}')
    val = float(m.group(1))
    _req(math.isfinite(val) and abs(val) <= max_abs, f'{label}: out of range {text!r}')
    if non_negative:
        _req(val >= 0.0, f'{label}: must be non-negative ({text!r})')
    return val


def _parse_number_list(text: str, label: str, *, max_abs: float = MAX_COORD) -> list[float]:
    s = text.strip()
    if not s:
        return []
    # Disallow consecutive commas or leading/trailing commas
    _req(not s.startswith(',') and not s.endswith(',') and ',,' not in re.sub(r'\s+', '', s),
         f'{label}: malformed separator in {text!r}')
    tokens = [t for t in COMMA_WS_SPLIT_RE.split(s) if t]
    return [_parse_finite_float(t, label, max_abs=max_abs) for t in tokens]


def _validate_color(
    val: str,
    attr: str,
    *,
    allow_none: bool,
    allow_url: bool,
    referenced_gradients: list[str],
) -> str:
    s = val.strip()
    _req(bool(s), f'{attr}: empty color')
    low = s.lower()
    if low == 'none':
        _req(allow_none, f'{attr}: none not allowed')
        return 'none'
    if HEX_COLOR_RE.fullmatch(s):
        return s
    m_rgb = RGB_COLOR_RE.fullmatch(s)
    if m_rgb:
        for ch in m_rgb.groups():
            if ch.endswith('%'):
                v = float(ch[:-1])
                _req(math.isfinite(v) and 0.0 <= v <= 100.0, f'{attr}: rgb channel out of range')
            else:
                v = float(ch)
                _req(math.isfinite(v) and 0.0 <= v <= 255.0, f'{attr}: rgb channel out of range')
        return s
    if low in NAMED_OPAQUE_COLORS:
        return low
    m_url = URL_GRAD_RE.fullmatch(s)
    if m_url:
        _req(allow_url, f'{attr}: url() not allowed')
        referenced_gradients.append(m_url.group(1))
        return s
    raise _ValidationError(f'{attr}: disallowed or invalid color {val!r}')


def _validate_transform_list(val: str, attr: str) -> str | None:
    s = val.strip()
    if not s:
        return None
    pos = 0
    n = len(s)
    funcs = 0
    while pos < n:
        while pos < n and s[pos] in ' \t\r\n,':
            pos += 1
        if pos >= n:
            break
        m = TRANSFORM_FUNC_RE.match(s, pos)
        _req(m is not None, f'{attr}: invalid transform syntax at {s[pos:pos+24]!r}')
        name = m.group(1)
        args = _parse_number_list(m.group(2), f'{attr}.{name}')
        if name == 'translate':
            _req(len(args) in (1, 2), f'{attr}.translate expects 1 or 2 args')
        elif name == 'rotate':
            _req(len(args) in (1, 3), f'{attr}.rotate expects 1 or 3 args')
        elif name == 'scale':
            _req(len(args) in (1, 2), f'{attr}.scale expects 1 or 2 args')
            sx = args[0]
            sy = args[1] if len(args) == 2 else sx
            _req(MIN_SCALE_ABS <= abs(sx) <= MAX_SCALE_ABS and MIN_SCALE_ABS <= abs(sy) <= MAX_SCALE_ABS,
                 f'{attr}.scale singular or out of range')
        elif name in ('skewX', 'skewY'):
            _req(len(args) == 1, f'{attr}.{name} expects 1 arg')
            _req(abs(args[0]) < MAX_SKEW_DEG, f'{attr}.{name} crosses ±{MAX_SKEW_DEG}°')
        elif name == 'matrix':
            _req(len(args) == 6, f'{attr}.matrix expects 6 args')
            det = args[0] * args[3] - args[1] * args[2]
            _req(abs(det) >= MIN_MATRIX_DET, f'{attr}.matrix is singular')
        else:
            raise _ValidationError(f'{attr}: unsupported transform function {name!r}')
        funcs += 1
        pos = m.end()
    _req(funcs > 0, f'{attr}: empty transform')
    return s


def _parse_path_data(d: str, *, allow_arcs: bool, max_commands: int | None = None) -> tuple[list[str], list[float]]:
    """Strict SVG 1.1 path data parser handling compact numbers and arc flags.

    Returns (normalized_command_sequence, numeric_params).
    """
    s = d.strip()
    _req(bool(s), 'path d: empty')
    pos = 0
    n = len(s)
    cmds: list[str] = []
    nums: list[float] = []

    def skip_ws() -> None:
        nonlocal pos
        while pos < n and s[pos] in ' \t\r\n':
            pos += 1

    def skip_sep() -> None:
        nonlocal pos
        skip_ws()
        if pos < n and s[pos] == ',':
            pos += 1
            skip_ws()

    def read_num() -> float:
        nonlocal pos
        m = PATH_NUM_RE.match(s, pos)
        _req(m is not None, f'path d: expected number near {s[pos:pos+16]!r}')
        val = float(m.group(0))
        _req(math.isfinite(val) and abs(val) <= MAX_COORD, f'path d: number out of range {m.group(0)!r}')
        pos = m.end()
        return val

    def read_flag() -> int:
        nonlocal pos
        _req(pos < n and s[pos] in ('0', '1'), f'path d: expected arc flag 0/1 near {s[pos:pos+8]!r}')
        val = int(s[pos])
        pos += 1
        return val

    first = True
    while True:
        skip_ws()
        if pos >= n:
            break
        ch = s[pos]
        _req(ch in PATH_CMD_ARITY, f'path d: unexpected character {ch!r}')
        if first:
            _req(ch in ('M', 'm'), 'path d: must start with M or m')
            first = False
        pos += 1
        cmd = ch
        if cmd in ('A', 'a'):
            _req(allow_arcs, 'animated path d forbids arc commands A/a')

        if cmd in ('Z', 'z'):
            cmds.append('Z')
            if max_commands is not None:
                _req(len(cmds) <= max_commands, f'animated path d exceeds {max_commands} commands')
            continue

        arity = PATH_CMD_ARITY[cmd]
        seg_index = 0
        while True:
            if seg_index == 0:
                skip_ws()
                _req(pos < n and s[pos] not in PATH_CMD_ARITY, f'path d: missing params for {cmd}')
            else:
                # Look ahead for implicit repeated command
                saved = pos
                skip_sep()
                if pos >= n or s[pos] in PATH_CMD_ARITY:
                    # Reject trailing comma before next command or EOF
                    if ',' in s[saved:pos]:
                        raise _ValidationError('path d: stray comma')
                    break
                if cmd == 'M':
                    cmd = 'L'
                elif cmd == 'm':
                    cmd = 'l'

            if cmd in ('A', 'a'):
                rx = read_num()
                skip_sep()
                ry = read_num()
                _req(rx >= 0.0 and ry >= 0.0, 'path d: arc radii must be non-negative')
                skip_sep()
                rot = read_num()
                skip_sep()
                large_arc = read_flag()
                skip_sep()
                sweep = read_flag()
                skip_sep()
                x = read_num()
                skip_sep()
                y = read_num()
                nums.extend((rx, ry, rot, float(large_arc), float(sweep), x, y))
            else:
                for arg_i in range(arity):
                    if arg_i > 0:
                        skip_sep()
                    nums.append(read_num())

            cmds.append(cmd)
            if max_commands is not None:
                _req(len(cmds) <= max_commands, f'animated path d exceeds {max_commands} commands')
            seg_index += 1

    _req(len(cmds) > 0, 'path d: no commands')
    return cmds, nums


def _parse_points(points_str: str, label: str = 'points') -> list[float]:
    nums = _parse_number_list(points_str, label)
    _req(len(nums) >= 4 and len(nums) % 2 == 0, f'{label}: need even coordinate count >= 4')
    return nums


def _parse_dur_ms(val: str) -> int:
    s = val.strip()
    m = CLOCK_DUR_RE.fullmatch(s)
    _req(m is not None, f'dur: invalid clock value {val!r}')
    try:
        dec = Decimal(m.group(1))
    except InvalidOperation as exc:
        raise _ValidationError(f'dur: invalid decimal {val!r}') from exc
    unit = m.group(2)
    ms_dec = dec * Decimal(1000) if unit == 's' else dec
    _req(ms_dec > 0 and ms_dec == int(ms_dec), f'dur: must be positive integer ms ({val!r})')
    dur_ms = int(ms_dec)
    _req(dur_ms >= MIN_DUR_MS, f'dur: must be >= {MIN_DUR_MS}ms ({val!r})')
    _req(CYCLE_MS % dur_ms == 0, f'dur: {dur_ms}ms must divide {CYCLE_MS}ms evenly')
    return dur_ms


def _parse_begin_ms(val: str | None) -> Decimal:
    if val is None:
        return Decimal(0)
    s = val.strip()
    _req(bool(s) and ';' not in s, f'begin: invalid offset {val!r}')
    m = CLOCK_BEGIN_RE.fullmatch(s)
    _req(m is not None, f'begin: only single non-positive numeric offset allowed ({val!r})')
    try:
        dec = Decimal(m.group(1))
    except InvalidOperation as exc:
        raise _ValidationError(f'begin: invalid decimal {val!r}') from exc
    unit = m.group(2) or 's'
    ms_dec = dec * Decimal(1000) if unit == 's' else dec
    _req(Decimal(-600000) <= ms_dec <= Decimal(0), f'begin: must be non-positive and bounded ({val!r})')
    return ms_dec


def _cubic_bezier_extrema_bounds(y1: float, y2: float) -> tuple[float, float]:
    """Bounds of cubic Bezier y(u) with y0=0, y3=1 for u in [0, 1]."""
    lo, hi = 0.0, 1.0
    # dy/du = 3*(1-u)^2*y1 + 6*(1-u)*u*(y2-y1) + 3*u^2*(1-y2)
    # = 3 * [ (1 - 3*y2 + 3*y1)*u^2 + 2*(y2 - 2*y1)*u + y1 ]
    a = 1.0 - 3.0 * y2 + 3.0 * y1
    b = 2.0 * (y2 - 2.0 * y1)
    c = y1
    roots: list[float] = []
    if abs(a) < 1e-12:
        if abs(b) > 1e-12:
            roots.append(-c / b)
    else:
        disc = b * b - 4.0 * a * c
        if disc >= 0.0:
            sq = math.sqrt(disc)
            roots.append((-b - sq) / (2.0 * a))
            roots.append((-b + sq) / (2.0 * a))
    for u in roots:
        if 0.0 < u < 1.0:
            omt = 1.0 - u
            y = 3.0 * omt * omt * u * y1 + 3.0 * omt * u * u * y2 + u * u * u
            lo = min(lo, y)
            hi = max(hi, y)
    return lo, hi


def _max_coord_delta(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return float('inf')
    return max(abs(x - y) for x, y in zip(a, b))


def _add_bracket(bucket: set[int], t_ms: int) -> None:
    for delta in (-5, 0, 5):
        v = t_ms + delta
        if 0 <= v <= CYCLE_MS:
            bucket.add(v)


def _collect_anim_breakpoints(
    dur_ms: int,
    begin_ms: Decimal,
    key_times: list[float],
    numeric_frames: list[list[float]],
    *,
    is_rotate: bool = False,
    p1_discont_resets: set[int],
    p2_jumps: set[int],
    p3_resets: set[int],
    p4_sparse: set[int],
) -> None:
    """Record prioritized SMIL breakpoint timestamps in [0, CYCLE_MS]."""
    first_m = math.floor(float((Decimal(0) - begin_ms) / Decimal(dur_ms))) - 1
    last_m = math.ceil(float((Decimal(CYCLE_MS) - begin_ms) / Decimal(dur_ms))) + 1

    # Detect whether wrap from last keyframe -> first keyframe is discontinuous
    wrap_discontinuous = False
    if len(numeric_frames) >= 2:
        if is_rotate:
            da = abs((numeric_frames[-1][0] - numeric_frames[0][0]) % 360.0)
            da = min(da, 360.0 - da)
            dc = _max_coord_delta(numeric_frames[0][1:], numeric_frames[-1][1:]) if len(numeric_frames[0]) > 1 else 0.0
            wrap_discontinuous = (da > 1e-2) or (dc > 1e-2)
        else:
            wrap_discontinuous = _max_coord_delta(numeric_frames[0], numeric_frames[-1]) > 1e-2

    # Detect internal jump segments (duplicate keyTimes, ultra-short big jumps, or sudden speed spikes)
    jump_seg_indices: set[int] = set()
    n_seg = len(key_times) - 1
    if n_seg >= 1:
        speeds: list[float] = []
        seg_info: list[tuple[int, float, float]] = []
        for i in range(n_seg):
            dt_ms = (key_times[i + 1] - key_times[i]) * dur_ms
            dist = _max_coord_delta(numeric_frames[i], numeric_frames[i + 1])
            seg_info.append((i, dt_ms, dist))
            if dt_ms <= 1e-6:
                speeds.append(float('inf') if dist > 1e-2 else 0.0)
                if dist > 1e-2:
                    jump_seg_indices.add(i)
            else:
                spd = dist / dt_ms  # units per ms (1.0 = 1000 px/s)
                speeds.append(spd)
                if dt_ms <= 25.0 and dist > 25.0 and spd >= 2.0:
                    jump_seg_indices.add(i)
        finite_speeds = [s for s in speeds if math.isfinite(s)]
        if len(finite_speeds) >= 4:
            med = median(finite_speeds)
            for i, dt_ms, dist in seg_info:
                if dt_ms <= 1e-6 or dist <= 25.0:
                    continue
                spd = speeds[i]
                neighbors = [speeds[j] for j in (i - 1, i + 1) if 0 <= j < n_seg and math.isfinite(speeds[j])]
                local_ref = max(neighbors) if neighbors else med
                if spd > max(med * 6.0, local_ref * 3.5, 2.5):
                    jump_seg_indices.add(i)

    is_sparse = len(key_times) <= 6

    for m in range(first_m, last_m + 1):
        t_cycle_start = float(begin_ms + Decimal(m * dur_ms))
        if dur_ms < CYCLE_MS and 0 < round(t_cycle_start) < CYCLE_MS:
            t_reset = round(t_cycle_start)
            if wrap_discontinuous:
                _add_bracket(p1_discont_resets, t_reset)
            elif dur_ms >= 1000:
                for delta in (-5, 5):
                    v = t_reset + delta
                    if 0 <= v <= CYCLE_MS:
                        p3_resets.add(v)
            else:
                p3_resets.add(t_reset)

        for i in jump_seg_indices:
            t_a = round(t_cycle_start + key_times[i] * dur_ms)
            t_b = round(t_cycle_start + key_times[i + 1] * dur_ms)
            if 0 <= t_a <= CYCLE_MS:
                _add_bracket(p2_jumps, t_a)
            if 0 <= t_b <= CYCLE_MS:
                _add_bracket(p2_jumps, t_b)

        if is_sparse and dur_ms >= 500:
            for kt in key_times:
                t_k = round(t_cycle_start + kt * dur_ms)
                if 0 < t_k < CYCLE_MS:
                    p4_sparse.add(t_k)


def _merge_breakpoints(
    p1_discont_resets: set[int],
    p2_jumps: set[int],
    p3_resets: set[int],
    p4_sparse: set[int],
) -> list[int]:
    selected: set[int] = {0, 5, 20, CYCLE_MS - 20, CYCLE_MS - 5, CYCLE_MS}
    for bucket in (p1_discont_resets, p2_jumps, p3_resets, p4_sparse):
        if len(selected) >= MAX_BREAKPOINTS:
            break
        remaining = MAX_BREAKPOINTS - len(selected)
        candidates = sorted(bucket - selected)
        if len(candidates) <= remaining:
            selected.update(candidates)
        else:
            # Spread evenly across candidates if a single priority bucket exceeds cap
            step = len(candidates) / remaining
            for idx in range(remaining):
                selected.add(candidates[int(idx * step)])
    return sorted(selected)


def _validate_smil_timing(
    elem: ET.Element,
    value_items: list[str],
) -> tuple[int, Decimal, list[float], list[tuple[float, float, float, float]] | None]:
    _req('from' not in elem.attrib and 'to' not in elem.attrib and 'by' not in elem.attrib,
         'SMIL must use values (forbid from/to/by)')
    _req('additive' not in elem.attrib and 'accumulate' not in elem.attrib,
         'SMIL forbids additive/accumulate')
    _req(elem.get('repeatCount') == 'indefinite', 'SMIL requires repeatCount="indefinite"')
    _req('dur' in elem.attrib, 'SMIL requires dur')
    dur_ms = _parse_dur_ms(elem.attrib['dur'])
    begin_ms = _parse_begin_ms(elem.get('begin'))

    n_vals = len(value_items)
    _req(n_vals >= 2, 'SMIL values requires at least 2 keyframes')

    calc_mode = elem.get('calcMode', 'linear')
    _req(calc_mode in ('linear', 'spline'), f'SMIL calcMode must be linear or spline ({calc_mode!r})')

    if 'keyTimes' in elem.attrib:
        kt_raw = elem.attrib['keyTimes'].split(';')
        _req(len(kt_raw) == n_vals, 'keyTimes length must match values length')
        key_times: list[float] = []
        for item in kt_raw:
            _req(bool(item.strip()), 'keyTimes contains empty entry')
            v = _parse_finite_float(item, 'keyTimes', max_abs=1.0)
            _req(0.0 <= v <= 1.0, f'keyTimes value out of [0,1]: {v}')
            key_times.append(v)
        _req(key_times[0] == 0.0 and key_times[-1] == 1.0, 'keyTimes must start at 0 and end at 1')
        for i in range(len(key_times) - 1):
            _req(key_times[i] <= key_times[i + 1], 'keyTimes must be non-decreasing')
    else:
        key_times = [i / (n_vals - 1) for i in range(n_vals)]

    splines: list[tuple[float, float, float, float]] | None = None
    if calc_mode == 'spline':
        _req('keySplines' in elem.attrib, 'calcMode="spline" requires keySplines')
        sp_raw = elem.attrib['keySplines'].split(';')
        _req(len(sp_raw) == n_vals - 1, 'keySplines length must equal len(values)-1')
        splines = []
        for item in sp_raw:
            _req(bool(item.strip()), 'keySplines contains empty entry')
            nums = _parse_number_list(item, 'keySplines', max_abs=10.0)
            _req(len(nums) == 4, 'each keySplines entry requires 4 numbers')
            x1, y1, x2, y2 = nums
            _req(0.0 <= x1 <= 1.0 and 0.0 <= x2 <= 1.0, 'keySplines x1,x2 must be in [0,1]')
            splines.append((x1, y1, x2, y2))
    else:
        _req('keySplines' not in elem.attrib, 'keySplines only allowed when calcMode="spline"')

    return dur_ms, begin_ms, key_times, splines


def _validate_animate_transform(
    elem: ET.Element,
    parent_tag: str,
    seen_tracks: set[str],
    *,
    p1: set[int],
    p2: set[int],
    p3: set[int],
    p4: set[int],
) -> tuple[dict[str, str], int]:
    _req(parent_tag == 'g' or parent_tag in DRAWABLE_TAGS,
         f'animateTransform not allowed inside <{parent_tag}>')
    _req(len(elem) == 0 and not (elem.text or '').strip(), 'animateTransform must be empty')
    _req(set(elem.attrib) <= ALLOWED_ATTRS_BY_TAG['animateTransform'],
         f'animateTransform disallowed attributes: {sorted(set(elem.attrib) - ALLOWED_ATTRS_BY_TAG["animateTransform"])}')
    _req(elem.get('attributeName') == 'transform', 'animateTransform requires attributeName="transform"')
    _req('transform' not in seen_tracks, f'duplicate transform animation track on <{parent_tag}>')
    seen_tracks.add('transform')

    tr_type = elem.get('type', '')
    _req(tr_type in ('translate', 'rotate', 'scale', 'skewX', 'skewY'),
         f'animateTransform unsupported type {tr_type!r}')
    _req('values' in elem.attrib, 'animateTransform requires values')
    raw_items = elem.attrib['values'].split(';')
    _req(all(bool(it.strip()) for it in raw_items), 'animateTransform values contains empty entry')

    dur_ms, begin_ms, key_times, splines = _validate_smil_timing(elem, raw_items)

    parsed_frames: list[list[float]] = []
    for item in raw_items:
        nums = _parse_number_list(item, f'animateTransform.{tr_type}')
        if tr_type == 'translate':
            _req(len(nums) in (1, 2), 'translate keyframe expects 1 or 2 numbers')
            parsed_frames.append([nums[0], nums[1] if len(nums) == 2 else 0.0])
        elif tr_type == 'rotate':
            _req(len(nums) in (1, 3), 'rotate keyframe expects 1 or 3 numbers')
            parsed_frames.append(nums if len(nums) == 3 else [nums[0], 0.0, 0.0])
        elif tr_type == 'scale':
            _req(len(nums) in (1, 2), 'scale keyframe expects 1 or 2 numbers')
            sx = nums[0]
            sy = nums[1] if len(nums) == 2 else sx
            _req(MIN_SCALE_ABS <= abs(sx) <= MAX_SCALE_ABS and MIN_SCALE_ABS <= abs(sy) <= MAX_SCALE_ABS,
                 'animateTransform scale singular or out of range')
            parsed_frames.append([sx, sy])
        elif tr_type in ('skewX', 'skewY'):
            _req(len(nums) == 1, f'{tr_type} keyframe expects 1 number')
            _req(abs(nums[0]) < MAX_SKEW_DEG, f'{tr_type} crosses ±{MAX_SKEW_DEG}°')
            parsed_frames.append([nums[0]])

    # Ensure neither linear nor spline interpolation pushes scale through singular 0 or skew across ±85°
    if tr_type == 'scale':
        for i in range(len(parsed_frames) - 1):
            a, b = parsed_frames[i], parsed_frames[i + 1]
            for dim in (0, 1):
                _req(a[dim] * b[dim] > 0.0, 'animateTransform scale must not cross singular 0')
    if splines is not None and tr_type in ('skewX', 'skewY', 'scale'):
        for i, (_, y1, _, y2) in enumerate(splines):
            lo, hi = _cubic_bezier_extrema_bounds(y1, y2)
            a, b = parsed_frames[i], parsed_frames[i + 1]
            if tr_type in ('skewX', 'skewY'):
                v_lo = a[0] + (b[0] - a[0]) * lo
                v_hi = a[0] + (b[0] - a[0]) * hi
                _req(abs(v_lo) < MAX_SKEW_DEG and abs(v_hi) < MAX_SKEW_DEG,
                     f'{tr_type} spline overshoot crosses ±{MAX_SKEW_DEG}°')
            else:
                for dim in (0, 1):
                    val_lo = a[dim] + (b[dim] - a[dim]) * lo
                    val_hi = a[dim] + (b[dim] - a[dim]) * hi
                    seg_min = min(a[dim], b[dim], val_lo, val_hi)
                    seg_max = max(a[dim], b[dim], val_lo, val_hi)
                    _req(not (seg_min < MIN_SCALE_ABS and seg_max > -MIN_SCALE_ABS),
                         'scale spline passes near singular 0')

    _collect_anim_breakpoints(
        dur_ms, begin_ms, key_times, parsed_frames,
        is_rotate=(tr_type == 'rotate'),
        p1_discont_resets=p1, p2_jumps=p2, p3_resets=p3, p4_sparse=p4,
    )
    return dict(elem.attrib), len(raw_items) - 1


def _validate_animate(
    elem: ET.Element,
    parent_tag: str,
    seen_tracks: set[str],
    *,
    p1: set[int],
    p2: set[int],
    p3: set[int],
    p4: set[int],
) -> tuple[dict[str, str], int]:
    allowed_targets = ANIMATE_ALLOWED_ATTRS.get(parent_tag)
    _req(allowed_targets is not None, f'animate not allowed inside <{parent_tag}>')
    _req(len(elem) == 0 and not (elem.text or '').strip(), 'animate must be empty')
    _req(set(elem.attrib) <= ALLOWED_ATTRS_BY_TAG['animate'],
         f'animate disallowed attributes: {sorted(set(elem.attrib) - ALLOWED_ATTRS_BY_TAG["animate"])}')

    target_attr = elem.get('attributeName', '')
    _req(target_attr in allowed_targets,
         f'animate attributeName={target_attr!r} not allowed on <{parent_tag}>')
    _req(target_attr not in seen_tracks, f'duplicate animate track for {target_attr!r} on <{parent_tag}>')
    seen_tracks.add(target_attr)

    _req('values' in elem.attrib, 'animate requires values')
    raw_items = elem.attrib['values'].split(';')
    _req(all(bool(it.strip()) for it in raw_items), 'animate values contains empty entry')

    dur_ms, begin_ms, key_times, _ = _validate_smil_timing(elem, raw_items)

    parsed_frames: list[list[float]] = []
    if target_attr == 'd':
        expected_cmds: list[str] | None = None
        for idx, item in enumerate(raw_items):
            cmds, nums = _parse_path_data(item, allow_arcs=False, max_commands=MAX_ANIMATED_PATH_COMMANDS)
            if expected_cmds is None:
                expected_cmds = cmds
            else:
                _req(cmds == expected_cmds, f'animated d keyframe {idx} topology mismatch')
            parsed_frames.append(nums)
    elif target_attr == 'points':
        expected_len: int | None = None
        for idx, item in enumerate(raw_items):
            nums = _parse_points(item, f'animate.points[{idx}]')
            if expected_len is None:
                expected_len = len(nums)
            else:
                _req(len(nums) == expected_len, f'animated points keyframe {idx} point count mismatch')
            parsed_frames.append(nums)
    else:
        for idx, item in enumerate(raw_items):
            v = _parse_finite_float(item, f'animate.{target_attr}[{idx}]')
            if target_attr in NONNEGATIVE_ANIMATE_ATTRS:
                _req(v >= 0.0, f'animate.{target_attr} must be non-negative')
            parsed_frames.append([v])

    _collect_anim_breakpoints(
        dur_ms, begin_ms, key_times, parsed_frames,
        is_rotate=False,
        p1_discont_resets=p1, p2_jumps=p2, p3_resets=p3, p4_sparse=p4,
    )
    return dict(elem.attrib), len(raw_items) - 1


def _validate_html_envelope(root: ET.Element) -> ET.Element:
    _req(root.tag == 'html', 'root element must be <html>')
    _req(not (root.text or '').strip(), 'unexpected text directly inside <html>')
    for k, v in root.attrib.items():
        _req(k == 'lang' and bool(LANG_RE.fullmatch(v.strip())), f'disallowed attribute on <html>: {k}')

    children = list(root)
    tags = [c.tag for c in children]
    _req(tags in (['body'], ['head', 'body']), 'HTML structure must be html > [head] + body')
    for c in children:
        _req(not (c.tail or '').strip(), 'unexpected text between HTML top-level elements')

    if tags[0] == 'head':
        head = children[0]
        _req(not head.attrib, 'head must not have attributes')
        _req(not (head.text or '').strip(), 'unexpected text directly inside <head>')
        for hc in head:
            _req(hc.tag in ('meta', 'title'), f'disallowed tag inside <head>: {hc.tag}')
            _req(len(hc) == 0, f'<{hc.tag}> must not have child elements')
            _req(not (hc.tail or '').strip(), 'unexpected text inside <head>')
            if hc.tag == 'meta':
                _req(set(hc.attrib) <= {'charset'}, f'disallowed attribute on <meta>: {sorted(hc.attrib)}')
                if 'charset' in hc.attrib:
                    _req(hc.attrib['charset'].strip().lower() == 'utf-8', 'meta charset must be utf-8')
                _req(not (hc.text or '').strip(), '<meta> must be empty')
            else:
                _req(not hc.attrib, '<title> must not have attributes')

    body = children[-1]
    for k, v in body.attrib.items():
        if k == 'style':
            _req(bool(BODY_STYLE_RE.fullmatch(v)), 'body style only allows margin:0')
        elif k == 'lang':
            _req(bool(LANG_RE.fullmatch(v.strip())), 'invalid lang on <body>')
        else:
            raise _ValidationError(f'disallowed attribute on <body>: {k}')
    _req(not (body.text or '').strip(), 'unexpected text inside <body>')
    _req(len(body) == 1 and body[0].tag == SVG + 'svg', 'body must contain a single direct child <svg>')
    svg = body[0]
    _req(not (svg.tail or '').strip(), 'unexpected text after <svg>')
    return svg


def _validate_presentation_attr(
    key: str,
    val: str,
    referenced_gradients: list[str],
) -> str:
    s = val.strip()
    if key in ('fill', 'stroke'):
        return _validate_color(s, key, allow_none=True, allow_url=True, referenced_gradients=referenced_gradients)
    if key == 'stroke-width':
        _parse_length(s, 'stroke-width', allow_pct=False, non_negative=True, max_abs=1200.0)
        return s
    if key == 'stroke-linecap':
        _req(s in ('butt', 'round', 'square'), f'invalid stroke-linecap {val!r}')
        return s
    if key == 'stroke-linejoin':
        _req(s in ('miter', 'round', 'bevel'), f'invalid stroke-linejoin {val!r}')
        return s
    if key == 'stroke-miterlimit':
        v = _parse_finite_float(s, 'stroke-miterlimit', max_abs=1000.0)
        _req(v >= 1.0, 'stroke-miterlimit must be >= 1')
        return s
    if key == 'stroke-dasharray':
        if s.lower() == 'none':
            return 'none'
        nums = _parse_number_list(s, 'stroke-dasharray', max_abs=10000.0)
        _req(1 <= len(nums) <= 64 and all(v >= 0.0 for v in nums), 'invalid stroke-dasharray')
        return s
    if key == 'stroke-dashoffset':
        _parse_length(s, 'stroke-dashoffset', allow_pct=False, non_negative=False, max_abs=MAX_COORD)
        return s
    if key == 'fill-rule':
        _req(s in ('nonzero', 'evenodd'), f'invalid fill-rule {val!r}')
        return s
    if key == 'vector-effect':
        _req(s in ('none', 'non-scaling-stroke'), f'invalid vector-effect {val!r}')
        return s
    raise _ValidationError(f'unexpected presentation attribute {key!r}')


def _validate_and_rebuild_svg_attrs(
    tag: str,
    elem: ET.Element,
    *,
    is_root: bool,
    in_defs: bool,
    seen_ids: set[str],
    defined_gradients: set[str],
    referenced_gradients: list[str],
) -> dict[str, str]:
    allowed = ALLOWED_ATTRS_BY_TAG[tag]
    clean: dict[str, str] = {}

    for key, val in elem.attrib.items():
        _req(bool(re.fullmatch(r'[a-zA-Z][-a-zA-Z0-9]*', key)), f'disallowed attribute name {key!r}')
        _req(not key.lower().startswith('on'), f'event handler forbidden: {key!r}')
        _req(key in allowed, f'disallowed attribute {key!r} on <{tag}>')

        if key == 'id':
            s = val.strip()
            _req(bool(ID_RE.fullmatch(s)), f'invalid id {val!r}')
            _req(s not in seen_ids, f'duplicate id {s!r}')
            if s in ROLE_ID_SET:
                _req(not is_root and not in_defs and (tag == 'g' or tag in DRAWABLE_TAGS),
                     f'role id {s!r} must be on <g> or drawable element outside <defs>')
            seen_ids.add(s)
            if tag in ('linearGradient', 'radialGradient'):
                defined_gradients.add(s)
            clean['id'] = s
        elif key in ('aria-label', 'role'):
            _req(len(val) <= 256 and '<' not in val and '>' not in val, f'invalid {key}')
            clean[key] = val
        elif key in PRESENTATION_ATTRS:
            clean[key] = _validate_presentation_attr(key, val, referenced_gradients)
        elif key == 'transform':
            _req(not is_root, 'root <svg> must not have transform')
            checked = _validate_transform_list(val, 'transform')
            if checked is not None:
                clean['transform'] = checked
        elif key == 'gradientTransform':
            checked = _validate_transform_list(val, 'gradientTransform')
            if checked is not None:
                clean['gradientTransform'] = checked
        elif key == 'viewBox':
            norm = WS_RE.sub(' ', val.strip())
            _req(norm == f'0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}',
                 f'svg viewBox must be "0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}"')
            clean['viewBox'] = norm
        elif key == 'width' and is_root:
            _req(val.strip() == str(CANVAS_WIDTH), f'svg width must be "{CANVAS_WIDTH}"')
            clean['width'] = str(CANVAS_WIDTH)
        elif key == 'height' and is_root:
            _req(val.strip() == str(CANVAS_HEIGHT), f'svg height must be "{CANVAS_HEIGHT}"')
            clean['height'] = str(CANVAS_HEIGHT)
        elif key == 'preserveAspectRatio':
            norm = WS_RE.sub(' ', val.strip())
            _req(bool(PRESERVE_ASPECT_RATIO_RE.fullmatch(norm)), f'invalid preserveAspectRatio {val!r}')
            clean['preserveAspectRatio'] = norm
        elif key == 'd':
            _parse_path_data(val, allow_arcs=True)
            clean['d'] = val.strip()
        elif key == 'pathLength':
            v = _parse_finite_float(val, 'pathLength')
            _req(v > 0.0, 'pathLength must be positive')
            clean['pathLength'] = val.strip()
        elif key == 'points':
            _parse_points(val)
            clean['points'] = val.strip()
        elif key in ('x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'fx', 'fy'):
            _parse_length(val, f'{tag}.{key}', allow_pct=True, non_negative=False)
            clean[key] = val.strip()
        elif key in ('width', 'height', 'r', 'rx', 'ry', 'fr'):
            _parse_length(val, f'{tag}.{key}', allow_pct=True, non_negative=True)
            clean[key] = val.strip()
        elif key == 'gradientUnits':
            s = val.strip()
            _req(s in ('userSpaceOnUse', 'objectBoundingBox'), f'invalid gradientUnits {val!r}')
            clean['gradientUnits'] = s
        elif key == 'spreadMethod':
            s = val.strip()
            _req(s in ('pad', 'reflect', 'repeat'), f'invalid spreadMethod {val!r}')
            clean['spreadMethod'] = s
        elif key == 'offset':
            s = val.strip()
            if s.endswith('%'):
                v = _parse_finite_float(s[:-1], 'stop.offset', max_abs=100.0)
                _req(0.0 <= v <= 100.0, 'stop offset percentage out of [0%, 100%]')
            else:
                v = _parse_finite_float(s, 'stop.offset', max_abs=1.0)
                _req(0.0 <= v <= 1.0, 'stop offset out of [0, 1]')
            clean['offset'] = s
        elif key == 'stop-color':
            clean['stop-color'] = _validate_color(
                val, 'stop-color', allow_none=False, allow_url=False,
                referenced_gradients=referenced_gradients,
            )
        else:
            raise _ValidationError(f'unhandled attribute {key!r} on <{tag}>')

    if is_root:
        _req('viewBox' in clean and 'width' in clean and 'height' in clean,
             'root <svg> requires viewBox="0 0 1200 900", width="1200", height="900"')
    elif tag == 'path':
        # Allow missing d only if animated via <animate attributeName="d">
        if 'd' not in clean:
            has_anim_d = any(
                c.tag == SVG + 'animate' and c.get('attributeName') == 'd'
                for c in elem
            )
            _req(has_anim_d, '<path> requires d attribute')
    elif tag in ('polygon', 'polyline'):
        if 'points' not in clean:
            has_anim_pts = any(
                c.tag == SVG + 'animate' and c.get('attributeName') == 'points'
                for c in elem
            )
            _req(has_anim_pts, f'<{tag}> requires points attribute')
    elif tag in ('linearGradient', 'radialGradient'):
        _req('id' in clean, f'<{tag}> requires id attribute')
    elif tag == 'stop':
        _req('stop-color' in clean, '<stop> requires stop-color')

    return clean


def _serialize_svg(elem: ET.Element) -> bytes:
    """Deterministically serialize a sanitized SVG Element tree with default SVG xmlns."""
    parts: list[str] = []

    def emit(node: ET.Element, is_root: bool) -> None:
        tag = node.tag
        if not tag.startswith(SVG):
            raise _ValidationError(f'unexpected tag during serialization: {tag!r}')
        local = tag[len(SVG):]
        attrs_out: list[str] = []
        if is_root:
            attrs_out.append(f'xmlns={_xml_quoteattr(SVG_NS)}')
        for k, v in node.attrib.items():
            attrs_out.append(f'{k}={_xml_quoteattr(v)}')
        attr_str = (' ' + ' '.join(attrs_out)) if attrs_out else ''
        text = node.text or ''
        if len(node) == 0 and not text:
            parts.append(f'<{local}{attr_str}/>')
            return
        parts.append(f'<{local}{attr_str}>')
        if text:
            parts.append(_xml_escape(text))
        for child in node:
            emit(child, False)
        parts.append(f'</{local}>')

    emit(elem, True)
    return ''.join(parts).encode('utf-8')


def sanitize_and_preflight(raw: bytes) -> PreflightResult:
    """Validate and sanitize a PPM v1 HTML/SVG submission without executing it."""
    if not isinstance(raw, (bytes, bytearray)):
        return _fail('input must be bytes')
    raw_bytes = bytes(raw)
    if not (0 < len(raw_bytes) <= MAX_FILE_BYTES):
        return _fail(f'HTML size must be in (0, {MAX_FILE_BYTES}] bytes')

    try:
        text = raw_bytes.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        return _fail(f'invalid UTF-8: {exc}')

    if '<?' in text:
        return _fail('processing instructions (<?) are forbidden')

    # Strip at most one leading HTML5 doctype declaration
    body_text = re.sub(r'^\s*<!doctype\s+html\s*>', '', text, count=1, flags=re.I)
    no_comments = re.sub(r'<!--(?:(?!-->).)*-->', '', body_text, flags=re.S)
    if '<!' in no_comments:
        return _fail('markup declarations (<!) are forbidden')

    try:
        root = ET.fromstring(body_text)
    except ET.ParseError as exc:
        return _fail(f'XML parse error: {exc}')

    # Measure total document elements and max depth before deep walking
    elem_count = 0
    max_depth = 0
    stack: list[tuple[ET.Element, int]] = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        elem_count += 1
        if elem_count > MAX_ELEMENTS:
            return _fail(f'element count exceeds limit {MAX_ELEMENTS}')
        if depth > MAX_DEPTH:
            return _fail(f'nesting depth exceeds limit {MAX_DEPTH}')
        if depth > max_depth:
            max_depth = depth
        for child in node:
            stack.append((child, depth + 1))

    try:
        raw_svg = _validate_html_envelope(root)

        seen_ids: set[str] = set()
        defined_gradients: set[str] = set()
        referenced_gradients: list[str] = []
        role_leaf_map: dict[str, list[str]] = {r: [] for r in ROLE_IDS}
        found_roles: set[str] = set()
        rim_under_wheel = False

        leaf_counter = 0
        anim_counter = 0
        segment_counter = 0

        p1_discont_resets: set[int] = set()
        p2_jumps: set[int] = set()
        p3_resets: set[int] = set()
        p4_sparse: set[int] = set()

        def walk_svg(
            src: ET.Element,
            *,
            parent_tag: str | None,
            in_defs: bool,
            current_role: str | None,
            under_wheel: bool,
        ) -> tuple[ET.Element, ET.Element]:
            nonlocal leaf_counter, anim_counter, segment_counter, rim_under_wheel

            _req(src.tag.startswith(SVG), f'unexpected non-SVG tag {src.tag!r}')
            local = src.tag[len(SVG):]
            _req(local in ALLOWED_SVG_TAGS, f'disallowed SVG tag <{local}>')

            is_root = parent_tag is None
            if is_root:
                _req(local == 'svg', 'expected root <svg>')
            else:
                _req(local != 'svg', 'nested <svg> is forbidden')

            # Parent-child structural whitelist
            if local == 'defs':
                _req(parent_tag in ('svg', 'g') and not in_defs, '<defs> only allowed under <svg> or <g>')
            elif local in ('linearGradient', 'radialGradient'):
                _req(parent_tag == 'defs', f'<{local}> only allowed inside <defs>')
            elif local == 'stop':
                _req(parent_tag in ('linearGradient', 'radialGradient'), '<stop> only allowed inside gradients')
            elif local in ('g',) or local in DRAWABLE_TAGS:
                _req(not in_defs, f'<{local}> not allowed inside <defs>')
                _req(parent_tag in ('svg', 'g'), f'<{local}> only allowed under <svg> or <g>')
            elif local == 'desc':
                _req(parent_tag not in ('stop', 'desc', 'animate', 'animateTransform'),
                     f'<desc> not allowed inside <{parent_tag}>')

            if local != 'desc':
                _req(not (src.text or '').strip(), f'unexpected text inside <{local}>')

            clean_attrs = _validate_and_rebuild_svg_attrs(
                local,
                src,
                is_root=is_root,
                in_defs=in_defs,
                seen_ids=seen_ids,
                defined_gradients=defined_gradients,
                referenced_gradients=referenced_gradients,
            )

            elem_id = clean_attrs.get('id')
            next_role = elem_id if elem_id in ROLE_ID_SET else current_role
            if elem_id in ROLE_ID_SET:
                found_roles.add(elem_id)
                if elem_id == 'rim' and under_wheel:
                    rim_under_wheel = True
            next_under_wheel = under_wheel or (elem_id == 'wheel')
            next_in_defs = in_defs or (local == 'defs')

            clean_el = ET.Element(SVG + local, clean_attrs)
            inst_attrs = dict(clean_attrs)
            if local in DRAWABLE_TAGS:
                leaf_counter += 1
                uid = f'ppm-leaf-{leaf_counter:04d}'
                owner = next_role if next_role is not None else OTHER_ROLE
                inst_attrs['data-ppm-uid'] = uid
                inst_attrs['data-ppm-role'] = owner
                if owner != OTHER_ROLE:
                    role_leaf_map[owner].append(uid)
            inst_el = ET.Element(SVG + local, inst_attrs)

            if local == 'desc':
                _req(len(src) == 0, '<desc> must not have child elements')
                if src.text:
                    clean_el.text = src.text
                    inst_el.text = src.text
                return clean_el, inst_el

            if local == 'stop':
                _req(len(src) == 0, '<stop> must not have child elements')
                return clean_el, inst_el

            seen_tracks: set[str] = set()
            stop_count = 0

            for child in src:
                _req(not (child.tail or '').strip(), f'unexpected text inside <{local}>')
                _req(child.tag.startswith(SVG), f'unexpected non-SVG tag {child.tag!r}')
                c_local = child.tag[len(SVG):]

                if c_local == 'animateTransform':
                    anim_counter += 1
                    _req(anim_counter <= MAX_ANIMATIONS, f'animation count exceeds limit {MAX_ANIMATIONS}')
                    a_attrs, n_segs = _validate_animate_transform(
                        child, local, seen_tracks,
                        p1=p1_discont_resets, p2=p2_jumps, p3=p3_resets, p4=p4_sparse,
                    )
                    segment_counter += n_segs
                    _req(segment_counter <= MAX_KEYFRAME_SEGMENTS,
                         f'total keyframe segments exceeds limit {MAX_KEYFRAME_SEGMENTS}')
                    clean_el.append(ET.Element(SVG + 'animateTransform', a_attrs))
                    inst_el.append(ET.Element(SVG + 'animateTransform', dict(a_attrs)))
                elif c_local == 'animate':
                    anim_counter += 1
                    _req(anim_counter <= MAX_ANIMATIONS, f'animation count exceeds limit {MAX_ANIMATIONS}')
                    a_attrs, n_segs = _validate_animate(
                        child, local, seen_tracks,
                        p1=p1_discont_resets, p2=p2_jumps, p3=p3_resets, p4=p4_sparse,
                    )
                    segment_counter += n_segs
                    _req(segment_counter <= MAX_KEYFRAME_SEGMENTS,
                         f'total keyframe segments exceeds limit {MAX_KEYFRAME_SEGMENTS}')
                    clean_el.append(ET.Element(SVG + 'animate', a_attrs))
                    inst_el.append(ET.Element(SVG + 'animate', dict(a_attrs)))
                else:
                    if c_local == 'stop':
                        stop_count += 1
                    c_clean, c_inst = walk_svg(
                        child,
                        parent_tag=local,
                        in_defs=next_in_defs,
                        current_role=next_role,
                        under_wheel=next_under_wheel,
                    )
                    clean_el.append(c_clean)
                    inst_el.append(c_inst)

            if local in ('linearGradient', 'radialGradient'):
                _req(stop_count >= 1, f'<{local}> requires at least one <stop>')

            return clean_el, inst_el

        clean_svg, inst_svg = walk_svg(
            raw_svg,
            parent_tag=None,
            in_defs=False,
            current_role=None,
            under_wheel=False,
        )

        # Verify all referenced gradients exist in <defs>
        missing_grads = sorted(set(referenced_gradients) - defined_gradients)
        _req(not missing_grads, f'undefined gradient reference(s): {", ".join(missing_grads)}')

        # Verify all 16 mandatory role IDs exist outside <defs>
        missing_roles = [r for r in ROLE_IDS if r not in found_roles]
        _req(not missing_roles, f'missing mandatory role ID(s): {", ".join(missing_roles)}')

        # Verify rim is a descendant of wheel
        _req(rim_under_wheel, 'role "rim" must be a descendant of "wheel"')

        # Verify every role owns at least 1 leaf drawable via nearest-role-ancestor ownership
        empty_roles = [r for r in ROLE_IDS if not role_leaf_map[r]]
        _req(not empty_roles, f'role(s) own no drawable leaves: {", ".join(empty_roles)}')

        canonical_svg_bytes = _serialize_svg(clean_svg)
        instrumented_svg_bytes = _serialize_svg(inst_svg)

        breakpoints = _merge_breakpoints(
            p1_discont_resets, p2_jumps, p3_resets, p4_sparse,
        )
        stats = {
            'elements': elem_count,
            'animations': anim_counter,
            'drawables': leaf_counter,
            'keyframe_segments': segment_counter,
            'max_depth': max_depth,
            'bytes': len(raw_bytes),
        }

        return PreflightResult(
            ok=True,
            error=None,
            svg_root=clean_svg,
            canonical_svg_bytes=canonical_svg_bytes,
            instrumented_svg_bytes=instrumented_svg_bytes,
            role_leaf_map=role_leaf_map,
            breakpoint_times_ms=breakpoints,
            stats=stats,
        )
    except _ValidationError as exc:
        return _fail(str(exc))


def check_html(raw: bytes) -> ET.Element:
    """Validate raw HTML/SVG bytes and return the sanitized SVG root element, or raise ValueError."""
    res = sanitize_and_preflight(raw)
    if not res.ok or res.svg_root is None:
        raise ValueError(res.error or 'invalid HTML')
    return res.svg_root
