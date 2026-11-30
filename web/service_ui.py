"""Web backend for the Service panel: the gated command catalogue (what the UI shows) and the dispatcher
that runs one command. Every command refuses in sppro.service unless its gate env var is set, so a disabled
command surfaces as a 403 in the UI with the gate to enable."""
import os

from sppro import service


class Gated(Exception):
    pass


class BadRequest(Exception):
    pass


# readable names for the counter/link resets (value sent -> label shown)
RESET_LABELS = {
    'kaco_link_errors': 'AC solar link errors', 'ac_input_energy': 'AC input energy',
    'ac_export_energy': 'AC export energy', 'ac_solar_kaco_energy': 'AC solar energy',
    'batt_in_energy': 'Battery in energy', 'batt_out_energy': 'Battery out energy',
    'ac_input_hours': 'AC input hours', 'fan_life': 'Fan life',
}

# command -> {label (readable), gate, desc, fields}. A field's `suffix` renders after the input (a unit); fields
# carry no redundant prefix label — the command name already says what it is.
COMMANDS = {
    'reset':        {'label': 'Reset counter', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Reset an energy/hours counter or the AC-coupled solar link errors',
                     'fields': [{'name': 'which', 'type': 'choice',
                                 'choices': [{'value': k, 'label': RESET_LABELS.get(k, k)} for k in sorted(service.RESETS)]}]},
    'zero_shunt':   {'label': 'Zero shunt', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Zero a DC shunt (aborts if current is flowing)',
                     'fields': [{'name': 'n', 'type': 'choice', 'choices': [{'value': 1, 'label': 'Shunt 1'},
                                                                            {'value': 2, 'label': 'Shunt 2'}]}]},
    'set_soc':      {'label': 'Set SoC', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Set battery State of Charge (refused on a managed BMS)',
                     'fields': [{'name': 'percent', 'type': 'number', 'suffix': '%', 'min': 0, 'max': 100}]},
    'set_equalise_state': {'label': 'Equalise', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Start or stop an equalise charge',
                     'fields': [{'name': 'on', 'type': 'bool', 'suffix': 'start'}]},
    'fan_test_rpm': {'label': 'Fan test', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Spin the fan at a test speed (0 to stop)',
                     'fields': [{'name': 'rpm', 'type': 'number', 'suffix': 'rpm', 'min': 0, 'max': 65535}]},
    'set_time':     {'label': 'Set clock', 'gate': 'SELPI_ALLOW_SERVICE_COMMANDS',
                     'desc': 'Set the inverter clock', 'fields': [{'name': 'when', 'type': 'datetime',
                                 'optional': True, 'suffix': '(blank = now)'}]},
    'set_passcode': {'label': 'Set passcode', 'gate': 'SELPI_ALLOW_SET_PASSCODE', 'desc': 'Set the service passcode',
                     'fields': [{'name': 'code', 'type': 'number'}]},
    'commission_topology': {'label': 'Commission', 'gate': 'SELPI_ALLOW_COMMISSIONING',
                     'desc': 'Assign phase / role (topology — careful on a multi-unit system)',
                     'fields': [{'name': 'phase_role', 'type': 'number', 'suffix': 'phase/role'}]},
}


def _on(var):
    return os.environ.get(var, '').lower() in ('1', 'true', 'yes')


def catalogue():
    """Gate states + the command list for the Service panel."""
    cmds = []
    for name, meta in COMMANDS.items():
        cmds.append({'command': name, 'label': meta['label'], 'desc': meta['desc'], 'gate': meta['gate'],
                     'enabled': _on(meta['gate']), 'fields': meta['fields']})
    return {'commands': cmds,
            'gates': {g: _on(g) for g in sorted({m['gate'] for m in COMMANDS.values()} |
                                                {'SELPI_ALLOW_INSTALLER_WRITES', 'SELPI_ALLOW_FACTORY_WRITES'})}}


def run(reader, command, args, unit):
    """Dispatch one service command (reader is held by the caller). unit = {'index','serial'} or None."""
    if command not in COMMANDS:
        raise BadRequest('unknown command %r' % command)
    fn = getattr(service, command)
    try:
        if command == 'reset':
            out = fn(reader, args['which'], unit=unit)
        elif command == 'zero_shunt':
            out = fn(reader, int(args['n']), unit=unit)
        elif command == 'set_soc':
            out = fn(reader, float(args['percent']), unit=unit)
        elif command == 'set_equalise_state':
            out = fn(reader, bool(args.get('on', True)), unit=unit)
        elif command == 'fan_test_rpm':
            out = fn(reader, int(args['rpm']), unit=unit)
        elif command == 'set_time':
            import datetime
            when = datetime.datetime.fromisoformat(args['when']) if args.get('when') else None
            out = fn(reader, when)
        elif command == 'set_passcode':
            out = fn(reader, int(args['code']), unit=unit)
        elif command == 'commission_topology':
            out = fn(reader, unit or {'index': 0, 'serial': None}, int(args['phase_role']))
        else:
            raise BadRequest('command %r not wired' % command)
    except service.ServiceError as e:
        raise Gated(str(e))
    except (KeyError, ValueError) as e:
        raise BadRequest('bad arguments: %s' % e)
    return out
