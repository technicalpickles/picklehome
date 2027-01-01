# Climate config

`climate/config/*.yaml` holds the thermostat schedule and comfort temperatures. [hvac-spec.md](../../../../climate/spec/hvac-spec.md) is the source of truth, so change the spec first.

## Sub-features

- `schedule`: every day expands to 48 half-hour slots for a known thermostat.
- `comforts`: each managed thermostat has the heat and cool temperatures you meant.

## How to get to it (user POV)

- Edit the YAML, then someone runs `just climate-sync` or `just climate-comforts-sync`. Both change the house, so neither is part of verifying.

## Driving it with Python

Preconditions: Launch and Doctor passed.

- **Load both files with the code that pushes them.** Run `uv run python .claude/skills/verify/scripts/show-climate-config.py`. It prints each day's changes of comfort mode and each mode's temperatures. Compare them with the spec. A bad time, day or thermostat name exits 1 with the reason.
- **Tests.** `uv run pytest tests/climate tests/test_comfort_switch.py`.

## Gotchas

- A thermostat name in `comforts.yaml` that is misspelled or not managed is skipped without an error, here and in the real push. Check that both thermostats appear in the output.
- This cannot tell you whether a comfort mode exists on the thermostat, or how the file differs from the live schedule. `just climate-sync-dry` can, but it needs the real login. Report that as not verified.
