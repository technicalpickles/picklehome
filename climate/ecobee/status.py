ECOBEE_SENTINEL = -5002


def decode_temp(raw: int) -> float | None:
    """Convert Ecobee's tenths-of-degree int to float °F. Returns None for sentinel/zero."""
    if raw == ECOBEE_SENTINEL or raw == 0:
        return None
    return raw / 10


def get_equipment_description(equipment_status: str) -> str:
    """Return human description of equipment status. Empty string means idle."""
    return equipment_status if equipment_status else "idle"


def get_active_hold(events: list) -> dict | None:
    """Return the first running hold or vacation event as a simplified dict, or None.

    A vacation overrides the schedule just like a hold does. Callers rely on
    None meaning "the schedule is in charge": comfort-switch resumes the
    program on None, which must not happen under a vacation.
    """
    for event in events:
        if event.get("type") in ("hold", "vacation") and event.get("running"):
            end = (
                "indefinite"
                if event.get("isIndefinite")
                else f"{event['endDate']} {event['endTime']}"
            )
            return {
                "type": event["type"],
                "end": end,
                "cool_temp": decode_temp(event["coolHoldTemp"]),
                "heat_temp": decode_temp(event["heatHoldTemp"]),
            }
    return None


def get_climate_setpoints(climates: list, climate_ref: str) -> tuple[float | None, float | None]:
    """Return (cool_setpoint, heat_setpoint) for the named climate ref, or (None, None)."""
    for c in climates:
        if c.get("climateRef") == climate_ref:
            return decode_temp(c.get("coolTemp", 0)), decode_temp(c.get("heatTemp", 0))
    return None, None


def extract_thermostat_status(thermostat: dict) -> dict:
    """Extract a flat status dict from a raw thermostat API response."""
    runtime = thermostat.get("runtime", {})
    forecasts = thermostat.get("weather", {}).get("forecasts", [])
    current_weather = forecasts[0] if forecasts else {}

    aq_score = runtime.get("actualAQScore", ECOBEE_SENTINEL)
    voc = runtime.get("actualVOC", ECOBEE_SENTINEL)
    co2 = runtime.get("actualCO2", ECOBEE_SENTINEL)

    program = thermostat.get("program", {})
    climate_ref = program.get("currentClimateRef")
    cool_setpoint, heat_setpoint = get_climate_setpoints(program.get("climates", []), climate_ref)

    raw_correction = thermostat.get("settings", {}).get("tempCorrection")

    return {
        "name": thermostat.get("name"),
        "temp_correction": None if raw_correction is None else raw_correction / 10,
        "temp": decode_temp(runtime.get("actualTemperature", 0)),
        "humidity": runtime.get("actualHumidity"),
        "equipment": get_equipment_description(thermostat.get("equipmentStatus", "")),
        "hvac_mode": thermostat.get("settings", {}).get("hvacMode"),
        "climate_ref": climate_ref,
        "cool_setpoint": cool_setpoint,
        "heat_setpoint": heat_setpoint,
        "hold": get_active_hold(thermostat.get("events", [])),
        "aq_score": None if aq_score == ECOBEE_SENTINEL else aq_score,
        "voc": None if voc == ECOBEE_SENTINEL else voc,
        "co2": None if co2 == ECOBEE_SENTINEL else co2,
        "weather": {
            "temp": decode_temp(current_weather.get("temperature", 0)),
            "condition": current_weather.get("condition"),
            "humidity": current_weather.get("relativeHumidity"),
            "wind_speed": current_weather.get("windSpeed"),
            "wind_direction": current_weather.get("windDirection"),
        } if current_weather else None,
    }


def hvac_mode_warning(status: dict) -> str | None:
    """Warn when the HVAC mode cannot deliver the active comfort mode.

    Surfaced, never corrected: a person choosing Off or heat-only outranks the
    automation (see climate/spec/hvac-spec.md, "HVAC mode"). The cost of that
    choice is that this mismatch is possible, so it is said out loud.
    """
    mode = status.get("hvac_mode")
    ref = status.get("climate_ref")
    if mode == "off":
        return "HVAC mode is off; neither heating nor cooling will run. Use 'just climate-hvac-mode auto' to restore."
    # auxHeatOnly (argparse-accepted alongside heat/cool/off/auto for
    # 'climate-hvac-mode') is just as heat-only as `heat` -- it likewise
    # cannot deliver Comfort Cool.
    if mode in ("heat", "auxHeatOnly") and ref == "smart1":
        return f"HVAC mode is {mode} (heat-only) but Comfort Cool is scheduled; it cannot cool. Use 'just climate-hvac-mode auto' to restore."
    if mode == "cool" and ref == "smart2":
        return "HVAC mode is cool-only but Comfort Heat is scheduled; it cannot heat. Use 'just climate-hvac-mode auto' to restore."
    return None


def temp_correction_warning(status: dict) -> str | None:
    """Warn when the live tempCorrection differs from thermostats.yaml.

    The correction exists only on the device, and the comfort setpoints are
    tuned against the corrected reading. A reset (or a stray tweak in the
    installer menu) makes every setpoint wrong without any error, so drift is
    surfaced here. Needs 'expected_temp_correction' to be attached by the
    caller; thermostats with no recorded expectation are not checked.
    """
    expected = status.get("expected_temp_correction")
    actual = status.get("temp_correction")
    if expected is None or actual is None or actual == expected:
        return None
    return (
        f"tempCorrection is {actual:+.1f}°F but thermostats.yaml expects {expected:+.1f}°F; "
        "readings and comfort setpoints are off by the difference. Fix it in the thermostat's "
        "installer menu (or update thermostats.yaml if the change was intended)."
    )


def format_status(statuses: list[dict]) -> str:
    """Format a list of thermostat status dicts as a human-readable string."""
    lines = []

    for s in statuses:
        temp = f"{s['temp']}°F" if s["temp"] is not None else "?°F"
        humidity = f"{s['humidity']}%" if s["humidity"] is not None else "?"
        equipment = s["equipment"]
        hvac = s["hvac_mode"] or "?"

        hold_str = ""
        if s["hold"]:
            end = s["hold"]["end"]
            hold_str = f"  {s['hold'].get('type', 'hold')} until {end}"

        climate = s["climate_ref"] or ""
        if s["hold"]:
            if s["hold"].get("type") == "vacation":
                climate = "vacation"
            cool_sp = s["hold"]["cool_temp"]
            heat_sp = s["hold"]["heat_temp"]
        else:
            cool_sp = s.get("cool_setpoint")
            heat_sp = s.get("heat_setpoint")
        if cool_sp is not None and heat_sp is not None:
            climate = f"{climate} {heat_sp:.0f}/{cool_sp:.0f}°F"
        line = f"{s['name']:<14} {temp:<8} {humidity:<5} {equipment:<10} {climate:<20} {hvac}{hold_str}"
        lines.append(line.rstrip())

        # Append warning line if HVAC mode cannot deliver the active comfort mode
        for warning in (hvac_mode_warning(s), temp_correction_warning(s)):
            if warning:
                lines.append(f"  WARNING: {warning}")

    # Weather: use first thermostat's weather (they share the same feed by location)
    weather_added = False
    for s in statuses:
        w = s.get("weather")
        if w and w.get("temp") is not None and not weather_added:
            cond = w["condition"] or ""
            wind = f"{w['wind_speed']}mph {w['wind_direction']}" if w["wind_speed"] else ""
            lines.append(f"{'Outdoor':<14} {w['temp']}°F     {w['humidity']}%   {cond} {wind}".rstrip())
            weather_added = True
            break

    # Air quality section
    aq_lines = []
    for s in statuses:
        if s["aq_score"] is not None:
            parts = [f"AQ {s['aq_score']}"]
            if s["voc"] is not None:
                parts.append(f"VOC {s['voc']}ppm")
            if s["co2"] is not None:
                parts.append(f"CO2 {s['co2']}ppm")
            aq_lines.append(f"  {s['name']}: {'  '.join(parts)}")

    if aq_lines:
        lines.append("")
        lines.append("Air quality:")
        lines.extend(aq_lines)

    return "\n".join(lines)
