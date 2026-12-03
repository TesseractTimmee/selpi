# Protocol

The communication protocol with the SP Pro appears to consist of requests for blocks of memory, with knowledge of the structures in that memory to be reimplemented by the requested.

<!-- TOC -->

- [Protocol](#protocol)
- [Memory space](#memory-space)
- [Messages](#messages)
	- [Query](#query)
	- [Write](#write)
	- [Example Messages](#example-messages)
		- [Hello](#hello)
- [Authentication](#authentication)

<!-- /TOC -->

# Memory space

Memory is addressed as 2 byte words.

Memory of interest appears to be within the 0xa000 - 0xafff range.

# Messages

## Query

A query request consists of:

    TLAAAACC

where:

 * T is the message type - Q for Query.
 * L is a byte indicating the number (length) of 2 byte words to return (0x00 will return 1 word).
 * AAAA is a little endian word address (shifting the address by 1 shifts by 2 bytes).
 * CC is a Cyclic Redundancy Check.

A query response consists of:

 * TLAAAACC the exact bytes from the query (including CRC).
 * MM the requested memory (the number of 2 byte words specified by L + 1).
 * CC CRC of the query + memory.

It's possible to request between 0-255 bytes of memory, 

## Write

A write request consists of:

    TLAAAACCDDCC

where:

 * T is the message type - W for Write.
 * L is a byte indicating the number (length) of 2 byte words to be written.
 * AAAA is a little endian word address (shifting the address by 1 shifts by 2 bytes).
 * CC is a Cyclic Redundancy Check (everything to the left).
 * DD is the data to write, between 1 and 256 words (as specified by L + 1).

## Example Messages

### Hello

Prior to authentication SP LINK sends a request for 0 words from `0xa000` and the SP Pro will respond with the appropriate CRC calculation.

E.g:

```
Query:    0x510000a000009d4b
            TTLLAAAAAAAACCCC
Response: 0x510000a000009d4b0100d819
            TTLLAAAAAAAACCCCMMMMCCCC
```

# Authentication

There are two separate mechanisms.

## Connection login

* **Direct serial / TCP:** the SP PRO does not answer until the client logs in: read 8 words at `0x1f0000`,
  append the password space-padded to 32 bytes, MD5 it, and write the (byte-swapped) digest back to `0x1f0000`
  (see `memory/protocol.py`).
* **Select.Live (`select.live:7528`, TLS):** a text handshake authenticates the account, after which the
  connection is a transparent tunnel to the SP PRO's serial port. No `0x1f0000` login is needed (SP LINK never
  sends one over Select.Live, and reads work without it):

```
S: LOGIN
C: USER:<account e-mail>:<account password>
S: OK
C: LIST DEVICES            (optional)
S: DEVICES:1 / DEVICE:<id>
C: CONNECT:<id>
S: READY                   (from here on: raw Q/W frames)
```

SP LINK negotiates TLS 1.0 (AES256-SHA). Select.Live occasionally fails to deliver a reply; it then closes
the connection about 60 s later, so clients should keep transfers short (e.g. download logs by date range)
and reconnect on failure.

## Write unlock (SP LINK passcode)

Writing configuration needs a passcode, the one SP LINK asks for before "Configure SP PRO". SP LINK sends
it to the unit, and **the SP PRO checks it** (SP LINK 16.11 `fnAskForAndVerifyPasscode`): an unknown code
leaves it locked. SP LINK also has a separate factory passcode field, so there are higher access levels;
whether the unit itself limits which settings each level may write (or only SP LINK's screens do) is not
known. SP LINK does:

1. write `0x0000` to `0xca14` (reads `0xffff` normally)
2. write the passcode (decimal, one word) to `0xa001`, then `0x0000` to `0xa001`
3. write the configuration blocks (below)
4. write `0x0000` to `0xa002`, then `0xffff` to `0xca14`

Groups SP LINK conditionally hides are tagged with `visibility` in `settings_layout.json` (matching SP LINK's own show/hide behaviour): `legacy` (SP LINK's "Show Legacy Settings" checkbox: Inverter Lockout, AC Export Power Limit, AC/Charger Input Lockout, Grid Capacity Schedule, Power Override), `unreleased` (dev-flag-gated, always hidden: Managed DC Coupled Solar, Battery Discharge Surge). The web page hides these by default and reveals them under "show hidden" with a category badge. Not yet matched: batteryless-mode hiding (needs the connect-time factory block, see export limit) and the per-mode groups (Generation Management / DRM / Volt-Var shown by their mode).

Writes require only the unit's **memory-map version** to match this build's (that is the setting-address layout); config/service/log-format version differences are warned about but don't block writes, because `min_version` / the per-setting availability check already gate which settings a given firmware has. So a unit on the same memory map but a different config version can be read and written (to the settings it has); a different memory map warns and refuses writes. Only the memory maps this build already carries are supported; others are out of scope.

Settings carry `min_version` where SP LINK only exposes them from a given SP PRO config-settings version (from its `InhibitNewFunctionsIn*Area`): on older firmware SP LINK greys them out, and selpi shows them read-only with a "needs firmware vN" note (`config show` says so too). The Powerchain multi-phase settings (`AdvancedMultiPhaseStructure` "Powerchain Plan", `AdvancedMultiphaseNumberOfWorkers` "Powerchain Inverters per Phase", `AdvancedMultiPhasePhase`) need config version 38; a rule refuses a Powador string-inverter port with more than one inverter per phase. Multi-unit structure checks need the runtime detected-inverter list and are not done.

Some settings are marked `installer_only` in `settings_meta.json` (AS4777 grid-protection window, Volt-Var / Volt-Watt, the battery charge-voltage window). SP LINK keeps these behind an installer code; it is a SP LINK UI gate, not firmware-enforced, so selpi reads and displays them but keeps them read-only (`selpi config set` refuses them and the web page shows them without an editable control). Change them in SP LINK.

Setting meanings, SP LINK's screen layout and its validation are in `sppro/settings_meta.json`, `sppro/settings_layout.json` and `sppro/settings_rules.json` (used by `sppro/settings.py`): per setting the kind (pick-list labels, scaling, time, packed day/month), SP LINK's limits and units, where SP LINK shows it, and SP LINK's cross-setting rules and send-time checks. DC voltages are stored in mV per cell (x 12 / 24 / 60 cells for 24 / 48 / 120 V models; the model is the low byte of `0xa05d`).

`selpi config set NAME VALUE` (`sppro/config_write.py`) does this for one setting: dry run without `--yes`; with
it, it asks for the passcode, refuses unless the unit is idle and on the verified versions, backs up the whole
configuration, relocks even after an error and reports every word that changed. SP LINK always rewrites every block, but single-word writes work too (tested 17 Nov 2026 with
`tools/write_test.py`, InitialReturnVoltage `0xc185` 2183 → 2184 → 2183): SP LINK also sets download mode
`0xa251` = 1 before step 1 and 0 after step 4; after step 2 `0xa002` reads 1 (unlocked). Each write is
echoed; read-back showed only the target word changed.

Setting the clock (`0x1d0011`, see `commands/settime.py`) and the log range registers below work without it.

# Configuration

SP LINK reads and writes the whole configuration as these blocks (word addresses):

| Block | Words | Content |
|---|---|---|
| `0xc000` | 197 | Common settings, slot 0–196 |
| `0xc0e5` | 18 | Common settings, slot 197–214 (written as `0xc0e5`×9 + `0xc0ef`×8 in SP LINK 16.11) |
| `0xc100` | 125 | Application type settings |
| `0xc180` | 60 | Battery type settings |
| `0xc800` | 193 | System scheduler settings |
| `0xc201` | 40 | Service settings (read only by SP LINK) |

SP LINK's configuration file (`.SPLC`, CSV, "Configuration Settings Version Number: 48") lists the raw
word values under the firmware's variable names, in sections `COMMON` / `APPLICATION TYPE` / `BATTERY TYPE` /
`SYSTEM SCHEDULER`. Slot *n* of a section is at the block base + *n* (Common slots ≥ 197 continue at
`0xc0e5`); unnamed slots are reserved. All 623 named settings of SP PRO firmware 15.47 were verified this way
(mapping in `docs/config-map.json`). Example: `InitialReturnVoltage` = `0xc185`, in mV per cell
(2183 × 24 cells = 52.4 V on a 48 V system).

# Scale factors

`0xa028`–`0xa02d`: `CommonScaleForAcVolts`, `AcCurrent`, `DcVolts`, `DcCurrent`, `Temperature`,
`InternalVoltages`. Log records repeat most of them, so each record can be converted on its own. The
conversions are the ones in `memory/converter.py` (DC V = raw × DcVolts / 327680; DC A = raw × DcCurrent /
327680; AC W = raw × AcV × AcI / (32768 × 800), signed variant / (32768 × 100); Wh = raw × 24 × V × I /
3276800; °C = raw × Temperature / 32768; % = raw / 256).

# Data logs

Four logs, each a ring of fixed-size records spread over one or more memory segments, timestamps as `uint32`
seconds since 2001-01-01 00:00 **local time**.

| Log | Descriptor | Range write | Result | Record | Example segments |
|---|---|---|---|---|---|
| Operational events | `0xa2a7` | `0xa2d4` | `0xa2d8` | 36 words | `0xd8000–0xdffff`, `0xe0000–0xe7fff` |
| Alerts | `0xa266` | `0xa293` | `0xa297` | 36 words | `0xe8000–0xeffff`, `0xf0000–0xf7fff` |
| Detailed (15 min) | `0xa335` | `0xa374` | `0xa378` | 44 words | 12 segments `0x80000–…` |
| Daily summary | `0xa2e8` | `0xa321` | `0xa325` | 36 words | `0xc8000–0xcffff`, `0xd0000–0xd7fff` |

* **Descriptor** (5 words): segment count, record size (words), newest record address (`uint32`), capacity
  (records). It is followed by the segment list: per segment a start and end address (`uint32` each).
* **Download:** write `0x0001` to `0xa251` (download mode), then per log write the range (5 words:
  `uint32` from, `uint32` to, `0x0001`; the range register is followed directly by the result block, so
  the 5th word is the result's status word and writing 1 starts the search), poll the result (6 words: status, `uint32` first record address,
  `uint32` last record address, count; status 1 = searching, 3 = found, 4 = none), read the records from
  first to last (following the segments), and finally write `0x0000` to `0xa251`.
* SP LINK's CSV export encodes each event's record address in the timestamp fraction:
  `816593971.371392` → record at `0x80000 + 371392`.

## Detailed data record (44 words)

| Word | Field | Type / conversion |
|---|---|---|
| 0 | timestamp | uint32 |
| 2 | Inverter AC power (avg) | int32, AC W |
| 4, 6, 8, 10 | DC input, DC output, battery in, battery out (kWh this interval) | uint32, Wh |
| 12–14 | DC voltage avg, min, max | DC V |
| 15–17 | DC mid voltage avg, at min DC V, at max DC V | DC V |
| 18–20 | Inverter DC current, shunt 1, shunt 2 (avg) | int16, DC A |
| 21–23 | Load AC power avg, load max, AC input power | int16, AC W signed |
| 24 | AC load voltage | AC V (raw × AcV / 327680) |
| 25 | AC load frequency | /100 Hz |
| 26–28 | Transformer, heatsink, battery temperature (max) | °C |
| 29, 30 | AC-coupled power (avg), AC-coupled energy | AC W signed, Wh |
| 31 | State of charge | /256 % |
| 32–35 | AC input, AC load, shunt 1, shunt 2 kWh | Wh (AC, AC, DC, DC) |
| 36, 37 | (unknown small counters, 0–10) | |
| 38 | AC export kWh | AC Wh |
| 39–43 | scale factors AcV, AcI, DcV, DcI, Temperature | |

## Event / alert record (36 words)

| Word | Field | Type / conversion |
|---|---|---|
| 0 | timestamp | uint32 |
| 2 | event code (see table) | uint16 |
| 3, 4 | DC voltage, DC mid voltage | DC V |
| 5–7 | Inverter DC current, shunt 1, shunt 2 | int16, DC A |
| 8, 10 | Load AC power, inverter AC power | int32, AC W |
| 12 | AC input power | int16, AC W signed |
| 13 | AC load voltage | AC V |
| 14 | State of charge | /256 % |
| 15 | AC frequency | /100 Hz |
| 16–21 | Transformer, heatsink 1, heatsink 2, battery, internal, power module temperature | °C |
| 22 | Operational mode | 2 = On, 3 = Sync |
| 23 | Battery charge mode | 0 = Initial, 1 = Bulk, 3 = Short Term Float |
| 24 | Contactor state | 1 = AcSourceOpened-InverterClosed, 3 = AcSourceClosed-InverterClosed |
| 25 | Generator status | 0 = Not Running, 10 = AC Source Present |
| 26, 27 | Generator start / running reason | 0 = Not Running |
| 28 | DC battery cable loss | DC W (raw × DcV × DcI / 3276800) |
| 29 | Fan speed | /256 % |
| 30 | BMS state of health | /256 % |
| 31, 33 | Discharge / charge current target | int16 × 100/256 A |
| 32, 34, 35 | scale factors AcI, DcI, Temperature | |

## Daily summary record (36 words)

| Word | Field | Type / conversion |
|---|---|---|
| 0 | timestamp (23:59:59 of the day) | uint32 |
| 2, 4 | DC input, DC output kWh (day) | uint32, DC Wh |
| 6, 8 | Battery in, battery out kWh (lifetime) | uint32, DC Wh |
| 10, 12 | AC input, AC load kWh (lifetime) | uint32, AC Wh |
| 14, 16 | Shunt 1, shunt 2 kWh (lifetime) | int32, DC Wh |
| 18 | AC input hours | uint32 minutes |
| 20 | AC export kWh | uint32, AC Wh |
| 22 | Inverter DC kWh | uint32, DC Wh |
| 24 | Modulation hours | uint32 minutes |
| 26 | Float hours today | uint16 minutes |
| 27–28 | AC-coupled solar kWh (lifetime) | uint32 **high word first**, AC Wh |
| 29 | Battery charge efficiency index | /2048 |
| 30–34 | scale factors AcV, AcI, DcV, DcI, Temperature | |

## Event codes

The complete operational (346) and alert (271) tables and all status enums are in `sppro/splink_tables.json`,
matching SP LINK 16.11's texts; the codes below were seen on a real unit.

### Seen 14–17 Nov

| Code | Type | Description |
|---|---|---|
| 4 | Operational | Charger - Initial Stage Start |
| 5 | Operational | Charger - Initial Stage End |
| 6 | Operational | Charger - Bulk Stage Start |
| 89 | Operational | AC Mode - Support (DC to AC Load) |
| 90 | Operational | AC Mode - Charge (AC Source to DC) |
| 91 | Operational | AC Mode - Export (DC to AC Source) |
| 98 | Operational | Relay 4 - On |
| 99 | Operational | Relay 1 - Off |
| 100 | Operational | Relay 2 - Off |
| 101 | Operational | Relay 3 - Off |
| 106 | Operational | Digital Control Out 1 - Off |
| 107 | Operational | Digital Control Out 2 - Off |
| 108 | Operational | Digital Control Out 3 - Off |
| 109 | Operational | Digital Control Input 1 - On |
| 110 | Alert | Unit - Real Time Clock - Reading newer time |
| 112 | Operational | Digital Control Input 4 - On |
| 113 | Operational | Digital Control Input 1 - Off |
| 116 | Operational | Digital Control Input 4 - Off |
| 148 | Operational | Generator Controller - Remain On - AC load is greater than Generator Remain On setting |
| 149 | Operational | Generator Controller - Remain On - AC load is lower than Generator Remain On setting |
| 178 | Operational | AC Mode - Standalone begin |
| 179 | Operational | AC Mode - Standalone end |
| 201 | Operational | AC Mode - Synchronised begin |
| 202 | Operational | AC Mode - Synchronised end |
| 231 | Operational | Digital Input - Grid Available selected |
| 232 | Operational | Digital Input - Grid Available inactive |
| 238 | Operational | Digital Input - Grid Fail Available selected |
| 239 | Operational | Digital Input - Grid Fail Available inactive |
| 275 | Operational | AC Source - Minimum Sync Voltage detected (S) |
| 304 | Operational | Solar Hybrid Priority 3 - Digital Input Asserted |
| 305 | Operational | Solar Hybrid Priority 3 - Digital Input De-asserted |
| 320 | Operational | Solar Hybrid Priority 3 - Begin |
| 321 | Operational | Solar Hybrid Priority 3 - End |
| 322 | Operational | Solar Hybrid Priority 4 - Begin |
| 323 | Operational | Solar Hybrid Priority 4 - End |
| 324 | Operational | Solar Hybrid Priority 5 - Begin |
| 325 | Operational | Solar Hybrid Priority 5 - End |
| 326 | Operational | Solar Hybrid Priority 6 - Begin |
| 327 | Operational | Solar Hybrid Priority 6 - End |
| 328 | Operational | Solar Hybrid Priority 7 - Begin |
| 329 | Operational | Solar Hybrid Priority 7 - End |
| 330 | Operational | Solar Hybrid Priority 8 - Begin |
| 331 | Operational | Solar Hybrid Priority 8 - End |
| 332 | Operational | Solar Hybrid SoC Recovery Begin |
| 333 | Operational | Solar Hybrid SoC Recovery End |
| 368 | Operational | System - Phase shift above threshold |

# Live data (SP LINK's data screens)

`sppro/live_fields.json` lists every value SP LINK's data screens show (288 fields: 249 numbers, 21 status
codes, 18 raw such as serial numbers), matching SP LINK 16.11, memory map version 31.
selpi adds four derived fields of its own (`"derived"` in the table, no SP LINK name): `ac_source_power_in/out`
and `dc_battery_power_in/out`, the signed powers split into >= 0 parts (the SP PRO reports import and charging as
negative), so averages and statistics don't net the two directions out.
`grid_power_in/out` and `generator_power_in` split the AC source further: only while the inverter is synchronised to
the AC source (Output Mode `0xa07d` = 3 Sync, the live side of the "AC Mode - Synchronised begin/end" events), and by
Generator Status (`0xa096`): a generator state (1 Running, 6 Starting: the two-stage start carries the loads
before the charger, 8 Stopping) = generator, anything else = grid (the generator doesn't run on grid, and units
without a generator report e.g. Not Available / Disabled); not synchronised = 0 for both.
`selpi live` reads them; values were checked against the SP PRO's Modbus map on 17 Nov 2026 (load, inverter, grid, solar
power; reactive power; voltages; frequencies; battery V/SoC/power; today's energies; generator status; solar
hybrid priority; run hours all agree).

SP LINK reads one block per screen and indexes into it:

| Screen | Block | Examples |
|---|---|---|
| Now | `0xa058` × 85 | inverter AC power `0xa058` (s32), reactive `0xa05a`, battery V `0xa05c`, solar hybrid active `0xa070`, charge mode `0xa07c`, output mode `0xa07d`, gen start/run reason `0xa07e`/`0xa07f`, AC source status `0xa080`, SoC `0xa081`, source reactive `0xa082`, battery A `0xa084` (s32), shunt A/kW `0xa086`–`0xa089`, AC source V/A/Hz `0xa095`/`0xa08c`/`0xa08d`, load V/Hz `0xa090`/`0xa092`, load power `0xa07a` (s32), generator status `0xa096`, AC solar total `0xa09b`, grid power `0xa0ab` |
| Today | `0xa0af` × 68 | DC in/out `0xa0af`/`0xa0b1` (u32), battery in/out `0xa0b5`/`0xa0b7` (u32), AC load/input/export `0xa0ec`/`0xa0f0`/`0xa0ed`, AC solar `0xa0f2`, run/AC-input/float minutes `0xa0c1`/`0xa0c0`/`0xa0bc` |
| Technical | `0xa015` × 154 | DC inverter V `0xa02e`, battery power `0xa02f` (s32), temperatures `0xa037`–`0xa03e`, fan `0xa042`, midpoint `0xa046`, equalise/recharge days `0xa047`/`0xa048`/`0xa06e`/`0xa06f`, digital/analogue inputs `0xa052`–`0xa057` |
| Service | `0xa03f` × 73 | total run time `0xa03f` (u32, minutes) |
| DC history | `0xa127` × 140 | DC/inverter/shunt/battery kWh: previous day, 7/30/365 day, year, resettable, total |
| AC history | `0xa1ca` × 103, `0xa36e` × 18 | AC load/input/export/solar kWh and AC-input hours, same periods; lifetime totals at `0xa36e`–`0xa37f` |

Conversions (SP LINK shows kW/kWh): AC kW = raw × AcV × AcI / 3276800 / 1000 (16-bit) or / 26214400 / 1000
(32-bit); kWh = raw × 24 × V × I / 3276800 / 1000; V = raw × scale / 327680; A = raw × scale / 327680;
Hz = raw / 100; % = raw / 256; °C = s16 × Temperature / 32768; hours = minutes / 60.

Corrections to the older selpi variable map (`memory/variable.py`, an older memory map): load power is
`0xa07a` (not `0xa093`), grid power `0xa0ab` (not `0xa08a`); `DCkWhIn/OutToday` (`0xa0af`/`0xa0b1`) are the
inverter's DC energy including shunts, battery in/out today are `0xa0b5`/`0xa0b7`.

The memory-map version SP LINK branches on (`InverterMemoryMapVersionNumber`, newest 31) is reported at connect;
fields differ for versions below 20–25.

## Modbus profiles

This SP LINK (16.11, non-installer download) has no Modbus profile setting: only `ModbusRtuPort` (line format)
and `ModbusRtuAddress`. Modbus runs in the comms card (ACC) firmware; SP LINK embeds encrypted firmware images
(`ACC.bin`, `SP_PRO_V14_58.bin`, `SP_PRO_V12_25_*.bin`, `G3Unified.bin`; entropy 8.0) and only CRC-checks and
sends them, so the Modbus map can't be read from SP LINK. An installer build of SP LINK may differ.

# Other registers seen

| Address | Seen as |
|---|---|
| `0xa000` | 1; first request of every session ("hello") |
| `0xa114` | SP LINK writes 3 × `0x0000` on connect |
| `0xdf50` | 128 words; starts with the unit's serial/device number |
| `0xdfde` | SP LINK writes `0x0000` after connect |
| `0xa251` | download mode, 1 while a log/config download runs |
| `0xca14` | `0xffff` normally, `0x0000` while configuration is written |
| `0x1d0000` | real-time clock (8 words, BCD); polled ~1/s by SP LINK |
| `0xa000` low byte | comms port this link is on (1 = DB9 / Select.Live, 2 = the other port); SP LINK reads it at connect to pick the button registers |

## Front panel buttons (SP LINK Quick View)

SP LINK's Quick View front panel presses the SP PRO's buttons over the link (SP LINK 16.11,
`fclsMain::CommunicateButtonPress`). Each comms port has its own registers; use the set for the port in
`0xa000` (low byte):

| Button | Port 1 | Port 2 | Presses (SP PRO manual) |
|---|---|---|---|
| Generator | `0xa232` | `0xa235` | short: start/stop the auto start generator (a stop skips the cool down); two long (>2 s): request an equalise charge after the next full charge |
| ON ("Output Mode" in SP LINK) | `0xa233` | `0xa236` | long: ON <-> IDLE (IDLE = no AC output) |
| Silence alarm | `0xa234` | `0xa237` | short: silence the alarm for this alert |

Write 1 for a short press or 2 for a long press, then read the register back: it returns to 0 once the
unit has taken the press; 3 means the button is already being pressed (not accepted). The unit logs each
press as an event, e.g. "Generator Button - Port 1 - Short Press" (seen 18 Nov 2026 via Select.Live).

Which presses the unit accepts is in its front panel block (`0xa0be` x95, SP LINK's LED status request):
`0xa11a` generator, `0xa11b` ON, `0xa11c` silence; bit 0 = short accepted, bit 1 = long accepted. Seen on an
SPMC482 (firmware 15.47): generator 3, ON 2, silence 3. The manual (front panel) gives the Generator long
press one use: two long presses request an equalise charge after the next full charge (SP LINK's event
texts include "Charger - Equalise Requested from front panel"). A long silence press is not documented.
Tested 18 Nov 2026 on grid (no alarm sounding, periodic equalise off): one long press of each is accepted and
logged ("... Button - Port 1 - Long Press") and nothing else changed (charger stage, generator status/reasons,
AC source, accepted-press words). Two long Generator presses not tried yet.
`selpi button` and the HA app's `/api/v1/button` implement this (`sppro/buttons.py`).

### State-aware controls

The Generator and ON buttons toggle, so `sppro/controls.py` reads the unit's state first and presses only
when that changes something (`selpi control`, the HA app's `/api/v1/control`, the ESPHome component's
`generator:` / `output:` switches and `equalise:` button):

| Control | State word | On | Off | Press | Refused when |
|---|---|---|---|---|---|
| generator | Generator Status `0xa096` | 1 Running, 6 Starting | 0 Not Running, 8 Stopping | Generator short | 2 Low Fuel, 3 No Fuel, 4 Fault, 5 Not Available, 7 Retry Pause, 9 Disabled, 10 AC Source Present; start while 8 Stopping |
| output | Output Mode `0xa07d` | 1 Econo, 2 On, 3 Sync | 0 Idle | ON long | any other code |
| equalise | (Days to Equalise `0xa048`) | | | Generator long, twice (the second once the register reads 0 again) | |

## Managed battery (CAN) frames

Seen between a BMS and the SP PRO (18 Nov 2026): BMS → SP PRO `0x351` (charge voltage / current limits),
`0x355` (SoC, SoH), `0x356` (voltage, current, temperature), `0x359` (protection / alarms); SP PRO → BMS
`0x305`. A Pylontech-style `0x35C` "force charge" request (byte 0 bit 5) is ignored by the SP PRO. The SP PRO's
charging follows the SoC in `0x355` against the active Solar Hybrid priority's start / stop charging SoC.


# Cross-reference: Selectronic Modbus RTU map

The SP PRO also offers a Modbus RTU map — **holding registers 8000–8106, 107 contiguous** (nothing below 8000
or above 8106; no input-register space). Values are pre-scaled by the firmware. `ModbusRtuPort` `0xc0f5`,
`ModbusRtuAddress` `0xc0f6` (`ModbusRtuPort` is the line format: 11 = 115200 8N1). It shares the firmware's
enums with the logs. Multi-phase / multi-unit systems are a **multidrop RS485 bus with one Modbus slave address
per SP PRO unit** (the official list is headed *"applicable to the accessed SP PRO and phase only"*; our Elfin
gateway reads **slave 1** = this unit) — so other phases/units are read at **other slave addresses**, not other
registers. The always-zero unlisted registers below are therefore *this* unit's reserved / unfitted / inactive
slots, **not** phase mirrors.

Rows from Selectronic's **official** Modbus parameter list (SP PRO fw V14.47 / ACC V4.31+) are authoritative; that
list is **partial** (8000–8028 and 8084–8099). The unlisted ranges (8029–8083, 8100–8106) are **reverse-engineered**
by correlating each register against selpi's Select.Live decode + the event log across the 3 Dec 2026 grid outage
and generator runs, and are flagged "RE". Scale is `raw × scale → unit`. Confidence: **✓** confirmed · **~** provisional · **?** suspected.

Note: there is **no separate generator measurement set** — the AC-source registers (power 8008, voltage 8009,
current 8010, frequency 8011, reactive 8012, energy 8013/8014) are **one channel** (the SP PRO has a single AC-source
input; the changeover connects grid *or* generator). "Generator" vs "grid" power / voltage / current / frequency /
energy is *derived* by splitting that set on the 8060 generator/source status — none have dedicated registers.

| Reg | Meaning | raw × scale | Conf |
|---|---|---|---|
| 8000 | Battery voltage | ×0.1 V | ✓ |
| 8001 | Battery SoC | ×0.1 % | ✓ |
| 8002 | Battery power (signed, + = charge) | ×10 W | ✓ |
| 8003 | Battery current | ×0.1 A | ✓ |
| 8004 | AC Load power | ×10 W | ✓ |
| 8005 | AC Load voltage | ×0.1 V | ✓ |
| 8006 | AC Load frequency | ×0.1 Hz | ✓ |
| 8007 | AC Load energy | ×0.1 kWh | ✓ |
| 8008 | AC Source power (signed; = generator when 8060 = gen running, else grid) | ×10 W | ✓ |
| 8009 | AC Source voltage | ×0.1 V | ✓ |
| 8010 | AC Source current | ×0.1 A | ✓ |
| 8011 | AC Source frequency | ×0.1 Hz | ✓ |
| 8012 | AC Source reactive | ×10 var | ✓ |
| 8013 | AC Source input energy | ×0.1 kWh | ✓ |
| 8014 | AC Source export energy | ×0.1 kWh | ✓ |
| 8015 | AC Inverter power | ×10 W | ✓ |
| 8016 | AC Inverter current | ×0.1 A | ✓ |
| 8017 | Inverter reactive | ×10 var | ✓ |
| 8018 | Output Status (0 Off, 1 Econo, 2 On, 3 Sync) | enum | ✓ |
| 8019 | Battery temperature | ×0.1 °C | ✓ |
| 8020 | Transformer temperature | ×0.1 °C | ✓ |
| 8021 | Heatsink temperature | ×0.1 °C | ✓ |
| 8022 | Solar Hybrid Priority Active (0 = none, other = priority N) | — | ✓ |
| 8023 | AC Source Input Limit | ×10 W | ✓ |
| 8024 | Grid Export Limit | ×10 W | ✓ |
| 8025 | Charge Limit | ×10 W | ✓ |
| 8026 | AC Load Support Limit | ×10 W | ✓ |
| 8027 | Battery Charging Status (0 Normal, 1 Override, 2 Charger Off, 3 Renewable, 4 Restricted) | enum | ✓ |
| 8028 | Inverter Shutdown Status (0 Not Active, 1 Active) | 0/1 | ✓ |
| 8029–8058 | *RE / unlisted:* status / limit / charger block continuing 8023–8028 — incl. flags 8043/8048/8050 (remote-run / source-present / start-path, 0/1) and 8046/8054–8058 (feature-enabled, =1) | — | ~ |
| 8059 | *RE:* **AC Source status** enum (0 Not Present, 1 E-N Link Not Detected, 2 Source Lockout, 3 Inverter Lockout, 4 Capacity Limit, 5 Charger Lockout, 6 Outside operating range, 7 In Tolerance, 8 Volts too high for freq) | enum | ✓ |
| 8060 | *RE:* **Generator / source status** enum (0 Not Running, 1 Running, 2 Low Fuel, 3 No Fuel, 4 Fault, 5 Not Available, 6 Starting, 7 Retry Pause, 8 Stopping, 9 Disabled, 10 AC Source Present) — = event record word 25 | enum | ✓ |
| 8061 | *RE:* **Generator START reason** (`generator_reason` enum: 1 Front Panel, 2 Remote Run Request, 3 Run Schedule, 7 State of Charge, 20 Manual, …) | enum | ✓ |
| 8062 | *RE:* **Generator RUNNING reason** (same `generator_reason` enum: 14 Gen Fault, 15 Minimum Runtime, 16 Lock Out, 17 Battery Float, 18 Cooling Down, 29 Warming Up, …) | enum | ✓ |
| 8063–8083 | *RE / unlisted:* read 0 here — this unit's reserved / inactive status-alarm / unfitted-channel slots. **Not** other phases: a multi-phase Powerchain is a multidrop RS485 bus, so other units are separate Modbus slave addresses (see intro). | — | ? |
| 8084 | Shunt 1 power | ×10 W | ✓ |
| 8085 | Shunt 2 power (0 — no 2nd shunt fitted) | ×10 W | ✓ |
| 8086 | 5-minute Battery Load (power) | ×10 W | ✓ |
| 8087 | 15-minute Battery Load (power) | ×10 W | ✓ |
| 8088 | AC Coupled Solar Target | ×0.1 % | ✓ |
| 8089 | AC Coupled Solar #1 power | ×10 W | ✓ |
| 8090–8093 | AC Coupled Solar #2–#5 power (0 — only #1 fitted) | ×10 W | ✓ |
| 8094 | Target Charge Current | ×0.1 A | ✓ |
| 8095 | Target Charge Voltage | ×0.1 V | ✓ |
| 8096 | Fan Speed | ×0.1 % | ✓ |
| 8097 | Battery Input Energy | ×0.1 kWh | ✓ |
| 8098 | Battery Output Energy | ×0.1 kWh | ✓ |
| 8099 | AC Coupled Input Energy | ×0.1 kWh | ✓ |
| 8100 | *RE:* daily energy accumulator (DC-solar / load; scale TBD) | ~×0.1 kWh | ~ |
| 8101 | *RE:* Runtime | ×1 h | ✓ |
| 8102 | *RE:* identity block (= 10102) | — | ~ |
| 8103 | *RE:* identity / config (= 6) | — | ~ |
| 8104 | *RE:* firmware version | ×0.01 | ✓ |
| 8105 | *RE:* comms-card software (= 511) | ×1 | ✓ |
| 8106 | *RE:* suspected limit (= 1500) | — | ? |

The full enum tables for every enum register (8018, 8059, 8060, 8061/8062, …) are in `sppro/splink_tables.json`.

### Version block and compatibility (0xa007 x25)
SP LINK reads this on connect (request type 17) and branches all display/config code on it.
Words: [0] config settings version, [1] service settings version, [2] memory map version,
[3] event / [4] detailed / [5] daily-summary log formats, [14] string-inverter support,
[15] comms card attached, [18] comms card revision, [20] comms card software.
SP LINK 16.11's "latest" values are 48 / 14 / 31 / 3 / 3 / 5 (`ResetAllVersionToLatest`). It handles
any older value; if any is newer it says "This version of SP LINK is older than the firmware inside
the SP PRO" and disconnects. Its "firmware too old" path is never set in 16.11. The SP PRO firmware
number itself (15.47 here, `version_number`) is display-only; nothing is gated on it. Comms card
software (511 here) gates some comms features (e.g. multiphase scan below 302).
This unit (17 Nov 2026): 48 / 14 / 31 / 3 / 3 / 5, comms card rev 10, software 511.
selpi: `sppro.live.versions()` / `version_problems()`; `selpi live` warns and `tools/write_test.py`
refuses to write when the unit differs from these verified values.
