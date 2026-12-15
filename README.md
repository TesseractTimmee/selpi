# Selpi

Selpi is a local, vendor-app-free toolkit for the Selectronic SP PRO inverter/charger. It speaks the SP PRO's own protocol (the one SP LINK uses) over a direct serial/USB link or Select.Live to: read every value SP LINK's data screens show, back up and change configuration and service settings, download the event/data logs, and expose the inverter to Home Assistant (add-on + integration) and an optional ESPHome bridge.

Additional docs:

 * [Connecting](docs/connecting.md)
 * [Protocol](docs/protocol.md)
 * [Developing](docs/developing.md)
 * [Grafana / InfluxDB migration](docs/grafana-migration.md) (replacing the old Select.Live emulation)

# License / Warranty

See the [LICENSE](LICENSE.md) file for license rights and limitations (MIT).

For those unfamiliar please note that this means no warranty OF ANY KIND is granted with this code, further it is possible using this code may impact on any warranty from Selectronic.

# Getting Started

Ensure your device is [connecting](docs/connecting.md) to the SP Pro.

[Pipenv](https://github.com/pypa/pipenv) is used to control managed dependencies, if it's not already installed, install it:

```
$ pip install pipenv
[...]
Successfully installed certifi-2019.9.11 enum34-1.1.6 pip-19.3.1 pipenv-2018.11.26 setuptools-41.4.0 typing-3.7.4.1 virtualenv-16.7.6 virtualenv-clone-0.5.3
```

Install dependencies with:

```
$ pipenv install
```

The `./selpi` will try to launch `selpi` within the pipenv, so just run:

```
$ ./selpi
Loading .env environment variables...
usage: selpi.py [-h] [--log {info,debug,warning,error,critical}] {command} ...

positional arguments:
  {command}             command to run
    dump                dump memory to stdout
    proxy               expose SP PRO over TCP proxy
    scan                scan known addresses

options:
  -h, --help            show this help message and exit
  --log {info,debug,warning,error,critical}
                        log level
```

# Commands

 * `selpi live [--screen now,today,tech,dc,ac,...|all] [--json] [--list]`: every value SP LINK's data screens show (see docs/protocol.md "Live data").


Selpi uses a sub command structure meaning the base `selpi` accepts multiple commands that run it in different modes.

See `selpi --help` for a full list of commands, some commands are documented below.

Additional logging output can be printed with `selpi --log=debug ...`.

## proxy

The `proxy` command is used to expose the Selectronic SP PRO over TCP.

The listening address and port can be controlled from `.env.local`.

To start the proxy run:

```
$ ./selpi proxy
```

TP LINK can then be configured to connect to the device `selpi` is started on.

# Acknowledgements

The original `selpi` and its foundational protocol work are by [David Schoen](http://github.com/neerolyte), with foundational code and inspirational advice from [Justin Stafford](https://www.linkedin.com/in/justin-stafford-blueshift/).

This fork — the complete live-field catalogue, configuration and service read/write support, the Home Assistant add-on + integration, and the ESPHome bridge — is developed and maintained by [Tesseract](https://github.com/TesseractTimmee).

## Configuration backup and data logs

Built from the protocol decoded in [docs/protocol.md](docs/protocol.md) (SP PRO firmware 15.47, SP LINK 16.11).

```
selpi config show InitialReturnVoltage        # named settings with address and raw value
selpi config backup --out backups/            # Config_<time>.SPLC + ServiceSettings_<time>.CSV (SP LINK format)
selpi config backup --json --out backups/     # names, addresses and values as JSON
selpi config set GeneratorWarmUp 2 --yes      # change one setting (asks for the SP LINK passcode)
selpi logs --since 2026-11-14 --out logs/     # EventData / DetailedData / DailySummaryData CSVs (SP LINK format)
```

`logs` writes download mode (`0xa251`) and each log's range register, nothing else.
Requests are retried on a new connection, because Select.Live occasionally drops a reply.

**Revert to a backup (web UI).** On the Backups page, *revert…* next to a saved backup reads the unit and stages
every setting that differs from that backup as pending edits on the Configuration page, where the normal checks,
passcode and write apply (only the changed settings are written; a before/after backup is kept). Settings selpi
keeps read-only (installer / factory, two-word, not on this unit) are listed as not reverted, with the reason.

### Configuration writes

`config set` writes one setting; the add-on's Configuration page writes several. Writes are **validated on
hardware** (every encoding round-tripped on a real SP PRO; wrong-passcode and out-of-range writes are refused)
and ask for the SP LINK passcode each time. Each change is checked against SP LINK's own rules + ranges, backs
up the full configuration first, writes in one unlock session, always relocks, and reads back every change.
In the add-on they are **off by default** (`allow_config_writes`). **Installer-only** (AS4777 grid-protection /
Volt-Var / Volt-Watt / Region) and **factory-mode** settings are **read-only by default** — made writable only
behind `SELPI_ALLOW_INSTALLER_WRITES` / `SELPI_ALLOW_FACTORY_WRITES` (both off; installer = AS4777 grid-protection
with DNSP/CEC implications, factory = Selectronic calibration). Writing to a live inverter changes how it runs
your power system: review each change first. On a multi-unit system, `write_all_units` writes the config to every
inverter, as SP LINK does.

### Service commands

The SP PRO service-tab actions (`selpi service ...`, or the add-on's **Service** page): energy/hours counter
resets, the **Managed-AC-Solar (Kaco/Fronius) link-error reset**, **DC shunt zero** (aborts if current is
flowing), **set-SoC** (refused on a managed BMS), equalise, fan test, and set-time. These are momentary register
writes needing no unlock or passcode. The operational ones are **enabled by default** (`SELPI_ALLOW_SERVICE_COMMANDS=false`
to disable); **set-passcode** (`SELPI_ALLOW_SET_PASSCODE`) and **commissioning/topology** (`SELPI_ALLOW_COMMISSIONING`)
have their own gates, off by default. Per-unit with `--unit N`. `selpi service list` shows every gate's state.
Note: the set-passcode / commissioning value encodings are not yet hardware-verified.
