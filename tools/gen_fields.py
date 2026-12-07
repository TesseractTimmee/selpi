#!/usr/bin/env python3
"""Regenerate the field reference (selpi-homeassistant/selpi/FIELDS.md) from the live catalog.

Dumps every field as served at /api/v1/fields (web.api.catalog() - same dedup, HA_DROP and
name-collision handling as the running add-on), grouped by screen. The System column is the
Powerchain roll-up (multiphase.aggregation): sum, avg, or blank when the field is per-inverter
only. Run from the selpi repo root:

    .venv/bin/python tools/gen_fields.py > ../selpi-homeassistant/selpi/FIELDS.md
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root, for `web`/`sppro`

from web import api

HEADER = """\
# selpi field reference

Every field selpi reads from the SP PRO, as served at `/api/v1/fields`. **Default** = enabled by default in Home Assistant (the rest are created disabled; enable any without reconfiguring). **System** = how the field rolls up onto the Powerchain *System* device (summed, averaged, or — for per-inverter-only fields — not shown there). Enum/text fields have no unit.

_Generated from the field catalog; do not edit by hand._
"""


def _row(e):
    unit = '' if e['kind'] in ('enum', 'text') else (e.get('unit') or '')
    default = '✓' if e.get('default') else ''
    system = api.multiphase.aggregation(e['unit'], e['key']) or '—'
    return f"| {e['name']} | `{e['key']}` | {unit} | {default} | {system} |"


def generate():
    cat = api.catalog()
    screens = sorted({e['screen'] for e in cat})
    out = [HEADER, f"**{len(cat)} fields** across {len(screens)} screens.", ""]
    for screen in screens:
        rows = sorted((e for e in cat if e['screen'] == screen), key=lambda e: e['name'])
        out.append(f"## {screen}\n")
        out.append("| Field | Key | Unit | Default | System |")
        out.append("|---|---|---|:---:|:---:|")
        out.extend(_row(e) for e in rows)
        out.append("")
    return "\n".join(out) + "\n"


if __name__ == '__main__':
    sys.stdout.write(generate())
