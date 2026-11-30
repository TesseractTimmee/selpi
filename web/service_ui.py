"""Web backend for the Service panel: the gated command catalogue (what the UI shows) and the dispatcher
that runs one command. Every command refuses in sppro.service unless its gate env var is set, so a disabled
command surfaces as a 403 in the UI with the gate to enable."""
import os

from sppro import service


class Gated(Exception):
    pass


class BadRequest(Exception):
    pass


# command -> {gate, fields:[{name,type,...}], desc}. `fields` drive the UI inputs.
COMMANDS = {
    'reset':        {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Reset a counter / Kaco(Fronius) link errors',
                     'fields': [{'name': 'which', 'type': 'choice', 'choices': sorted(service.RESETS)}]},
    'zero_shunt':   {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Zero a DC shunt (aborts if current flowing)',
                     'fields': [{'name': 'n', 'type': 'choice', 'choices': [1, 2]}]},
    'set_soc':      {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Set battery SoC % (refused on a BMS)',
                     'fields': [{'name': 'percent', 'type': 'number', 'min': 0, 'max': 100}]},
    'set_equalise_state': {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Start/stop a service-tab equalise',
                     'fields': [{'name': 'on', 'type': 'bool'}]},
    'fan_test_rpm': {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Spin the fan at a test RPM (0 to stop)',
                     'fields': [{'name': 'rpm', 'type': 'number', 'min': 0, 'max': 65535}]},
    'set_time':     {'gate': 'SELPI_ALLOW_SERVICE_COMMANDS', 'desc': 'Set the inverter clock (reuses clock sync)',
                     'fields': [{'name': 'when', 'type': 'datetime', 'optional': True}]},
    'set_passcode': {'gate': 'SELPI_ALLOW_SET_PASSCODE', 'desc': 'Set the service passcode (sensitive)',
                     'fields': [{'name': 'code', 'type': 'number'}]},
    'commission_topology': {'gate': 'SELPI_ALLOW_COMMISSIONING', 'desc': 'Assign phase/role (topology — careful)',
                     'fields': [{'name': 'phase_role', 'type': 'number'}]},
}


def _on(var):
    return os.environ.get(var, '').lower() in ('1', 'true', 'yes')


def catalogue():
    """Gate states + the command list for the Service panel."""
    cmds = []
    for name, meta in COMMANDS.items():
        cmds.append({'command': name, 'desc': meta['desc'], 'gate': meta['gate'],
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
