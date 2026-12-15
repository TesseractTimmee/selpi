# Developing

## Tests

```
$ pipenv run tests
```

(Or `.venv/bin/python -m unittest` against a local venv.) The suite covers the protocol/memory
decoders, the live-field catalog, config/service read-write encodings, and the web API.

Two tests guard the field catalog specifically — read them first if they fail:

- `tests/test_field_completeness.py` — every live-display field SP LINK shows (the manifest) is
  either in the catalog or on the exclude-list (`sppro/live_fields_exclude.json`) **with a
  reason**, and every settings slot in `sppro/layout.json` is mapped in `sppro/settings_meta.json`.
  Guards against a field silently going missing.
- `tests/test_esp_field_sync.py` — the ESPHome component ships **byte-identical** field tables to
  the app (they are copied, not re-derived).

## The field catalog

Everything selpi exposes comes from the catalog under `sppro/`, served at `/api/v1/fields` and
`/api/v1/info`:

| File | What it is |
|---|---|
| `live_fields.json`, `live_fields_manifest.json` | fields decoded from the memory map; the full manifest SP LINK shows |
| `live_fields_exclude.json` | manifest fields deliberately not surfaced, each with a reason |
| `default_fields.json` | which fields are enabled by default in Home Assistant |
| `layout.json`, `settings_layout.json`, `settings_meta.json`, `settings_rules.json` | the config/service settings map |
| `settings_help.json` | short help per settings group / service setting (own wording; page refs to the SP LINK manual), shown as ⓘ on the Configuration page |
| `splink_tables.json` | enum/lookup tables lifted from SP LINK |
| `field_meta.py` | the **single hand-maintained source** of presentation: per-field name, icon, unit, device/state class, HA category and default-enabled — and the button/control metadata (`BUTTON_META`, `CONTROL_META`, `IDENTIFY_META`) |

Set a field's or control's presentation **once** in `field_meta.py`: it flows to `/api/v1/fields`
and `/api/v1/info`, into the Home Assistant integration, and into the ESPHome firmware. Don't
hand-edit names, icons or classification in the integration or in device YAML.

Regenerate the human-readable field reference after catalog changes:

```
$ .venv/bin/python tools/gen_fields.py > ../selpi-homeassistant/selpi/FIELDS.md
```

## Dependency management

[Pipenv](https://github.com/pypa/pipenv) manages dependencies — see
[this Stack Overflow answer](https://stackoverflow.com/a/46020794/2066278).
