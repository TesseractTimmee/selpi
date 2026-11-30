"""`selpi service ...` — SP PRO service-tab commands (resets, shunt zero, set-SoC, equalise, fan test,
set-time, set-passcode, commission). All are OFF unless their gate env var is set (see `selpi service list`).
Per-unit on a multi-unit system with --unit N (serial-verified re-address).

  selpi service list
  selpi service reset kaco_link_errors
  selpi service zero-shunt 1
  selpi service set-soc 55
  selpi service equalise [--off]
  selpi service fan-test 1200
  selpi service set-time [--when 2026-12-25T13:37]
"""
import datetime

from sppro import service, multiphase
from sppro.reader import Reader


def _reader():
    return Reader()


def _unit(reader, index):
    if index is None or int(index) == 0:
        return None
    serials = multiphase.serial_list(reader)          # {index: serial}
    if int(index) not in serials:
        raise SystemExit('no unit %s (units: %s)' % (index, sorted(serials)))
    return {'index': int(index), 'serial': serials[int(index)]}


def run_list(args):
    import os
    gates = {
        'operational (reset / zero-shunt / set-soc / equalise / fan-test / set-time / reset-schedule)':
            'SELPI_ALLOW_SERVICE_COMMANDS',
        'installer settings (AcSolar / AS4777 grid) via `config set`': 'SELPI_ALLOW_INSTALLER_WRITES',
        'factory settings via `config set`': 'SELPI_ALLOW_FACTORY_WRITES',
        'set-passcode': 'SELPI_ALLOW_SET_PASSCODE',
        'commission (topology)': 'SELPI_ALLOW_COMMISSIONING',
    }
    print('service command gates (all change a live inverter — enable deliberately):')
    for what, var in gates.items():
        on = os.environ.get(var, '').lower() in ('1', 'true', 'yes')
        print('  [%s] %-28s %s' % ('on ' if on else 'off', var, what))
    print('\nresets:', ', '.join(sorted(service.RESETS)))


def run_reset(args):
    r = _reader()
    print(service.reset(r, args.which, unit=_unit(r, args.unit)))


def run_zero_shunt(args):
    r = _reader()
    print(service.zero_shunt(r, args.n, unit=_unit(r, args.unit)))


def run_set_soc(args):
    r = _reader()
    print(service.set_soc(r, args.percent, unit=_unit(r, args.unit)))


def run_equalise(args):
    r = _reader()
    print(service.set_equalise_state(r, not args.off, unit=_unit(r, args.unit)))


def run_fan_test(args):
    r = _reader()
    print(service.fan_test_rpm(r, args.rpm, unit=_unit(r, args.unit)))


def run_set_time(args):
    r = _reader()
    when = datetime.datetime.fromisoformat(args.when) if args.when else None
    print(service.set_time(r, when))


def run_set_passcode(args):
    r = _reader()
    print(service.set_passcode(r, args.code, unit=_unit(r, args.unit)))


def run_commission(args):
    r = _reader()
    print(service.commission_topology(r, _unit(r, args.unit) or {'index': 0, 'serial': None}, args.phase_role))


def add_parser(subparsers):
    p = subparsers.add_parser('service', help='SP PRO service-tab commands (gated; see `service list`)')
    sub = p.add_subparsers(metavar='{list,reset,zero-shunt,set-soc,equalise,fan-test,set-time,set-passcode,commission}')

    def _u(sp):
        sp.add_argument('--unit', type=int, default=None, help='target inverter index on a multi-unit system')

    sub.add_parser('list', help='show the command gates + their state').set_defaults(func=run_list)
    rs = sub.add_parser('reset', help='reset a counter / the Kaco(Fronius) link errors'); _u(rs)
    rs.add_argument('which', choices=sorted(service.RESETS)); rs.set_defaults(func=run_reset)
    zs = sub.add_parser('zero-shunt', help='zero a DC shunt (aborts if current is flowing)'); _u(zs)
    zs.add_argument('n', type=int, choices=(1, 2)); zs.set_defaults(func=run_zero_shunt)
    ss = sub.add_parser('set-soc', help='set battery SoC %% (refused on a BMS)'); _u(ss)
    ss.add_argument('percent', type=float); ss.set_defaults(func=run_set_soc)
    eq = sub.add_parser('equalise', help='start/stop a service-tab equalise'); _u(eq)
    eq.add_argument('--off', action='store_true'); eq.set_defaults(func=run_equalise)
    ft = sub.add_parser('fan-test', help='spin the fan at a test RPM (0 to stop)'); _u(ft)
    ft.add_argument('rpm', type=int); ft.set_defaults(func=run_fan_test)
    st = sub.add_parser('set-time', help='set the inverter clock (reuses the clock sync)')
    st.add_argument('--when', help='ISO datetime (default: now)'); st.set_defaults(func=run_set_time)
    sp = sub.add_parser('set-passcode', help='set the service passcode (own gate)'); _u(sp)
    sp.add_argument('code', type=int); sp.set_defaults(func=run_set_passcode)
    cm = sub.add_parser('commission', help='assign phase/role (own gate; topology)'); _u(cm)
    cm.add_argument('phase_role', type=int); cm.set_defaults(func=run_commission)
