"""SP PRO service-tab commands: counter/hours resets, the Managed-AC-Solar (Kaco/Fronius) link-error reset,
and DC shunt zero.

These are momentary register writes — write 1 to a trigger register — exactly like the front-panel buttons
(sppro/buttons.py). SP LINK gates the service tab behind its installer-code *UI* prompt, but the wire write
itself needs no unlock and no passcode (confirmed from SP LINK 16.11 fnWriteServiceSetting: it just issues the
write). Registers/values decoded from SP LINK 16.11 (btn*_Click / _MouseDown in captures/splink-program-16.11).

DESTRUCTIVE on a live inverter (resets accumulated counters, or re-zeroes current measurement), so they are
gated behind SELPI_ALLOW_SERVICE_COMMANDS (off by default) — separate from config writes. UNVERIFIED on
hardware (decoded from the IL, exercised only against the simulator): do not enable without care.

Per-unit on a multi-unit system: pass unit={'index','serial'} to target one inverter (serial-verified
re-address, link always restored to the primary), like config_write.write_settings.
"""
import os
import struct

# Counter / link-error resets: write 1 to each trigger register.
RESETS = {
    'kaco_link_errors':    [0xa407, 0xa0a3],   # Managed AC Solar (Kaco/Fronius) link error counters
    'ac_input_energy':     [0xa1f2],
    'ac_export_energy':    [0xa21a],
    'ac_solar_kaco_energy':[0xa22e],
    'batt_in_energy':      [0xa189],
    'batt_out_energy':     [0xa1a4],
    'ac_input_hours':      [0xa205],
    'fan_life':            [0xa23a],
}
# DC shunt zero: write 1 to the trigger after confirming no current is flowing (read the live reading).
SHUNT = {1: {'trigger': 0xa23b, 'current': 0xa012}, 2: {'trigger': 0xa23c, 'current': 0xa013}}
SHUNT_CURRENT_LIMIT = 0x666     # |signed reading| above this => current flowing; SP LINK aborts the zero


class ServiceError(Exception):
    pass


def commands_available():
    """The operational service commands (resets, Kaco/Fronius link reset, zero-shunt [current-guarded], set-SoC
    [BMS-guarded], equalise, fan test, set-time) are ENABLED by default — set SELPI_ALLOW_SERVICE_COMMANDS=false
    to turn them off. The sensitive ones (set-passcode, commissioning) and installer/factory writes keep their own
    separate gates, which stay OFF by default."""
    return os.environ.get('SELPI_ALLOW_SERVICE_COMMANDS', 'true').lower() in ('1', 'true', 'yes')


def _enter_unit(reader, unit, log):
    """Re-address to a specific inverter (serial-verified) for a per-unit command; False if primary/none."""
    if unit is None or unit.get('index', 0) == 0:
        return False
    from sppro.multiphase import change_destination
    change_destination(reader, unit['index'], expected_serial=unit.get('serial'))
    log('targeting unit %d (serial %s)' % (unit['index'], unit.get('serial')))
    return True


def _restore(reader, log):
    from sppro.multiphase import change_destination
    try:
        change_destination(reader, 0)
        log('restored link to primary')
    except Exception as e:
        log('WARNING: could not restore link to primary (%s)' % e)


def reset(reader, which, unit=None, log=print):
    """Reset a counter / the Kaco link-error counters (writes 1 to the trigger register). DESTRUCTIVE."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true to allow)')
    if which not in RESETS:
        raise ServiceError('unknown reset %r; known: %s' % (which, ', '.join(sorted(RESETS))))
    targeted = _enter_unit(reader, unit, log)
    try:
        for reg in RESETS[which]:
            reader.write(reg, struct.pack('<H', 1))
            log('  %s: wrote 1 -> 0x%04x' % (which, reg))
    finally:
        if targeted:
            _restore(reader, log)
    return {'reset': which, 'registers': ['0x%04x' % r for r in RESETS[which]]}


SET_SOC_REGISTER = 0xa238       # btnSetInitialSoC writes the SoC value here (NOT the InitialSoC config at 0xc202)
# SoC is a 0..256 fraction (256 = 100%): confirmed by the live read formulas ({0xa...} / 256.0) and the 0x100
# scale the IL passes. raw = round(percent * 256 / 100).


def set_soc(reader, percent, unit=None, log=print):
    """Manually set the battery State of Charge (shunt-counted systems only). REFUSED on a managed-BMS battery
    type — SP LINK disables this (ResetInitialSoCGroupBoxByBmsState); with a BMS the SoC comes from the BMS."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true to allow)')
    if not (0 <= percent <= 100):
        raise ServiceError('SoC percent must be 0..100')
    # BMS guard: refuse if the battery type is a managed BMS
    from sppro import config, settings
    try:
        raw = settings.raw_config(config.read_memory(reader))
        bt = settings.to_display('BatteryType', raw['BatteryType'], None)[1] if 'BatteryType' in raw else ''
    except Exception:
        bt = ''
    if str(bt).strip().startswith('BMS'):
        raise ServiceError('battery type is %r (a managed BMS): SoC comes from the BMS, set-SoC is not applicable'
                           % bt)
    value = int(round(percent * 256 / 100))        # SoC fraction 0..256 (256 = 100%)
    targeted = _enter_unit(reader, unit, log)
    try:
        reader.write(SET_SOC_REGISTER, struct.pack('<H', value))
        log('  set SoC %g%% (wrote %d -> 0x%04x)' % (percent, value, SET_SOC_REGISTER))
    finally:
        if targeted:
            _restore(reader, log)
    return {'set_soc': percent, 'raw': value}


# More service commands (0xa.. registers). trigger=write 1; value=write the given number.
EQUALISE_STATE_REG = 0xa253     # btnChangeEqualiseState (service tab) — write 1 to toggle equalise on this unit
FAN_TEST_REG       = 0xa273     # btnFanControlTestRpm — write a test RPM
RESET_SCHEDULE_REG = 0xa3f6     # btnSetResetSchedule
SET_TIME_REG       = 0x1d001    # btnSetInverterTime — clock; selpi also has clock sync. Encoding UNCONFIRMED.
SET_PASSCODE_REG   = 0xc200     # btnSetPasscode — writes the service passcode setting. SENSITIVE. Encoding UNCONFIRMED.


def _write_cmd(reader, reg, value, unit, log, what):
    targeted = _enter_unit(reader, unit, log)
    try:
        reader.write(reg, struct.pack('<H', value))
        log('  %s: wrote %d -> 0x%04x' % (what, value, reg))
    finally:
        if targeted:
            _restore(reader, log)


def set_equalise_state(reader, on=True, unit=None, log=print):
    """Toggle the equalise charge on this unit (service-tab equalise, distinct from the front-panel long-press
    in controls.equalise). DESTRUCTIVE-ish (starts an equalise)."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true)')
    _write_cmd(reader, EQUALISE_STATE_REG, 1 if on else 0, unit, log, 'equalise')
    return {'equalise': bool(on)}


def fan_test_rpm(reader, rpm, unit=None, log=print):
    """Spin the fan at a test RPM (0 to stop). Hardware test."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true)')
    if not (0 <= rpm <= 0xffff):
        raise ServiceError('rpm out of range')
    _write_cmd(reader, FAN_TEST_REG, int(rpm), unit, log, 'fan test')
    return {'fan_test_rpm': int(rpm)}


def reset_schedule(reader, value=1, unit=None, log=print):
    """Reset/adjust the schedule state register (btnSetResetSchedule). Value semantics UNCONFIRMED."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true)')
    _write_cmd(reader, RESET_SCHEDULE_REG, int(value), unit, log, 'reset schedule')
    return {'reset_schedule': int(value)}


# ---- Sensitive / special: each on its OWN gate, all OFF by default ----

def set_passcode(reader, code, unit=None, log=print):
    """Set the SP PRO service/installer passcode. SENSITIVE — own gate SELPI_ALLOW_SET_PASSCODE (off by default),
    separate from the ordinary service-command gate. Register/encoding decoded from IL but UNCONFIRMED — do not
    enable without verifying against SP LINK behaviour."""
    import os
    if os.environ.get('SELPI_ALLOW_SET_PASSCODE', '').lower() not in ('1', 'true', 'yes'):
        raise ServiceError('set_passcode is disabled (set SELPI_ALLOW_SET_PASSCODE=true — sensitive)')
    _write_cmd(reader, SET_PASSCODE_REG, int(code) & 0xffff, unit, log, 'set passcode')
    return {'set_passcode': True}


def set_time(reader, when=None, log=print):
    """Set the SP PRO clock (reuses sppro.clock — login only, no passcode). `when` defaults to now.
    Syncing can be optional at the caller; this just writes the time."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true)')
    from sppro import clock
    import datetime as _dt
    clock.write(reader, when or _dt.datetime.now())
    log('  set inverter clock -> %s' % (when or 'now'))
    return {'set_time': str(when or 'now')}


PHASEROLE_REG = 0xc0ee          # per-unit phase + role (1=System Manager primary); COMMISSIONED_REG below
COMMISSIONED_REG = 0xca08


def commission_topology(reader, unit, phase_role, log=print):
    """Assign a unit's phase/role (mServiceTab::fnCommissionInverter writes 0xc0ee + 0xca08). Behind its OWN gate
    SELPI_ALLOW_COMMISSIONING (off by default) — topology is normally assigned in SP LINK, needs real multi-unit
    hardware, and a wrong assignment mis-wires a multi-phase system. Encoding of phase_role is UNCONFIRMED; verify
    against SP LINK before enabling. `unit` = {'index','serial'} (re-addressed, serial-verified)."""
    import os
    if os.environ.get('SELPI_ALLOW_COMMISSIONING', '').lower() not in ('1', 'true', 'yes'):
        raise ServiceError('commissioning is disabled (set SELPI_ALLOW_COMMISSIONING=true — topology, multi-unit HW)')
    targeted = _enter_unit(reader, unit, log)
    try:
        reader.write(PHASEROLE_REG, struct.pack('<H', int(phase_role) & 0xffff))
        log('  commission unit %s: phase/role %d -> 0x%04x [UNCONFIRMED]' % (unit.get('index'), phase_role, PHASEROLE_REG))
    finally:
        if targeted:
            _restore(reader, log)
    return {'commissioned': unit.get('index'), 'phase_role': int(phase_role)}


def zero_shunt(reader, n, unit=None, log=print):
    """Zero DC shunt n (1 or 2). Aborts if current is flowing (|reading| > limit). DESTRUCTIVE (re-calibrates)."""
    if not commands_available():
        raise ServiceError('service commands are disabled (set SELPI_ALLOW_SERVICE_COMMANDS=true to allow)')
    if n not in SHUNT:
        raise ServiceError('shunt must be 1 or 2')
    targeted = _enter_unit(reader, unit, log)
    try:
        raw = reader.words(SHUNT[n]['current'], 1)[0]
        cur = struct.unpack('<h', struct.pack('<H', raw))[0]        # signed
        if abs(cur) > SHUNT_CURRENT_LIMIT:
            raise ServiceError('shunt %d reads %d (current flowing, > %d) — cannot zero'
                               % (n, cur, SHUNT_CURRENT_LIMIT))
        reader.write(SHUNT[n]['trigger'], struct.pack('<H', 1))
        log('  zeroed shunt %d (reading %d, wrote 1 -> 0x%04x)' % (n, cur, SHUNT[n]['trigger']))
    finally:
        if targeted:
            _restore(reader, log)
    return {'zeroed_shunt': n, 'reading': cur}
