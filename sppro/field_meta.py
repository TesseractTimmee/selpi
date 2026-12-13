"""
Shared presentation layer for SP PRO live fields: the display name, the HA entity hints
(device_class / state_class / display precision / category) and which same-quantity duplicate
readings to drop. Pure standard library, with no selpi or esphome imports.

Imported by the selpi app (sppro/live.py, web/api.py) and -- synced in by the HA repo's
tools/sync_fields.sh -- by the ESPHome component (esphome/components/sppro/__init__.py), so the
integration entities and the ESP firmware sensors are presented identically. Keep it dependency-free
so both can import it: this is the single source of truth, edit it here only.
"""
import re

# --- display name --------------------------------------------------------------------------------
# SP LINK's own labels are Title Case ("Battery Volts", "AC Generator RMS Amps") but the hand-picked
# defaults were sentence case ("Load power"), so entity lists read inconsistently. Normalise to Title
# Case (HA's usual device style), preserving SP PRO acronyms and units.
_ACRONYMS = {'AC', 'DC', 'RMS', 'SOC', 'SOH', 'PCA', 'PM', 'RD', 'PV', 'RTU', 'DTR', 'DCD', 'OEM', 'LED', 'DRM',
             'MPPT', 'BMS', 'ID', 'IP', 'KW', 'KWH', 'KVA', 'KVAR', 'WH', 'AH', 'HZ', 'VA'}
_ACRONYM_CANON = {'SOC': 'SoC', 'SOH': 'SoH', 'KW': 'kW', 'KWH': 'kWh', 'KVA': 'kVA', 'KVAR': 'kvar', 'WH': 'Wh',
                  'AH': 'Ah', 'HZ': 'Hz'}


def display_name(name):
    """SP LINK's label in Title Case, acronyms and units preserved. Idempotent on already-clean names."""
    name = name.replace('SPLINK', 'SP LINK')
    name = re.sub(r'\bL (\d)\b', r'L\1', name)          # split phase label "L 1" -> "L1"
    out = []
    for w in name.split():
        up = w.upper()
        if up in _ACRONYMS:
            out.append(_ACRONYM_CANON.get(up, up))
        elif re.fullmatch(r'L\d', w):                  # phase L1/L2/L3
            out.append(w.upper())
        elif not w.isalpha():                          # numbers, codes like "5min"
            out.append(w)
        else:
            out.append(w[0].upper() + w[1:].lower())   # Title Case each significant word
    return ' '.join(out)


# SP LINK labels needing a correction the curated defaults don't already make: how-it's-computed noise
# or an awkward word order. key -> final name (still Title-cased by field_name()).
NAME_OVERRIDES = {
    'now_ac_power_kaco1': 'AC Solar Power 1', 'now_ac_power_kaco2': 'AC Solar Power 2',
    'now_ac_power_kaco3': 'AC Solar Power 3', 'now_ac_power_kaco4': 'AC Solar Power 4',
    'now_ac_power_kaco5': 'AC Solar Power 5',
    'battery_volts_in_tech_tab': 'Battery Voltage',       # tech-tab twin of battery_volts; shown on web only
    'now_percent_kaco': 'AC Solar %', 'now_kaco_total_capacity': 'AC Solar Capacity',   # 'Kaco' is the brand; shown as AC Solar
}


def field_name(key, splink_label, default_name=None):
    """Final display name for a field: override > curated default > SP LINK label, then Title-cased."""
    return display_name(NAME_OVERRIDES.get(key) or default_name or splink_label)


# --- HA / ESP entity hints -----------------------------------------------------------------------
# unit -> (device class or None, display precision). HA's reactive/apparent-power device classes only
# accept var / VA, not kvar / kVA, so those get no device class (HA would reject the unit and warn).
UNITS = {
    'kW': ('power', 3), 'kWh': ('energy', 2), 'kvar': (None, 3), 'kVA': (None, 3),
    'V': ('voltage', 1), 'A': ('current', 1), 'Hz': ('frequency', 2), '°C': ('temperature', 1),
    'h': ('duration', 1), '%': (None, 1), '': (None, 2),
}


# Identity / factory info that belongs in HA's Diagnostic section (and a web "Unit info" group) rather than the
# main readings. The raw serial/model fields already come through as diagnostics (kind == 'raw' below); this set
# adds the non-raw ones (e.g. firmware version). Batteryless (0xa021) and the factory export limit (0xa0aa)
# are now pinned (from the Select.Live capture) and surfaced as raw diagnostics; connected phase / comms-card serial
# can be added the same way.
DIAGNOSTIC = {'version_number', 'kaco_mode',
              'unit_model_number', 'unit_model_ratings', 'unit_rev_number'}   # device identity (product + hw rev)


# --- entity icon ---------------------------------------------------------------------------------
# Fields whose device_class already gives HA a sensible icon (power / energy / voltage / current /
# frequency / temperature / battery / duration) are left alone (icon None). Everything else -- reactive
# and apparent power, bare counts and percentages, enum status strings, bitfield flag sets and raw text
# -- would otherwise show HA's generic domain fallback, so it gets an explicit mdi icon. Shared by the
# ESP firmware (sensor / text_sensor schema) and the HA integration (sensor _attr_icon), via hints().
_ICON_BY_KEY = {
    'fan_speed': 'mdi:fan',
    'days_to_equalise': 'mdi:battery-clock',
    'days_since_equalise': 'mdi:battery-clock-outline',
    'charge_status': 'mdi:battery-charging', 'charge_status_now': 'mdi:battery-charging',
    'ac_out_status': 'mdi:power-plug',
    'ac_source_status': 'mdi:transmission-tower',
    'ac_input_from_generator': 'mdi:engine-outline',   # 0/1 gate for the grid/generator energy split
    'generator_status_from_led': 'mdi:engine',
    'generator_start_reason': 'mdi:engine-outline',
    'generator_running_reason': 'mdi:engine-outline',
    'sys_reg_active_schedule': 'mdi:calendar-clock',
    'unit_rev_number': 'mdi:information-outline',
    'unit_model_number': 'mdi:chip',
    'unit_model_ratings': 'mdi:label-outline',
    'kaco_mode': 'mdi:solar-power',
    'sys_reg_active_schedule': 'mdi:solar-power',   # display name "Solar Hybrid Priority"
    'string_inverter_support': 'mdi:solar-power-variant',
    'country_code': 'mdi:flag-outline',
    'power_control_mode_enabled': 'mdi:tune-variant',
    'disable_splink_login_password': 'mdi:form-textbox-password',
    'tech_bms_model': 'mdi:chip',
    'tech_bms_alarms': 'mdi:alert',
    'tech_bms_warnings': 'mdi:alert-outline',
}


# Icons that WIN over the device-class default (e.g. two energy sensors that must look different: grid vs
# generator). Checked before the "device_class already gives an icon" short-circuit below.
_ICON_FORCE = {
    'grid_energy_in': 'mdi:transmission-tower-import',
    'generator_energy_in': 'mdi:engine',
}


def icon(f, device_class):
    """Explicit mdi icon for a field, or None to let its device_class / domain default stand.
    device_class is the value hints() is about to return for this field."""
    if f['key'] in _ICON_FORCE:
        return _ICON_FORCE[f['key']]                  # explicit icon that overrides the device-class default
    if device_class and device_class != 'enum':
        return None                                   # already has a good device-class icon
    key = f['key']
    if key in _ICON_BY_KEY:
        return _ICON_BY_KEY[key]
    if key.startswith('digital_in_status'):
        return 'mdi:electric-switch'
    if key.startswith('digital_out_status'):
        return 'mdi:electric-switch-closed'
    unit = f['unit']
    if unit == 'kvar':
        return 'mdi:sine-wave'                        # reactive power
    if unit == 'kVA':
        return 'mdi:flash-outline'                    # apparent power
    if unit == '%':
        return 'mdi:percent-outline'
    kind = f['kind']
    if kind == 'bitfield':
        if 'alarm' in key:
            return 'mdi:alert'
        if 'warning' in key:
            return 'mdi:alert-outline'
        if 'mod_status' in key:
            return 'mdi:cog-outline'
        return 'mdi:format-list-checks'
    if kind == 'enum':
        return 'mdi:state-machine'
    if kind == 'raw':
        return 'mdi:information-outline'
    if unit == '':
        return 'mdi:counter'                          # a bare number with no unit or device class
    return 'mdi:gauge'


def hints(f):
    """Entity hints for a field: {device_class, state_class, precision, category, icon}."""
    cat = 'diagnostic' if f['key'] in DIAGNOSTIC else None
    if f['kind'] == 'enum':
        return {'device_class': 'enum', 'state_class': None, 'precision': None, 'category': cat,
                'icon': icon(f, 'enum')}
    if f['kind'] == 'raw':
        # A raw field whose formula yields text (e.g. "'Yes' if ... else 'No'", "'No factory limit'") must not be
        # a measurement sensor — HA rejects a string value for state_class=measurement and the entity goes
        # unavailable. Only number-valued raw fields get the measurement class.
        text = "'" in f.get('formula', '') or '"' in f.get('formula', '')
        return {'device_class': None, 'state_class': None if text else 'measurement',
                'precision': None if text else 0, 'category': 'diagnostic', 'icon': icon(f, None)}
    dc, prec = UNITS.get(f['unit'], (None, 2))
    if f['unit'] == '%' and 'soc' in f['key']:
        dc = 'battery'
    sc = 'measurement'
    if f['unit'] == 'kWh':
        key = f['key']
        if 'avg' in key or 'previous' in key:
            sc = 'measurement'           # an average / last-period snapshot, not an accumulating meter
        elif 'net' in key or 'shunt' in key:
            sc = 'total'                 # bidirectional, so total (not total_increasing): a net meter, or a
                                         # shunt whose direction depends on its configured purpose (a Solar
                                         # shunt charges and counts down; a Load shunt discharges and counts up)
        else:
            sc = 'total_increasing'      # a real energy meter (today / lifetime / accumulator)
    elif f['unit'] == 'h' and f['key'].endswith('_acc'):
        sc = 'total_increasing'
    return {'device_class': dc, 'state_class': sc, 'precision': prec, 'category': cat, 'icon': icon(f, dc)}


# --- same-quantity duplicates to drop from HA / ESP ----------------------------------------------
# SP LINK shows these on a second screen with a different register/formula, so the (words, formula)
# de-dup misses them. Keep the curated/named twin, drop the bare one (the web Live page still shows
# both, per screen). battery: keep battery_volts; inverter RMS = "Load Voltage": keep the tech twin,
# drop the unnamed main; charge status: keep the Now reading. Verify the pairs equal on hardware.
HA_DROP = {'battery_volts_in_tech_tab', 'ac_inverter_rms_volts', 'charge_status'}


# --- fast-poll screens ---------------------------------------------------------------------------
# Screens whose readings change fast enough to warrant a separate, faster poll: the instantaneous "Now" block
# (load/inverter/solar power, SoC, battery volts, frequency, AC-source volts/Hz) and the Technical block's power
# flows (grid power, battery power, reactive power). Together these cover the Modbus ~5 s set and the inputs to
# live power charts; everything else (energy accumulators, history, diagnostics, identity) stays on the slow
# poll. A field is "fast" iff its screen is here. Classification is by screen, not a field list, because reads
# are whole-block: over Select.Live the cost is per round trip, not per register, so reading each screen's one
# contiguous block beats many scattered partial reads of just the power registers.
FAST_SCREENS = {'NowSubTab', 'TechnicalDataSubTab'}


# --- control / button presentation ----------------------------------------------------------------
# HA display name, icon, entity-category and enabled-by-default for the state-aware controls
# (sppro/controls.py), the front-panel buttons (sppro/buttons.py) and identify. SINGLE SOURCE for BOTH
# the integration (served verbatim at /api/v1/info) and the ESP firmware (synced in with this file), so
# a Generator switch/button is presented identically in each — name, icon AND classification. Keys match
# the API: buttons generator/silence/on, controls generator/output/equalise, and identify. (The ESP's
# button key "on_idle" maps to "on"; its "identify" button to IDENTIFY.)
#   category: None -> a Control (no HA entity_category); else 'config' / 'diagnostic'.
#   enabled_default: False -> declared but off in HA until enabled. The protected controls that can cut AC
#     (ON/IDLE long press, Inverter output) and the Generator switch (the momentary Generator button is
#     preferred) default off; everything else is on.
BUTTON_META = {
    # no "/" in names: ESPHome reserves it as a URL path separator and would substitute a glyph,
    # making the ESP name differ from the integration's. Entity ids are unaffected (slug is identical).
    'generator': {'name': 'Generator start-stop', 'icon': 'mdi:engine',    'category': None, 'enabled_default': True},
    'silence':   {'name': 'Silence alarm',        'icon': 'mdi:volume-off', 'category': None, 'enabled_default': True},
    'on':        {'name': 'Inverter ON-IDLE (long press)', 'icon': 'mdi:power', 'category': None, 'enabled_default': False},
}
CONTROL_META = {
    'generator': {'name': 'Generator',       'icon': 'mdi:engine',       'category': None, 'enabled_default': False},
    'output':    {'name': 'Inverter output', 'icon': 'mdi:power',        'category': None, 'enabled_default': False},
    'equalise':  {'name': 'Request equalise', 'icon': 'mdi:battery-sync', 'category': None, 'enabled_default': True},
}
IDENTIFY_META = {'name': 'Identify (flash LEDs)', 'icon': 'mdi:led-on', 'category': None, 'enabled_default': True}
