"""
The web UI's configuration page: SP LINK's settings screens, values in SP LINK's terms, its validation, and a
guarded write (sppro/settings.py, sppro/config_write.py).

  layout()                    static: tabs / sub-tabs / groups / rows + each setting's kind, labels, limits, units
  read(reader)                a session read: values + problems already present; remembered under a read id
  check(reader, rid, changes) proposed {name: text as SP LINK shows it} -> raw values, range warnings, and the
                              rule / send-check problems the changes would cause
  write(reader, rid, ...)     re-reads the unit (refuses if anything changed since the read), checks again, then
                              writes every changed setting in one unlock session (one backup, one read-back)

Writes need SELPI_ALLOW_CONFIG_WRITES=true (the app option allow_config_writes), the SP LINK passcode each time
(never stored), verified unit versions, and a read from this session no older than READ_MAX_AGE.
"""
import json
import logging
import os
import threading
import time
import uuid

from sppro import buttons, config, config_write, controls, live, settings

READ_MAX_AGE = 30 * 60          # s: a write needs a read this recent
READS = {}                      # read id -> {'at', 'memory', 'model', 'cells'}
_LATEST = None                  # most recent read id: lets the page be reopened from cache without re-reading the link
_LAST_MODEL = None              # model + versions are constant per unit; keep the last known so a read during a
_LAST_VERSIONS = None           # flaky Select.Live spell can still render instead of failing on these small reads
_LOCK = threading.Lock()
_LAYOUT = None


def writes_allowed():
    return os.environ.get('SELPI_ALLOW_CONFIG_WRITES', '').lower() == 'true'


def writes_available():
    # the release gate (config_write.writes_available) AND the user-facing option
    return config_write.writes_available() and writes_allowed()


def layout():
    """Everything the page needs to draw SP LINK's screens (no unit access)."""
    global _LAYOUT
    if _LAYOUT is None:
        keep = ('kind', 'values', 'unit', 'min', 'max', 'step', 'decimals', 'range_text', 'per_cell_min',
                'per_cell_max', 'disabled', 'words', 'unnamed_in_splink', 'section', 'directions', 'pf_mode', 'offset',
                'date_part', 'installer_only', 'min_version')
        meta = {n: {k: e[k] for k in keep if k in e} for n, e in settings.META.items()}
        lay = settings._load('settings_layout.json')
        tabs, loose = [], []
        for t in lay['tabs']:
            if not t.get('title'):      # groups SP LINK places outside its tabs (the shunts): a tab after Battery
                loose.append(dict(t, id='shunts', title='Shunts'))
            else:
                tabs.append(t)
        at = next((i + 1 for i, t in enumerate(tabs) if t['id'] == 'tabBattery'), len(tabs))
        tabs[at:at] = loose
        # SP LINK's day/month date pickers store two words: one row (day box + month list) instead of two
        months = dict(settings.date_pairs())
        for t in tabs:
            for st in t['subtabs']:
                for g in st['groups']:
                    names = {r['setting'] for r in g['rows']}
                    merged = {d: m for d, m in months.items() if d in names and m in names}
                    g['rows'] = [dict(r, month=merged[r['setting']]) if r['setting'] in merged else r
                                 for r in g['rows'] if r['setting'] not in merged.values()]
        _attach_help(tabs)
        for n in meta:
            if settings.factory_only(n):
                meta[n]['factory_only'] = True
        # Service-settings block (SP LINK's installer-only Service tab): not in settings_layout.json (built from the
        # config tabs), so give the decoded service settings their own read-only tab from settings_meta.
        svc = [n for n, e in settings.META.items() if e.get('section') == 'Service']
        if svc:
            tabs.append({'id': 'tabServiceSettings', 'title': 'Service Settings', 'subtabs': [
                {'id': None, 'title': None, 'groups': [
                    {'id': 'gbServiceSettings', 'title': 'Service Settings (installer only, read-only)',
                     'pos': None, 'outer': None, 'rows': [
                        {'setting': n, 'control': settings.META[n].get('control'),
                         'label': settings.META[n].get('label_override') or n,
                         'range': settings.META[n].get('range_text'), 'pos': None, 'hidden': False} for n in svc]}]}]})
            _attach_help(tabs[-1:])
        _LAYOUT = {'tabs': tabs, 'settings': meta, 'hidden_tabs': ['Factory Mode Settings'],
                   'hidden_group_categories': ['legacy', 'unreleased', 'advanced'],
                   'visibility': settings.RULES.get('visibility', [])}
    return dict(_LAYOUT, writes_allowed=writes_allowed(), writes_available=writes_available())


def _attach_help(tabs):
    """Short help (sppro/settings_help.json) onto the layout: 'help' + 'help_page' on each group (exact id, or the id
    without its trailing number: the 8 Solar Hybrid priorities and the 2 shunts share one text) and on each row:
    'settings' by exact name, else 'patterns' by the name with every number as '#' (numbered schedule copies)."""
    import re
    h = settings._load('settings_help.json')
    groups, per, pat = h.get('groups', {}), h.get('settings', {}), h.get('patterns', {})
    for t in tabs:
        for st in t['subtabs']:
            for g in st['groups']:
                e = groups.get(g['id'] or '') or groups.get(re.sub(r'\d+$', '', g['id'] or ''))
                if e:
                    g['help'], g['help_page'] = e['text'], e.get('page')
                for r in g['rows']:
                    e = per.get(r['setting']) or pat.get(re.sub(r'\d+', '#', r['setting']))
                    if e:
                        r['help'], r['help_page'] = e['text'], e.get('page')


def limits(cells, battery=None, values=None):
    """{name: [min, max, decimals]} for the number settings, in SP LINK's display units: the page's number boxes
    hold values to these as SP LINK's do (DC voltages per cell x the unit's cells, by Battery Type; maximums SP LINK
    takes from other settings; None = not known)."""
    out = {}
    for n, e in settings.META.items():
        if e['kind'] in ('number', 'pf'):
            dec = e.get('decimals') or 0
            mn, mx = settings._limits(e, cells, battery, values)
            out[n] = [None if mn is None else round(mn, dec), None if mx is None else round(mx, dec), dec]
    return out


def range_texts(cells, battery=None, values=None):
    """Formatted range strings (e.g. '[39.6 - 52.8 V]') for the settings whose range is not fixed: DC voltages
    scale per cell by the unit's model (24 / 48 / 120 V) and Battery Type, and a few maxima come from other
    settings. settings_layout.json carries only a fixed reference string (SP LINK's 48 V / Lead-Acid screen), so
    the page would otherwise show the wrong numbers; send the real range for these fields and let the page prefer
    it over the static text. Only the dynamic fields are emitted; everything else keeps its curated text."""
    out = {}
    for n, e in settings.META.items():
        if 'per_cell_min' not in e and 'per_cell_by_battery' not in e and not e.get('max_from'):
            continue
        mn, mx = settings._limits(e, cells, battery, values)
        if mn is None and mx is None:
            continue
        dec = e.get('decimals') or 0
        unit = (' ' + e['unit']) if e.get('unit') else ''
        if mn is not None and mx is not None:
            out[n] = '[%.*f - %.*f%s]' % (dec, mn, dec, mx, unit)
        elif mx is not None:
            out[n] = '[≤ %.*f%s]' % (dec, mx, unit)
        else:
            out[n] = '[≥ %.*f%s]' % (dec, mn, unit)
    return out


def _forget_old():
    now = time.time()
    for rid in [r for r, v in READS.items() if now - v['at'] > READ_MAX_AGE]:
        READS.pop(rid, None)


def _values(raw, cells):
    out = {}
    for name, v in raw.items():
        value, text = settings.to_display(name, v, cells)
        if isinstance(value, float):    # show the figure SP LINK shows (the text is already rounded to its decimals)
            try:
                value = float(text.split()[0])
            except (ValueError, IndexError):
                pass
        out[name] = {'raw': v, 'value': value, 'text': text}
    return out


def read(reader):
    """Read the whole configuration from the SP PRO (a heavy, many-block read) and render it. The snapshot is
    kept (READS[rid]) so a later check/write validates against exactly these bytes, and so the page can be
    reopened from cache (see cached()) without re-reading the link."""
    global _LATEST, _LAST_MODEL, _LAST_VERSIONS
    memory = config.read_memory(reader)   # partial-tolerant; raises only on a cold stall with no earlier read
    try:
        _LAST_MODEL = settings.model(reader)
    except Exception as e:
        if _LAST_MODEL is None:           # never read the model and can't now: nothing to render
            raise
        logging.debug('config read: model unavailable, using last known (%s)', e)
    model = _LAST_MODEL
    cells = settings.cells_for(model)
    try:
        _LAST_VERSIONS = live.versions(reader)
    except Exception as e:
        logging.debug('config read: versions unavailable, using last known (%s)', e)
    versions = _LAST_VERSIONS or {}
    batteryless = live.batteryless(reader)   # already returns None on failure
    rid = uuid.uuid4().hex[:12]
    snap = {'at': time.time(), 'memory': memory, 'model': model, 'cells': cells,
            'config_version': versions.get('config_settings'), 'versions': versions, 'batteryless': batteryless}
    with _LOCK:
        _forget_old()
        READS[rid] = snap
        _LATEST = rid
    return _render(rid, snap, False)


def _render(rid, snap, from_cache):
    """Build the Configuration-page payload from a stored snapshot, without touching the link."""
    memory, model, cells = snap['memory'], snap['model'], snap['cells']
    versions, batteryless = snap['versions'], snap['batteryless']
    raw = settings.raw_config(memory)
    problems = [p for p in settings.check(raw, cells, model) if p['severity'] != 'skipped']
    shown = {n: settings.to_display(n, v, cells)[0] for n, v in raw.items()}
    return {'read_id': rid, 'model': model, 'cells': cells, 'config_version': snap['config_version'],
            'unit': settings.unit_context(model, versions, batteryless),   # unit props for dependent-visibility
            'values': _values(raw, cells), 'problems': problems,
            'limits': limits(cells, shown.get('BatteryType'), shown),
            'ranges': range_texts(cells, shown.get('BatteryType'), shown),
            'version_problems': live.version_problems(versions) if versions else [],
            'map_mismatch': bool(versions) and versions.get('memory_map') != live.VERIFIED['memory_map'],
            'writes_allowed': writes_allowed(),
            'writes_available': writes_available(),
            'read_max_age': READ_MAX_AGE,
            'cached': from_cache, 'read_at': snap['at']}


def cached(max_age=None):
    """The most recent configuration read, rendered without touching the link, or None if there is no read
    within READ_MAX_AGE (and, when max_age is given, no older than that). The configuration only changes when
    written (and a write clears this), so serving the last read lets the page reopen instantly instead of
    re-reading the whole config over a slow Select.Live link. A fresh read (the Refresh button / ?refresh=1)
    still goes to the unit; max_age (the cache-first TTL) is how recent the read must be to serve it without
    reading — the stall fallback calls this with no max_age to serve the last read whatever its age."""
    with _LOCK:
        _forget_old()
        rid = _LATEST
        snap = READS.get(rid) if rid else None
        if snap and max_age is not None and time.time() - snap['at'] > max_age:
            return None
    return _render(rid, snap, True) if snap else None


def revert_plan(reader, backup):
    """Revert to a stored backup: read the unit now (a normal session read, so the existing check/write path and its
    guards apply), then list every setting whose live value differs from the backup's. Returns the read payload
    plus 'changes' {name: text as SP LINK shows it} ready to drop into the write panel, and 'skipped' (settings that
    differ but selpi will not write here: read-only, two-word, not on this unit, or not reproducible exactly)."""
    payload = read(reader)
    s = _session(payload['read_id'])
    cells = s['cells']
    mem = {int(k, 16): v for k, v in (backup.get('memory') or {}).items()}
    if not mem:
        raise ValueError('this backup has no stored memory to revert to')
    bk_model = (backup.get('versions') or {}).get('model')
    if bk_model and s.get('model') and bk_model != s['model']:
        raise ValueError('this backup is from a %s, the unit is a %s: not reverting across models' % (bk_model, s['model']))
    raw_now, raw_bk = settings.raw_config(s['memory']), settings.raw_config(mem)
    shown = {n: settings.to_display(n, v, cells)[0] for n, v in raw_bk.items()}
    changes, skipped = {}, []
    for name in sorted(raw_bk):
        want, now = raw_bk[name], raw_now.get(name)
        if want == now:
            continue
        e = settings.entry(name)
        row = {'name': name, 'now': settings.to_display(name, now, cells)[1] if now is not None else None,
               'backup': settings.to_display(name, want, cells)[1]}
        reason = settings.read_only_reason(name)
        if not reason and e.get('words') == 2:
            reason = 'spans two words (not writable here)'
        if not reason and not settings.available(name, s['config_version']):
            reason = 'not on this unit (needs config version %s)' % e.get('min_version')
        if not reason:
            value, text = settings.to_display(name, want, cells)
            for candidate in (text, '%s %s' % (value, e.get('unit') or '') if e['kind'] == 'number' else None):
                if candidate is None:
                    continue
                try:
                    if settings.from_display(name, candidate.strip(), cells, shown.get('BatteryType'), shown)[0] == want:
                        changes[name] = candidate.strip()
                        break
                except settings.SettingError:
                    pass
            else:
                reason = "its stored value can't be reproduced exactly from SP LINK's display units"
        if reason:
            skipped.append(dict(row, reason=reason))
    return dict(payload, revert={'backup': backup.get('created'), 'reason': backup.get('reason'),
                                 'changes': changes, 'skipped': skipped})


def _session(rid):
    with _LOCK:
        _forget_old()
        s = READS.get(rid)
    if not s:
        raise ValueError('no current read of the configuration (or it is older than %d minutes): read it again'
                         % (READ_MAX_AGE // 60))
    return s


def _unit_state(reader, raw_now, cells):
    v = live.versions(reader)
    region = settings.to_display('Region', raw_now['Region'], cells)[0] if 'Region' in raw_now else 'None'
    app = settings.to_display('ApplicationType', raw_now['ApplicationType'], cells)[0] if 'ApplicationType' in raw_now else None
    unit = {'output_mode': controls.output_state(reader)['mode'], 'hardware_revision': reader.words(0xa060, 1)[0],
            'comms_card_revision': v.get('comms_card_revision'), 'comms_card_attached': bool(v.get('comms_card_attached')),
            'comms_card_software': v.get('comms_card_software'),
            'region': region if app == 'Solar Hybrid (AS4777.2:2020)' else 'None',
            'factory_export_limit': live.factory_export_limit(reader)}
    return unit, {'port': buttons.port(reader)}


def _evaluate(reader, s_sess, changes):
    """Convert {name: text} and work out what the change would cause. Returns (result, raw_changes)."""
    s = s_sess
    cells, model = s['cells'], s['model']
    unit_ctx = settings.unit_context(model, s.get('versions'), s.get('batteryless'))   # for dependent-visibility
    raw_now = settings.raw_config(s['memory'])
    out, raw_changes = {}, {}
    # limits follow the Battery Type and other settings as they will be after the change
    planned = dict(raw_now)
    for name, text in (changes or {}).items():
        try:
            planned[settings.entry(name)['name']] = settings.from_display(name, text, cells)[0]
        except settings.SettingError:
            pass
    shown = {n: settings.to_display(n, v, cells)[0] for n, v in planned.items()}
    for name, text in (changes or {}).items():
        try:
            e = settings.entry(name)
            if settings.greyed(e['name'], shown, unit_ctx):
                continue   # SP LINK greys this field for the planned config; keep its stored value, don't write the edit
            if e.get('words') == 2:
                raise settings.SettingError('%s spans two words: not writable here' % name)
            ro = settings.read_only_reason(e['name'])
            if ro:
                raise settings.SettingError('%s is %s; selpi keeps it read-only' % (e['name'], ro))
            if not settings.available(e['name'], s_sess['config_version']):
                raise settings.SettingError('%s needs SP PRO config version %d; this unit is %s'
                                            % (e['name'], e['min_version'], s_sess['config_version']))
            raw, warnings = settings.from_display(e['name'], text, cells, shown.get('BatteryType'), shown)
            out[e['name']] = {'raw': raw, 'text': settings.to_display(e['name'], raw, cells)[1],
                              'old': raw_now.get(e['name']), 'warnings': warnings}
            if raw != raw_now.get(e['name']):
                raw_changes[e['name']] = raw
        except settings.SettingError as ex:
            out[name] = {'error': str(ex)}
    raw_new = dict(raw_now, **raw_changes)
    key = lambda p: (p['id'], p['message'])
    before = {key(p) for p in settings.check(raw_now, cells, model) if p['severity'] != 'skipped'}
    caused = [p for p in settings.check(raw_new, cells, model) if p['severity'] != 'skipped' and key(p) not in before]
    send = []
    if raw_changes and reader is not None:
        unit, link = _unit_state(reader, raw_now, cells)
        send = [p for p in settings.send_check(raw_new, raw_now, unit, link, cells, model) if p['severity'] != 'skipped']
    return {'changes': out, 'problems': caused, 'send_problems': send,
            'limits': limits(cells, shown.get('BatteryType'), shown),
            'ranges': range_texts(cells, shown.get('BatteryType'), shown)}, raw_changes


def check(reader, rid, changes):
    s = _session(rid)
    result, raw_changes = _evaluate(reader, s, changes)
    result['writable'] = bool(raw_changes)
    return result


def write(reader, rid, changes, passcode, allow_out_of_range=False, ignore_rules=(), force=False, out_dir=None,
          backup_sink=None):
    if not config_write.writes_available():
        raise PermissionError('configuration is read-only in this build')
    if not writes_allowed():
        raise PermissionError('configuration writes are off (app option allow_config_writes)')
    s = _session(rid)
    result, raw_changes = _evaluate(reader, s, changes)
    errors = [c['error'] for c in result['changes'].values() if 'error' in c]
    if errors:
        raise ValueError('; '.join(errors))
    if not raw_changes:
        raise ValueError('nothing to write: every value is already set')
    if not allow_out_of_range and any(c.get('warnings') for c in result['changes'].values()):
        raise ValueError("a value is outside the allowed range (confirm out-of-range values to write anyway)")
    blocking = [p for p in result['problems'] + result['send_problems']
                if p['severity'] == 'error' and p['id'] not in set(ignore_rules or ())]
    if blocking:
        raise ValueError('this write would normally be refused: %s' % '; '.join(p['message'] for p in blocking))
    try:
        passcode = int(str(passcode).strip())
    except ValueError:
        raise ValueError('the passcode is a number')
    r = config_write.write_settings(reader, raw_changes, passcode, out_dir=out_dir or 'config-writes', force=force,
                                    expected=s['memory'], log=lambda *_: None)
    if backup_sink and r.get('written'):   # record the before/after snapshots as Backups-page entries so they list
        label = ', '.join(c['setting'] for c in r['changes']) or '%d settings' % len(raw_changes)
        try:
            if r.get('before') is not None:
                backup_sink(r['before'], 'before config write: %s' % label)
            if r.get('memory') is not None:
                backup_sink(r['memory'], 'after config write: %s' % label)
        except Exception:
            logging.exception('could not record the config-write backup in the Backups list')
    global _LATEST
    with _LOCK:
        READS.pop(rid, None)        # the configuration changed: the page must read again
        _LATEST = None              # drop the cache so the next open re-reads the changed configuration
    cells = s['cells']
    return {'written': r['written'], 'backup': os.path.basename(r['backup']),
            'changes': [{'setting': c['setting'], 'old': settings.to_display(c['setting'], c['old'], cells)[1],
                         'new': settings.to_display(c['setting'], c['new'], cells)[1], 'confirmed': c.get('confirmed')}
                        for c in r['changes']],
            'other_changes': r.get('other_changes', {})}
