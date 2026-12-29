"""Comprehensive Layer A unit tests for svg_v1.py and paired calibration fixtures."""
from __future__ import annotations

import dataclasses
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / 'scripts', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import svg_v1
from svg_v1 import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    CYCLE_MS,
    OTHER_ROLE,
    PINNED_CHROMIUM_REVISION,
    PINNED_PLAYWRIGHT_VERSION,
    ROLE_IDS,
    SVG,
    PreflightResult,
    check_html,
    sanitize_and_preflight,
)
from fixtures.generate_fixtures import FIXTURES, build_scene

FIXTURE_DIR = ROOT / 'fixtures' / 'v1'


def minimal_valid_html(
    *,
    head: str = '',
    html_attrs: str = '',
    body_attrs: str = ' style="margin:0"',
    svg_attrs: str = 'xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900"',
    defs: str = '',
    extra_svg: str = '',
    omit_role: str | None = None,
    rim_outside_wheel: bool = False,
    wheel_extra: str = '<line x1="600" y1="680" x2="600" y2="565" stroke="#111" stroke-width="4"/>',
    rim_tag: str = '<circle id="rim" cx="600" cy="680" r="115" fill="none" stroke="#111" stroke-width="8"/>',
    prefix: str = '<!doctype html>',
) -> bytes:
    roles: dict[str, str] = {
        'ground': '<g id="ground"><rect x="0" y="795" width="1200" height="105" fill="#475569"/></g>',
        'wheel': f'<g id="wheel">{"" if rim_outside_wheel else rim_tag}{wheel_extra}</g>',
        'body': '<g id="body"><ellipse cx="600" cy="460" rx="80" ry="60" fill="#fdf6e3"/></g>',
        'bill': '<path id="bill" d="M660 420 L760 440 L660 470 Z" fill="#f59e0b"/>',
        'leg-left': '<path id="leg-left" d="M585 520 L625 600 L555 680" fill="none" stroke="#b45309" stroke-width="12"/>',
        'leg-right': '<path id="leg-right" d="M610 520 L650 600 L645 680" fill="none" stroke="#d97706" stroke-width="12"/>',
        'foot-left': '<rect id="foot-left" x="540" y="672" width="32" height="10" fill="#ea580c"/>',
        'foot-right': '<rect id="foot-right" x="630" y="672" width="32" height="10" fill="#f97316"/>',
        'pedal-left': '<rect id="pedal-left" x="540" y="680" width="32" height="10" fill="#0f766e"/>',
        'pedal-right': '<rect id="pedal-right" x="630" y="680" width="32" height="10" fill="#0e7490"/>',
        'wing-left': '<path id="wing-left" d="M550 430 L420 400 L440 440 Z" fill="#64748b"/>',
        'wing-right': '<path id="wing-right" d="M650 430 L780 400 L760 440 Z" fill="#94a3b8"/>',
        'ball-red': '<circle id="ball-red" cx="450" cy="200" r="18" fill="#ef4444"/>',
        'ball-yellow': '<circle id="ball-yellow" cx="600" cy="150" r="18" fill="#facc15"/>',
        'ball-blue': '<circle id="ball-blue" cx="750" cy="220" r="18" fill="#2563eb"/>',
    }
    if omit_role == 'rim':
        roles['wheel'] = f'<g id="wheel">{wheel_extra}</g>'
    elif omit_role is not None:
        roles.pop(omit_role, None)

    rim_str = rim_tag if (rim_outside_wheel and omit_role != 'rim') else ''
    body_svg = (
        f'{defs}<rect x="0" y="0" width="1200" height="795" fill="#87ceeb"/>'
        + ''.join(roles.values())
        + rim_str
        + extra_svg
    )
    return (
        f'{prefix}<html{html_attrs}>{head}<body{body_attrs}>'
        f'<svg {svg_attrs}>{body_svg}</svg></body></html>'
    ).encode('utf-8')


class ContractTests(unittest.TestCase):
    def test_exported_constants_and_dataclass(self):
        self.assertEqual(SVG, '{http://www.w3.org/2000/svg}')
        self.assertEqual(
            ROLE_IDS,
            (
                'body', 'bill', 'leg-left', 'leg-right', 'foot-left', 'foot-right',
                'wing-left', 'wing-right', 'wheel', 'rim', 'pedal-left', 'pedal-right',
                'ground', 'ball-red', 'ball-yellow', 'ball-blue',
            ),
        )
        self.assertEqual(CYCLE_MS, 6000)
        self.assertEqual(CANVAS_WIDTH, 1200)
        self.assertEqual(CANVAS_HEIGHT, 900)
        self.assertEqual(PINNED_PLAYWRIGHT_VERSION, '1.63.0')
        self.assertEqual(PINNED_CHROMIUM_REVISION, '1243')
        self.assertTrue(dataclasses.is_dataclass(PreflightResult))
        field_names = [f.name for f in dataclasses.fields(PreflightResult)]
        self.assertEqual(
            field_names,
            [
                'ok', 'error', 'svg_root', 'canonical_svg_bytes',
                'instrumented_svg_bytes', 'role_leaf_map', 'breakpoint_times_ms', 'stats',
            ],
        )

    def test_minimal_valid_and_check_html(self):
        raw = minimal_valid_html(
            head='<head><meta charset="utf-8"/><title>Pelican</title></head>',
            html_attrs=' lang="en"',
        )
        res = sanitize_and_preflight(raw)
        self.assertTrue(res.ok, res.error)
        self.assertIsNone(res.error)
        self.assertIsNotNone(res.svg_root)
        self.assertIsNotNone(res.canonical_svg_bytes)
        self.assertIsNotNone(res.instrumented_svg_bytes)
        self.assertEqual(set(res.role_leaf_map.keys()), set(ROLE_IDS))
        self.assertTrue(all(len(v) >= 1 for v in res.role_leaf_map.values()))
        # Canonical bytes have clean default xmlns and no internal data-ppm attrs
        self.assertTrue(res.canonical_svg_bytes.startswith(b'<svg xmlns="http://www.w3.org/2000/svg"'))
        self.assertNotIn(b'ns0:', res.canonical_svg_bytes)
        self.assertNotIn(b'data-ppm-uid', res.canonical_svg_bytes)
        self.assertNotIn(b'data-ppm-role', res.canonical_svg_bytes)
        # Instrumented bytes include data-ppm-uid + data-ppm-role for all leaves including __other__
        self.assertIn(b'data-ppm-uid=', res.instrumented_svg_bytes)
        self.assertIn(f'data-ppm-role="{OTHER_ROLE}"'.encode('utf-8'), res.instrumented_svg_bytes)
        self.assertNotIn(b'ns0:', res.instrumented_svg_bytes)

        root = check_html(raw)
        self.assertEqual(root.tag, SVG + 'svg')
        with self.assertRaises(ValueError):
            check_html(b'<html><body></body></html>')


class StructureAndSecurityTests(unittest.TestCase):
    def test_file_size_encoding_and_declarations(self):
        self.assertFalse(sanitize_and_preflight(b'').ok)
        self.assertFalse(sanitize_and_preflight(b' ' * 512001).ok)
        self.assertFalse(sanitize_and_preflight(b'\xff\xfe<html/>').ok)
        # UTF-8 BOM accepted
        self.assertTrue(sanitize_and_preflight(b'\xef\xbb\xbf' + minimal_valid_html()).ok)
        # XML comments accepted and stripped from canonical bytes
        with_comment = minimal_valid_html(extra_svg='<!-- harmless comment -->')
        res = sanitize_and_preflight(with_comment)
        self.assertTrue(res.ok, res.error)
        self.assertNotIn(b'harmless comment', res.canonical_svg_bytes)
        # Forbidden declarations & PIs
        for bad_prefix in (
            '<?xml version="1.0"?>',
            '<?xml-stylesheet href="a.css"?>',
            '<!doctype html><!doctype html>',
            '<!DOCTYPE html [<!ENTITY x "y">]>',
        ):
            with self.subTest(prefix=bad_prefix):
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(prefix=bad_prefix)).ok)
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg='<![CDATA[x]]>')).ok)

    def test_html_envelope_and_svg_root_rules(self):
        self.assertTrue(sanitize_and_preflight(minimal_valid_html(body_attrs=' style="margin: 0px;"')).ok)
        self.assertTrue(sanitize_and_preflight(minimal_valid_html(body_attrs='')).ok)
        for bad_body in (
            ' style="background:#fff"',
            ' style="margin:0;padding:0"',
            ' onclick="alert(1)"',
            ' id="b"',
        ):
            with self.subTest(body=bad_body):
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(body_attrs=bad_body)).ok)
        # Head restrictions
        self.assertFalse(sanitize_and_preflight(
            minimal_valid_html(head='<head><meta name="viewport" content="width=device-width"/></head>')
        ).ok)
        self.assertFalse(sanitize_and_preflight(
            minimal_valid_html(head='<head><style>body{margin:0}</style></head>')
        ).ok)
        # Root svg viewBox/width/height/transform & nested svg
        self.assertFalse(sanitize_and_preflight(
            minimal_valid_html(svg_attrs='xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 600 450"')
        ).ok)
        self.assertFalse(sanitize_and_preflight(
            minimal_valid_html(svg_attrs='xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900" transform="translate(10,0)"')
        ).ok)
        self.assertFalse(sanitize_and_preflight(
            minimal_valid_html(extra_svg='<svg width="100" height="100" viewBox="0 0 100 100"/>')
        ).ok)

    def test_budgets_elements_and_depth(self):
        # > 3000 elements rejected
        many = '<rect x="0" y="0" width="1" height="1" fill="#000"/>' * 2990
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=many)).ok)
        # Depth > 40 rejected
        deep = '<g>' * 40 + '<circle cx="1" cy="1" r="1" fill="#000"/>' + '</g>' * 40
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=deep)).ok)
        # Depth <= 40 accepted (html=0, body=1, svg=2, 30 g's -> circle at 33 <= 40)
        ok_deep = '<g>' * 30 + '<circle cx="1" cy="1" r="1" fill="#000"/>' + '</g>' * 30
        self.assertTrue(sanitize_and_preflight(minimal_valid_html(extra_svg=ok_deep)).ok)

    def test_banned_tags_and_attributes(self):
        banned_snippets = [
            '<script>alert(1)</script>',
            '<style>.a{fill:red}</style>',
            '<use href="#body"/>',
            '<filter id="f"/>',
            '<image href="https://example.com/a.png" width="10" height="10"/>',
            '<foreignObject width="10" height="10"/>',
            '<text x="10" y="10">hi</text>',
            '<clipPath id="cp"><rect width="10" height="10"/></clipPath>',
            '<mask id="mk"><rect width="10" height="10"/></mask>',
            '<rect width="10" height="10" fill="#000"><set attributeName="x" to="5"/></rect>',
            '<circle cx="10" cy="10" r="5" fill="#000"><animateMotion path="M0 0 L10 10" dur="6s" repeatCount="indefinite"/></circle>',
            '<rect width="10" height="10" fill="#000" onclick="x()"/>',
            '<rect width="10" height="10" fill="#000" display="none"/>',
            '<rect width="10" height="10" fill="#000" visibility="hidden"/>',
            '<rect width="10" height="10" fill="#000" opacity="0.5"/>',
            '<rect width="10" height="10" fill="#000" fill-opacity="0.5"/>',
            '<rect width="10" height="10" fill="#000" stroke="#111" stroke-opacity="0.5"/>',
            '<rect width="10" height="10" fill="#000" clip-path="url(#cp)"/>',
            '<rect width="10" height="10" fill="#000" mask="url(#mk)"/>',
            '<rect width="10" height="10" fill="#000" style="fill:red"/>',
            '<rect width="10" height="10" fill="#000" href="https://example.com"/>',
            '<rect xmlns:xlink="http://www.w3.org/1999/xlink" width="10" height="10" fill="#000" xlink:href="#body"/>',
            '<g xml:base="https://evil.example/"><circle cx="5" cy="5" r="2" fill="#000"/></g>',
            '<defs><linearGradient id="g"><stop offset="0" stop-color="#000" stop-opacity="0.5"/></linearGradient></defs>',
            '<defs><linearGradient id="g1"><stop offset="0" stop-color="#000"/></linearGradient>'
            '<linearGradient id="g2" href="#g1"/></defs>',
        ]
        for snippet in banned_snippets:
            with self.subTest(snippet=snippet):
                res = sanitize_and_preflight(minimal_valid_html(extra_svg=snippet))
                self.assertFalse(res.ok, f'Should have rejected: {snippet}')

    def test_colors_and_gradients(self):
        valid_defs = (
            '<defs>'
            '<linearGradient id="skyGrad" x1="0%" y1="0%" x2="0%" y2="100%">'
            '<stop offset="0%" stop-color="#87ceeb"/><stop offset="100%" stop-color="rgb(220, 240, 255)"/>'
            '</linearGradient>'
            '<radialGradient id="ballGrad" cx="35%" cy="35%" r="65%">'
            '<stop offset="0" stop-color="white"/><stop offset="1" stop-color="crimson"/>'
            '</radialGradient>'
            '</defs>'
        )
        valid_shapes = (
            '<rect x="0" y="0" width="10" height="10" fill="url(#skyGrad)" stroke="none"/>'
            '<circle cx="20" cy="20" r="5" fill="url(#ballGrad)" stroke="#abc"/>'
            '<circle cx="40" cy="20" r="5" fill="rgb(50%, 25%, 10%)" stroke="rebeccapurple"/>'
        )
        res = sanitize_and_preflight(minimal_valid_html(defs=valid_defs, extra_svg=valid_shapes))
        self.assertTrue(res.ok, res.error)

        invalid_colors = [
            '<rect width="10" height="10" fill="transparent"/>',
            '<rect width="10" height="10" fill="currentColor"/>',
            '<rect width="10" height="10" fill="rgba(255,0,0,0.5)"/>',
            '<rect width="10" height="10" fill="rgb(255 0 0 / 0.5)"/>',
            '<rect width="10" height="10" fill="#ffff"/>',
            '<rect width="10" height="10" fill="#ff000080"/>',
            '<rect width="10" height="10" fill="hsla(0,100%,50%,0.5)"/>',
            '<rect width="10" height="10" fill="url(#missingGrad)"/>',
            '<rect width="10" height="10" fill="url(https://evil.example/a#g)"/>',
            '<defs><linearGradient id="g"><stop offset="0" stop-color="none"/></linearGradient></defs>',
            '<defs><linearGradient id="g"><stop offset="0" stop-color="transparent"/></linearGradient></defs>',
        ]
        for snippet in invalid_colors:
            with self.subTest(snippet=snippet):
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=snippet)).ok)

    def test_static_transform_validation(self):
        good = '<g transform="translate(10,-20) rotate(30 100 100) scale(-1, 1.5) skewX(45) matrix(1 0 0 1 5 5)"><circle cx="0" cy="0" r="5" fill="#111"/></g>'
        self.assertTrue(sanitize_and_preflight(minimal_valid_html(extra_svg=good)).ok)
        for bad_tr in (
            'scale(0)',
            'scale(1, 0.0001)',
            'skewX(85)',
            'skewY(-86)',
            'matrix(1, 0, 0, 0, 10, 10)',
            'unknown(10)',
        ):
            with self.subTest(transform=bad_tr):
                s = f'<g transform="{bad_tr}"><circle cx="0" cy="0" r="5" fill="#111"/></g>'
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=s)).ok)


class RoleOwnershipTests(unittest.TestCase):
    def test_all_16_roles_required_and_rim_under_wheel(self):
        for role in ROLE_IDS:
            with self.subTest(missing=role):
                res = sanitize_and_preflight(minimal_valid_html(omit_role=role))
                self.assertFalse(res.ok)
        # rim outside wheel must fail
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(rim_outside_wheel=True)).ok)
        # rim as <path> (non-circle) inside wheel must succeed
        res = sanitize_and_preflight(minimal_valid_html(
            rim_tag='<path id="rim" d="M485 680 A115 115 0 1 0 715 680 A115 115 0 1 0 485 680 Z" fill="none" stroke="#111" stroke-width="10"/>'
        ))
        self.assertTrue(res.ok, res.error)
        # wheel owning zero leaves outside rim must fail
        res = sanitize_and_preflight(minimal_valid_html(wheel_extra=''))
        self.assertFalse(res.ok)
        # duplicate id must fail
        res = sanitize_and_preflight(minimal_valid_html(extra_svg='<circle id="ball-red" cx="1" cy="1" r="2" fill="#f00"/>'))
        self.assertFalse(res.ok)
        # role id inside defs must fail
        res = sanitize_and_preflight(minimal_valid_html(
            omit_role='bill',
            defs='<defs><linearGradient id="bill"><stop offset="0" stop-color="#f00"/></linearGradient></defs>',
        ))
        self.assertFalse(res.ok)

    def test_nearest_role_ancestor_ownership(self):
        raw = build_scene(title='Nested Test', filled_legs=True, nested_roles=True)
        res = sanitize_and_preflight(raw)
        self.assertTrue(res.ok, res.error)
        inst_root = ET.fromstring(res.instrumented_svg_bytes)
        uid_to_role: dict[str, str] = {}
        for el in inst_root.iter():
            local = el.tag.removeprefix(SVG)
            if local in svg_v1.DRAWABLE_TAGS:
                uid = el.get('data-ppm-uid')
                role = el.get('data-ppm-role')
                self.assertIsNotNone(uid)
                self.assertIsNotNone(role)
                uid_to_role[uid] = role
        # Every role leaf in role_leaf_map maps to that exact role and never overlaps another role
        seen_uids: set[str] = set()
        for role in ROLE_IDS:
            uids = res.role_leaf_map[role]
            self.assertGreaterEqual(len(uids), 1, role)
            for uid in uids:
                self.assertNotIn(uid, seen_uids)
                seen_uids.add(uid)
                self.assertEqual(uid_to_role[uid], role)
        # Decorative sky/clouds/fork belong to __other__
        self.assertIn(OTHER_ROLE, uid_to_role.values())


class SMILValidationTests(unittest.TestCase):
    def test_animate_transform_valid_and_invalid(self):
        valid = (
            '<g><circle cx="10" cy="10" r="5" fill="#111"/>'
            '<animateTransform attributeName="transform" type="translate" dur="2s" begin="-0.5s" '
            'repeatCount="indefinite" calcMode="spline" keyTimes="0;0.5;1" '
            'keySplines="0.42 0 0.58 1;0.42 0 0.58 1" values="0 0;10 0;0 0"/></g>'
            '<g><rect x="0" y="0" width="10" height="10" fill="#222"/>'
            '<animateTransform attributeName="transform" type="scale" dur="3s" repeatCount="indefinite" values="1 1;1.2 0.8;1 1"/></g>'
            '<g><rect x="0" y="0" width="10" height="10" fill="#222"/>'
            '<animateTransform attributeName="transform" type="skewX" dur="6s" repeatCount="indefinite" values="-20;20;-20"/></g>'
        )
        self.assertTrue(sanitize_and_preflight(minimal_valid_html(extra_svg=valid)).ok)

        bad_anims = [
            # singular scale & scale crossing 0
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="scale" dur="6s" repeatCount="indefinite" values="1;0;1"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="scale" dur="6s" repeatCount="indefinite" values="1;0.0005;1"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="scale" dur="6s" repeatCount="indefinite" values="-1 1;1 1"/></g>',
            # skew crossing ±85°
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="skewX" dur="6s" repeatCount="indefinite" values="0;85;0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="skewY" dur="6s" repeatCount="indefinite" calcMode="spline" keyTimes="0;1" keySplines="0 3 1 3" values="0;60"/></g>',
            # from/to/by, additive/accumulate, duplicate track
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" from="0 0" to="10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" additive="sum" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/>'
            '<animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" values="0 0;10 0"/>'
            '<animateTransform attributeName="transform" type="rotate" dur="6s" repeatCount="indefinite" values="0;360"/></g>',
            # timing violations
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="4s" repeatCount="indefinite" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="40ms" repeatCount="indefinite" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" begin="1s" repeatCount="indefinite" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" begin="click" repeatCount="indefinite" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="2" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" calcMode="discrete" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" calcMode="paced" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" keyTimes="0;0.8;0.4;1" values="0 0;5 0;10 0;0 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" calcMode="spline" keyTimes="0;1" keySplines="-0.1 0 0.5 1" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" calcMode="spline" keyTimes="0;1" values="0 0;10 0"/></g>',
            '<g><circle cx="1" cy="1" r="2" fill="#111"/><animateTransform attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" values="0 0;10 0;"/></g>',
        ]
        for snippet in bad_anims:
            with self.subTest(snippet=snippet):
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=snippet)).ok)

    def test_animate_per_tag_whitelist_and_topology(self):
        # Valid animated path morph (including implicit M->L normalization), polygon points, circle cx/cy, dashoffset, static arc
        valid = (
            '<path d="M0 0 A10 10 0 0120 20" fill="none" stroke="#111"/>'
            '<path d="M0 0 L10 10 L20 0 Z" fill="#111">'
            '<animate attributeName="d" dur="3s" repeatCount="indefinite" '
            'values="M0 0 10 10 20 0 Z;M0 0 L15 20 L25 0 z;M0 0 L10 10 L20 0 Z"/></path>'
            '<polygon points="0,0 10,0 5,10" fill="#222">'
            '<animate attributeName="points" dur="2s" repeatCount="indefinite" values="0,0 10,0 5,10;1,1 11,1 6,11;0,0 10,0 5,10"/></polygon>'
            '<circle cx="10" cy="10" r="5" fill="#333" stroke="#111" stroke-dasharray="4 4">'
            '<animate attributeName="cx" dur="6s" repeatCount="indefinite" values="10;20;10"/>'
            '<animate attributeName="stroke-dashoffset" dur="6s" repeatCount="indefinite" values="0;8"/></circle>'
        )
        res = sanitize_and_preflight(minimal_valid_html(extra_svg=valid))
        self.assertTrue(res.ok, res.error)

        invalid = [
            # Arc in animated d morph forbidden
            '<path d="M0 0 L10 10" fill="none" stroke="#111">'
            '<animate attributeName="d" dur="6s" repeatCount="indefinite" values="M0 0 A10 10 0 0 1 20 0;M0 0 A10 10 0 0 1 25 0"/></path>',
            # Topology mismatch (L vs Q, L vs l)
            '<path d="M0 0 L10 10" fill="none" stroke="#111">'
            '<animate attributeName="d" dur="6s" repeatCount="indefinite" values="M0 0 L10 10;M0 0 Q5 5 10 10"/></path>',
            '<path d="M0 0 L10 10" fill="none" stroke="#111">'
            '<animate attributeName="d" dur="6s" repeatCount="indefinite" values="M0 0 L10 10;M0 0 l10 10"/></path>',
            # Points count mismatch
            '<polygon points="0,0 10,0 5,10" fill="#111">'
            '<animate attributeName="points" dur="6s" repeatCount="indefinite" values="0,0 10,0 5,10;0,0 10,0 10,10 0,10"/></polygon>',
            # Disallowed attributeName for tag
            '<circle cx="10" cy="10" r="5" fill="#111"><animate attributeName="fill" dur="6s" repeatCount="indefinite" values="#111;#222"/></circle>',
            '<circle cx="10" cy="10" r="5" fill="#111"><animate attributeName="rx" dur="6s" repeatCount="indefinite" values="5;10"/></circle>',
            '<g><circle cx="10" cy="10" r="5" fill="#111"/><animate attributeName="stroke-dashoffset" dur="6s" repeatCount="indefinite" values="0;10"/></g>',
            # Negative animated radius
            '<circle cx="10" cy="10" r="5" fill="#111"><animate attributeName="r" dur="6s" repeatCount="indefinite" values="5;-1;5"/></circle>',
        ]
        for snippet in invalid:
            with self.subTest(snippet=snippet):
                self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=snippet)).ok)

    def test_animation_complexity_budgets(self):
        # > 250 animations rejected
        too_many_anims = ''.join(
            '<circle cx="10" cy="10" r="2" fill="#111">'
            '<animate attributeName="cx" dur="6s" repeatCount="indefinite" values="10;20;10"/></circle>'
            for _ in range(251)
        )
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=too_many_anims)).ok)

        # > 4000 keyframe segments rejected
        vals_201 = ';'.join(str(i) for i in range(201))  # 200 segments each
        too_many_segs = ''.join(
            f'<circle cx="10" cy="10" r="2" fill="#111">'
            f'<animate attributeName="cx" dur="6s" repeatCount="indefinite" values="{vals_201}"/></circle>'
            for _ in range(21)  # 4200 segments
        )
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=too_many_segs)).ok)

        # > 2000 path commands per animated d rejected
        long_d = 'M0 0 ' + ' '.join(f'L{i % 100} {i % 50}' for i in range(2005))
        too_long_d = (
            f'<path d="M0 0 L1 1" fill="none" stroke="#111">'
            f'<animate attributeName="d" dur="6s" repeatCount="indefinite" values="{long_d};{long_d}"/></path>'
        )
        self.assertFalse(sanitize_and_preflight(minimal_valid_html(extra_svg=too_long_d)).ok)

    def test_breakpoints_cap_and_discontinuity_detection(self):
        # Many 50ms sub-cycle animations must stay safely capped <= 64
        rapid = (
            '<circle cx="10" cy="10" r="5" fill="#111">'
            '<animate attributeName="cx" dur="50ms" repeatCount="indefinite" values="10;30"/></circle>'
        )
        res = sanitize_and_preflight(minimal_valid_html(extra_svg=rapid))
        self.assertTrue(res.ok, res.error)
        bp = res.breakpoint_times_ms
        self.assertLessEqual(len(bp), svg_v1.MAX_BREAKPOINTS)
        self.assertEqual(bp, sorted(set(bp)))
        self.assertTrue(all(0 <= t <= CYCLE_MS for t in bp))
        for seam_t in (0, 5, 20, 5980, 5995, 6000):
            self.assertIn(seam_t, bp)


class CalibrationFixturesTests(unittest.TestCase):
    def test_all_19_fixtures_exist_deterministic_and_pass_layer_a(self):
        expected_pos = {
            'pos_stroke_legs.html',
            'pos_fill_nested_feet.html',
            'pos_brief_occlusion.html',
            'pos_spline_easing.html',
            'pos_translating_wheel.html',
            'pos_cross_seam_catch.html',
        }
        expected_neg = {
            'neg_same_color_camo.html',
            'neg_hairline_bridge.html',
            'neg_giant_blob.html',
            'neg_always_occluded_leg.html',
            'neg_symmetric_wheel_no_phase.html',
            'neg_reversed_ground.html',
            'neg_plain_line_ground.html',
            'neg_serial_one_ball.html',
            'neg_teleport_jump.html',
            'neg_subcycle_reset_jump.html',
            'neg_stub_bill.html',
            'neg_static_wings_dot.html',
            'neg_detached_foot.html',
        }
        self.assertEqual(set(FIXTURES.keys()), expected_pos | expected_neg)
        actual_files = {p.name for p in FIXTURE_DIR.glob('*.html')}
        self.assertEqual(actual_files, expected_pos | expected_neg)

        for name, kwargs in FIXTURES.items():
            with self.subTest(fixture=name):
                path = FIXTURE_DIR / name
                raw = path.read_bytes()
                # Deterministic generator matches committed bytes
                self.assertEqual(raw, build_scene(**kwargs))
                res = sanitize_and_preflight(raw)
                self.assertTrue(res.ok, f'{name} failed Layer A: {res.error}')
                self.assertEqual(set(res.role_leaf_map.keys()), set(ROLE_IDS))
                for role in ROLE_IDS:
                    self.assertGreaterEqual(len(res.role_leaf_map[role]), 1, f'{name}:{role}')
                self.assertLessEqual(len(res.breakpoint_times_ms), svg_v1.MAX_BREAKPOINTS)
                self.assertEqual(res.breakpoint_times_ms, sorted(set(res.breakpoint_times_ms)))
                self.assertNotIn(b'data-ppm-uid', res.canonical_svg_bytes)
                self.assertIn(b'data-ppm-role=', res.instrumented_svg_bytes)

        # Sub-cycle reset jump must include t=2000ms and t=4000ms brackets
        sub_res = sanitize_and_preflight((FIXTURE_DIR / 'neg_subcycle_reset_jump.html').read_bytes())
        for t_ms in (1995, 2000, 2005, 3995, 4000, 4005):
            self.assertIn(t_ms, sub_res.breakpoint_times_ms)

        # Teleport jump must include jump-out & jump-back brackets near 2075..2085 and 2250..2260
        tel_res = sanitize_and_preflight((FIXTURE_DIR / 'neg_teleport_jump.html').read_bytes())
        self.assertTrue(any(2070 <= t <= 2090 for t in tel_res.breakpoint_times_ms), tel_res.breakpoint_times_ms)
        self.assertTrue(any(2245 <= t <= 2265 for t in tel_res.breakpoint_times_ms), tel_res.breakpoint_times_ms)


if __name__ == '__main__':
    unittest.main()
