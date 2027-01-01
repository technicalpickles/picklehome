# Climate: HVAC & Air Quality Automation

Manages home climate systems: Ecobee thermostats, Ambient Weather outdoor sensors, BlueAir air purifiers, and outdoor air quality (Google Air Quality + Pollen).

## Setup

> New to this? [`docs/climate-setup.md`](../docs/climate-setup.md) is a step-by-step first-time
> walkthrough (developer app registration, PIN auth, editing the schedule, troubleshooting).

### Ecobee thermostats

1. Get an API key from the [Ecobee Developer Portal](https://www.ecobee.com/developers/)
2. Store it in 1Password: `op item edit Ecobee --vault=picklehome api_key=<your-key>`
3. Run `just dotenv` to inject it into `.env`
4. Authorize: `just climate-auth` (follows the Ecobee PIN flow, saves tokens to `~/.local/state/picklehome/ecobee-tokens.json`)
5. Thermostats are registered in `config/thermostats.yaml`

### Room sensors (SmartSensor)

Ecobee SmartSensors (the wireless room pucks) only pair through the **mobile app**, not the thermostat screen. The on-device Settings → Sensors menu has no "add" option, so don't waste time looking for one there. In the app, open the thermostat, go to Sensors, and scan the QR code printed under the sensor's battery cover.

If nothing gets detected, force the sensor into pairing mode: pull the battery, wait two full minutes, then reinsert it right next to the thermostat. If that still does nothing, seat the battery upside down (positive side down) for 30 seconds, then flip it back the right way, which forces it to re-advertise. A months-old coin cell is the usual culprit, so try a fresh CR-2032 before assuming the sensor is dead.

Pairing alone doesn't change any temperatures. See the Ecobee API notes below for how sensor participation actually drives behavior.

#### Placement log

Sensor names are static labels, not physical locations. The API has no sensor rename (app-only), so a sensor that moves keeps its name and its history keeps landing under the old one. When reading `climate-history`, check this table first. Add a row whenever a sensor moves.

| Sensor | Where | From | Notes |
|--------|-------|------|-------|
| Tracy Office | Tracy's office, on her desk | 2026-06-11 (first reading) | Desk, in front of the low floor register but not in its stream. East sun shows as daily peaks of 80-82°F until 2026-09-10. |
| Tracy Office | Living room, on the mantle | 2026-09-10 evening | Diagnostics: fireplace wall shared with the kitchen. Peaks vanish from the data. |
| Tracy Office | Media room | 2026-09-11 evening | Diagnostics: same wall and height as the thermostat, on the other side of the TV. The 2026-10-03 notes call this the TV room (wood shelf), probably the same room. |
| Tracy Office | Tracy's office, on her desk | 2026-10-03 afternoon | Back in the office by about 5:30pm EDT. Confirmed again 2026-10-16. |

So the `Tracy Office` series is the office for 2026-06-11 to 2026-09-10 and from 2026-10-03 on, and other rooms in between. Josh Office has its first reading on 2026-10-04.

Sources for the dates: sessions `cd836def` and `73c04558` (2026-09-10 and 09-11), taskwarrior `d58603c0` (2026-10-03 TV room), session `a4514908` (2026-10-03 back in the office), taskwarrior `8364d4dc` (2026-10-16 confirmation).

### Ambient Weather

Station MACs are sensitive (geolocatable), stored in 1Password, injected via `.env`. See `.env.template` for the `AMBIENT_STATION_MACS` variable.

### Locations (multi-address)

Weather and air-quality commands are scoped by location (Atlanta main house, MA beachhouse, ...) and cover **all** configured locations by default, grouped in the output. Pass `--location <slug>` to limit to one.

Each location is a 1Password item tagged `picklehome-location` with fields: `slug`, `label`, `latitude`, `longitude`, `station_macs` (comma-separated), optional `comfort_mode` (`true` for a location whose thermostat this tooling manages), and optional `yale_houses` (comma-separated Yale house names, consumed by [locks](../locks/README.md) to group locks by location). `just dotenv` discovers every tagged item and snapshots them into the `PICKLEHOME_LOCATIONS` JSON var in `.env` (via `scripts/locations-filter.jq`); the shared `picklehome/locations.py` registry parses it at runtime (climate and locks both consume it). Add or edit an address in 1Password, then re-run `just dotenv` to pick it up.

Only `comfort_mode` locations get the Ecobee comfort-mode recommendation in `just climate-weather` (the main house); weather-only locations like the beachhouse show outdoor temp alone. Comfort switching itself (`just climate-comfort-switch`) remains main-house-only.

Coords and MACs are geolocatable, so they live only in the generated `.env`, never a checked-in file. When no tagged items exist, the commands fall back to the legacy single-home `HOME_LAT` / `HOME_LON` / `AMBIENT_STATION_MACS` vars. Run `just climate-locations` to see what's configured.

### BlueAir purifiers

See [blueair/README.md](blueair/README.md).

### Hisense ductless HVAC (beach house)

See [hisense/README.md](hisense/README.md). Four ConnectLife mini-split heads at
the beach house; credentials in the `ConnectLife` 1Password item, injected via
`just dotenv`. Read live, no device registry.

### Outdoor air quality

Uses the Google Air Quality and Pollen APIs.

1. Enable the Air Quality API and Pollen API in the [Google Cloud console](https://console.cloud.google.com)
2. Store the key in 1Password (`Google Air Quality API` item, `api_key` field) and run `just dotenv`; it lands in `.env` as `GOOGLE_POLLEN_API_KEY` (one key covers both APIs)
3. The lookup runs per location (see [Locations](#locations-multi-address)); with no tagged locations it falls back to `HOME_LAT` / `HOME_LON`

## Commands

### Ecobee

```
just climate-auth                        # PIN auth flow + thermostat discovery
just climate-list                        # list thermostats and climate refs
just climate-status [--json]             # live thermostat state
just climate-sync [--dry-run]            # push schedule.yaml to Ecobee
just climate-validate                    # confirm remote matches local
just climate-comforts-capture            # snapshot current setpoints → comforts.yaml
just climate-comforts-sync [--dry-run]   # push comforts.yaml to Ecobee
just climate-create-climate THERMOSTAT --name N --heat F --cool F [--dry-run]  # one-time: create a custom climate (Ecobee assigns the ref), then run comforts-capture
just climate-comfort-switch heat|cool|auto [--dry-run] [--clear-holds]  # seasonal mode switch
just climate-hvac-mode MODE [--thermostat NAME] [--dry-run]  # set hvacMode (auto|heat|cool|off|auxHeatOnly); only manual writer, never the timer
just climate-settings-sync [--thermostat NAME] [--dry-run]  # push per-thermostat settings (hold_action, follow_me_comfort) from thermostats.yaml
just climate-sensors-sync [--thermostat NAME] [--dry-run]  # enroll thermostats.yaml `settings.sensors` in every climate (replaces the built-in sensor); manual only, never the timer
just climate-replay-band [--band LO/HI ...] [--window HOURS ...] [--start YYYY-MM-DD]  # read-only: replay the weather.yaml band (plus any --band) against runtime history, scored against the heating/cooling the equipment actually did
```

### Weather

```
just climate-locations                          # list configured locations (main house, beachhouse, ...)
just climate-weather [--location SLUG]           # outdoor temp + comfort mode recommendation
just climate-weather-discover [--location SLUG]  # find nearby Ambient Weather stations
```

### Air quality

```
just climate-air-quality [--location SLUG]       # current AQI, dominant pollutant, health rec + pollen forecast
```

### BlueAir

```
just blueair status [--json]             # purifier sensor data + state
just blueair set <property> <value>      # control all managed purifiers
just blueair-set "Name" <prop> <val>     # control one purifier
just blueair discover                    # find devices, create purifiers.yaml
just blueair auth                        # credential setup guidance
```

### Hisense (beach house ductless)

```
just hisense status [name] [--json]      # all heads (optional name/room filter)
just hisense set <name> [--power on/off] [--mode M] [--temp F] [--fan S]  # control head(s)
```

## Configuration files

All in `config/`:

| File | Purpose |
|------|---------|
| `thermostats.yaml` | Ecobee thermostat registry (name → ID, managed flag, per-thermostat `settings` like `hold_action`; `temp_correction_f` records the device's calibration, and `climate-status` warns on drift) |
| `schedule.yaml` | Weekly schedule (time slots → climate refs). Occupied slots use the virtual `comfort` ref, not a real climateRef — see Architecture below |
| `comforts.yaml` | Temperature setpoints per comfort mode per thermostat |
| `weather.yaml` | Outdoor temp thresholds for seasonal comfort switching |
| `purifiers.yaml` | BlueAir device registry (name → UUID, managed flag) |

## Architecture

### Ecobee API

- **Library:** `python-ecobee-api` (PyPI: `python-ecobee-api`)
- **Auth:** OAuth PIN flow → access + refresh tokens, stored in `~/.local/state/picklehome/ecobee-tokens.json`. API key from `ECOBEE_API_KEY` env var (1Password via `.env`)
- **Token refresh:** The `FileTokenEcobee` subclass overrides `_write_config()` to persist refreshed tokens back to the JSON file automatically
- **Schedule model:** Ecobee thermostats store a weekly program with time slots referencing "climates" (named comfort modes). We define ours in YAML and push them via the API.
- **Comfort modes:** Each thermostat has named climates (Home, Away, Sleep, plus custom smart1/smart2 for Comfort Heat/Comfort Cool). The virtual `comfort` ref (and `night`, which resolves to `sleep` or the custom Sleep Cool `smart4` and is used only upstairs), their resolution to a real climateRef, and the diff-then-push logic all live in `climate.ecobee.comfort_mode` (`resolve_schedule_array`, `detect_live_mode`). See `spec/hvac-spec.md` ("Seasonal switching") for the behavior contract.
- **Room sensors:** A SmartSensor pairs to one thermostat and reports temperature and occupancy, but a paired sensor does nothing until it's enrolled in specific comfort settings. Enrollment is per-climate. The app's pairing wizard only offers Home/Away/Sleep, so it can't enroll custom climates like Comfort Cool (smart1) and Comfort Heat (smart2), which is what the schedule actually runs, leaving the sensor idle during those modes. But the wizard is not the only path: each climate in `thermostat.program.climates` carries a writable `sensors: [{id, name}]` array, so participation (including the custom climates) can be set through the API, not just the app (`just climate-sensors-sync`, driven by `settings.sensors` in `thermostats.yaml`). When a sensor participates, the thermostat targets the **average** of all participating sensors, so adding a sensor that reads warmer than the thermostat makes the system cool more (and heat more), not less. With Follow Me (`followMeComfort`) on, only sensors that have seen motion recently are averaged; both thermostats have it off (`settings.follow_me_comfort: false`), so every enrolled sensor always counts. Historical sensor data (temperature + occupancy, 5-minute intervals) is available via `just climate-history` (`--days N` or `--start`/`--end YYYY-MM-DD`, `--equipment`, `--raw`, `--json`), which reads the Ecobee `runtimeReport` endpoint. The API keeps data from when the thermostat first reported (2026-03-11 here), but limits each request to 33 days, so longer ranges are fetched in 31-day chunks. `--equipment` adds outdoor temperature and the share of each day/hour the cooling, heating, aux heat and fan ran. Timestamps are thermostat-local, but each request's day window is cut at UTC midnight, so the first day starts at 8pm local. `climate-status` still shows only the current snapshot.
- **runtimeReport sensor columns:** Sensor capability columns use ids like `rs2:100:1` (a remote sensor's temperature) and `rs2:100:2` (its occupancy). The id is `<code>:<instance>:<capabilityIndex>`; group by the prefix (everything before the last `:`) to join a physical sensor's temperature and occupancy, since the thermostat's built-in reports them under different names ("Thermostat Temperature" vs "Thermostat Motion").
- **runtimeReport temperatures are in display units:** A cell reads `75.6` and means 75.6°F, unlike `get_thermostats()` which returns tenths-of-a-degree ints. Do not apply `decode_temp` to runtimeReport values.

### Ambient Weather API

- **Library:** `aioambient` (async)
- **Data:** Outdoor temperature, humidity from personal weather stations
- **Used for:** Automated comfort mode switching based on outdoor temp thresholds

### BlueAir API

See [blueair/README.md](blueair/README.md) for full API details.

### Outdoor air quality (Google)

- **APIs:** Google Air Quality (`airquality.googleapis.com`) + Pollen (`pollen.googleapis.com`)
- **Auth:** single API key (`GOOGLE_POLLEN_API_KEY`); location from `HOME_LAT` / `HOME_LON`
- **Data:** current AQI, dominant pollutant + concentrations, general-population health recommendation, and pollen UPI (Universal Pollen Index) forecast by type
- **HTTP client:** `aiohttp` with `trust_env=True` so it respects the sandbox proxy (see root CLAUDE.md). Air quality and pollen are fetched concurrently; a missing or unset pollen key degrades gracefully (air quality still returns, pollen is skipped with a warning).

## Spec-first workflow

`spec/hvac-spec.md` is the source of truth for all thermostat behavior. The workflow:

1. Read the spec to understand intent
2. If desired behavior is changing, update the spec first
3. Derive YAML config changes from the spec
4. Validate with `just climate-validate`

Never change `schedule.yaml` or `comforts.yaml` without the spec as reference.

## Key design principle

The goal is a comfortable temperature in any actively occupied space, not a fixed number — the setpoints table in `spec/hvac-spec.md` is the source of truth for what that means per zone. Comfort Heat and Comfort Cool bracket occupied slots from opposite thermal directions; season determines which is active, via outdoor temperature thresholds.

## Module structure

```
climate/
  sync.py                  # Ecobee CLI (run as `python -m climate.sync`, argparse)
  blueair_cli.py           # BlueAir CLI entry point (argparse)
  hisense_cli.py           # Hisense ductless HVAC CLI entry point (argparse)
  runlog.py                # Append-only JSONL run logging (used by auto-switch)
  ecobee/
    auth.py                # File-based OAuth (PIN flow, token refresh)
    schedule.py            # Schedule YAML loading, validation, sync
    comforts.py            # Comfort mode setpoint management
    status.py              # Live thermostat status extraction + formatting
    sensors.py             # Per-climate sensor enrollment (climate-sensors-sync)
    history.py             # Room-sensor temp + occupancy history (climate-history)
    replay.py              # Replay the auto-switch band against history (climate-replay-band)
    thermostats.py         # Thermostat registry loader
  ambient/
    client.py              # Outdoor temp fetching via Ambient Weather API
  blueair/
    auth.py                # Env var credential loading (1Password via .env)
    client.py              # Async API wrapper, device control
    devices.py             # Purifier registry loader
    status.py              # Purifier status formatting
  hisense/
    auth.py                # Env var credentials + sandbox-safe ConnectLife client
    client.py              # Async ConnectLife wrapper, unit decode + control
    status.py              # Unit status formatting
  outdoor_air/
    client.py              # Google Air Quality API (AQI, pollutants, health rec)
    pollen.py              # Google Pollen API (UPI forecast by type)
  config/                  # YAML configuration (see table above)
  spec/
    hvac-spec.md           # Source of truth for thermostat behavior
    beachhouse.md          # How we want the beach house heated
```
