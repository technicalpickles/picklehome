from climate.ecobee.status import (
    decode_temp,
    get_equipment_description,
    get_active_hold,
    extract_thermostat_status,
    format_status,
    hvac_mode_warning,
    temp_correction_warning,
)


def test_decode_temp_converts_tenths():
    assert decode_temp(704) == 70.4
    assert decode_temp(679) == 67.9


def test_decode_temp_returns_none_for_sentinel():
    assert decode_temp(-5002) is None
    assert decode_temp(0) is None  # rawTemperature=0 means not available


def test_get_equipment_description_idle():
    assert get_equipment_description("") == "idle"


def test_get_equipment_description_running():
    assert get_equipment_description("heatPump") == "heatPump"
    assert get_equipment_description("compCool1,fan") == "compCool1,fan"


def test_get_active_hold_returns_none_when_no_events():
    assert get_active_hold([]) is None


def test_get_active_hold_returns_none_when_no_running_hold():
    events = [{"type": "hold", "running": False, "name": "hold"}]
    assert get_active_hold(events) is None


def test_get_active_hold_returns_running_hold():
    events = [
        {
            "type": "hold",
            "running": True,
            "name": "auto",
            "endDate": "2026-03-17",
            "endTime": "10:00:00",
            "isIndefinite": False,
            "coolHoldTemp": 740,
            "heatHoldTemp": 690,
        }
    ]
    hold = get_active_hold(events)
    assert hold is not None
    assert hold["end"] == "2026-03-17 10:00:00"
    assert hold["cool_temp"] == 74.0
    assert hold["heat_temp"] == 69.0


def test_get_active_hold_indefinite():
    events = [
        {
            "type": "hold",
            "running": True,
            "name": "hold",
            "endDate": "2028-12-29",
            "endTime": "08:51:45",
            "isIndefinite": True,
            "coolHoldTemp": 600,
            "heatHoldTemp": 550,
        }
    ]
    hold = get_active_hold(events)
    assert hold["end"] == "indefinite"


def test_running_vacation_overrides_schedule_in_status():
    # Showing the scheduled 72/77 while a vacation holds 60 reads as a dead furnace.
    status = extract_thermostat_status(
        {
            "name": "Downstairs",
            "runtime": {"actualTemperature": 600, "actualHumidity": 40},
            "settings": {"hvacMode": "auto"},
            "program": {
                "currentClimateRef": "smart2",
                "climates": [{"climateRef": "smart2", "coolTemp": 770, "heatTemp": 720}],
            },
            "events": [
                {
                    "type": "vacation",
                    "running": True,
                    "endDate": "2020-02-02",
                    "endTime": "12:00:00",
                    "coolHoldTemp": 860,
                    "heatHoldTemp": 600,
                },
                {"type": "template", "running": False},
            ],
        }
    )
    line = format_status([status])
    assert "vacation 60/86°F" in line
    assert "vacation until 2020-02-02 12:00:00" in line
    assert "72/77" not in line


def test_scheduled_vacation_not_yet_running_is_ignored():
    assert get_active_hold([{"type": "vacation", "running": False}]) is None


def test_extract_thermostat_status():
    thermostat = {
        "name": "Downstairs",
        "runtime": {
            "actualTemperature": 704,
            "actualHumidity": 58,
            "actualAQScore": 51,
            "actualVOC": 520,
            "actualCO2": 508,
        },
        "equipmentStatus": "",
        "settings": {"hvacMode": "heat"},
        "events": [],
        "program": {"currentClimateRef": "smart1"},
        "weather": {
            "forecasts": [
                {
                    "temperature": 614,
                    "condition": "Rain",
                    "relativeHumidity": 89,
                    "windSpeed": 13,
                    "windDirection": "SW",
                }
            ]
        },
    }
    status = extract_thermostat_status(thermostat)
    assert status["temp"] == 70.4
    assert status["humidity"] == 58
    assert status["equipment"] == "idle"
    assert status["hvac_mode"] == "heat"
    assert status["climate_ref"] == "smart1"
    assert status["hold"] is None
    assert status["aq_score"] == 51
    assert status["voc"] == 520
    assert status["co2"] == 508


def test_format_status_shows_climate_setpoints_when_no_hold():
    statuses = [
        {
            "name": "Downstairs",
            "temp": 71.8,
            "humidity": 68,
            "equipment": "idle",
            "hvac_mode": "auto",
            "climate_ref": "smart1",
            "cool_setpoint": 72.0,
            "heat_setpoint": 65.0,
            "hold": None,
            "aq_score": None,
            "voc": None,
            "co2": None,
            "weather": None,
        }
    ]
    line = format_status(statuses)
    assert "65/72°F" in line


def test_format_status_shows_hold_setpoints_not_climate_setpoints():
    statuses = [
        {
            "name": "Downstairs",
            "temp": 71.8,
            "humidity": 68,
            "equipment": "compCool1,fan",
            "hvac_mode": "auto",
            "climate_ref": "smart1",
            "cool_setpoint": 72.0,
            "heat_setpoint": 65.0,
            "hold": {
                "end": "2026-07-27 00:00:00",
                "cool_temp": 70.0,
                "heat_temp": 64.0,
            },
            "aq_score": None,
            "voc": None,
            "co2": None,
            "weather": None,
        }
    ]
    line = format_status(statuses)
    assert "64/70°F" in line
    assert "65/72°F" not in line
    assert "hold until 2026-07-27 00:00:00" in line


def test_warns_when_heat_only_during_comfort_cool():
    w = hvac_mode_warning({"hvac_mode": "heat", "climate_ref": "smart1"})
    assert w is not None and "cannot cool" in w


def test_warns_when_aux_heat_only_during_comfort_cool():
    # auxHeatOnly is argparse-accepted by 'climate-hvac-mode' alongside heat,
    # and is just as unable to cool as plain heat-only.
    w = hvac_mode_warning({"hvac_mode": "auxHeatOnly", "climate_ref": "smart1"})
    assert w is not None and "cannot cool" in w


def test_warns_when_cool_only_during_comfort_heat():
    w = hvac_mode_warning({"hvac_mode": "cool", "climate_ref": "smart2"})
    assert w is not None and "cannot heat" in w


def test_warns_when_off():
    assert hvac_mode_warning({"hvac_mode": "off", "climate_ref": "smart1"}) is not None


def test_no_warning_on_auto():
    assert hvac_mode_warning({"hvac_mode": "auto", "climate_ref": "smart1"}) is None


def test_no_warning_when_mode_matches_season():
    assert hvac_mode_warning({"hvac_mode": "cool", "climate_ref": "smart1"}) is None


def test_format_status_includes_hvac_mode_warning_when_mismatched():
    """Warning should appear in format_status output when HVAC mode cannot deliver comfort mode."""
    statuses = [
        {
            "name": "Downstairs",
            "temp": 71.8,
            "humidity": 68,
            "equipment": "idle",
            "hvac_mode": "heat",
            "climate_ref": "smart1",  # Comfort Cool, but heat-only mode
            "cool_setpoint": 72.0,
            "heat_setpoint": 65.0,
            "hold": None,
            "aq_score": None,
            "voc": None,
            "co2": None,
            "weather": None,
        }
    ]
    output = format_status(statuses)
    assert "WARNING:" in output
    assert "cannot cool" in output


def test_format_status_no_warning_when_mode_matches():
    """No warning should appear when HVAC mode can deliver comfort mode."""
    statuses = [
        {
            "name": "Downstairs",
            "temp": 71.8,
            "humidity": 68,
            "equipment": "idle",
            "hvac_mode": "cool",
            "climate_ref": "smart1",  # Comfort Cool, cool-only mode matches
            "cool_setpoint": 72.0,
            "heat_setpoint": 65.0,
            "hold": None,
            "aq_score": None,
            "voc": None,
            "co2": None,
            "weather": None,
        }
    ]
    output = format_status(statuses)
    assert "WARNING:" not in output


_BASE_STATUS = {
    "name": "Downstairs",
    "temp": 71.8,
    "humidity": 68,
    "equipment": "idle",
    "hvac_mode": "auto",
    "climate_ref": "smart1",
    "cool_setpoint": 76.0,
    "heat_setpoint": 71.0,
    "hold": None,
    "aq_score": None,
    "voc": None,
    "co2": None,
    "weather": None,
}


def test_temp_correction_decoded_from_tenths():
    status = extract_thermostat_status({"settings": {"tempCorrection": 95}})
    assert status["temp_correction"] == 9.5


def test_temp_correction_warning_on_drift():
    s = {"temp_correction": 0.0, "expected_temp_correction": 9.5}
    assert "expects +9.5°F" in temp_correction_warning(s)
    assert "WARNING: tempCorrection is +0.0°F" in format_status([{**_BASE_STATUS, **s}])


def test_temp_correction_no_warning_when_matching_or_unrecorded():
    assert temp_correction_warning({"temp_correction": 5.5, "expected_temp_correction": 5.5}) is None
    assert temp_correction_warning({"temp_correction": 5.5}) is None
