"""Print schedule.yaml and comforts.yaml as the push code reads them. No network, no login."""
import sys
from itertools import groupby
from pathlib import Path

from climate.ecobee import comforts, schedule
from climate.ecobee.thermostats import load_thermostats

CONFIG = Path("climate/config")


def main() -> None:
    registry = load_thermostats(CONFIG / "thermostats.yaml")

    data = schedule.load_schedule(CONFIG / "schedule.yaml")
    for name, _, days in schedule.iter_thermostat_entries(data, registry):
        print(f"{name} schedule")
        for day, slots in zip(schedule.DAYS_ORDER, schedule.build_schedule_array(days), strict=True):
            changes = [next(run) for _, run in groupby(enumerate(slots), key=lambda s: s[1])]
            print(f"  {day:<10}" + "  ".join(f"{i // 2:02}:{i % 2 * 30:02} {ref}" for i, ref in changes))

    data = comforts.load_comforts(CONFIG / "comforts.yaml")
    for name, _, modes in comforts.iter_thermostat_entries(data, registry):
        print(f"{name} comforts")
        for ref, mode in modes.items():
            print(f"  {ref:<10}heat {mode['heat_temp']}  cool {mode['cool_temp']}")


if __name__ == "__main__":
    try:
        main()
    except ValueError as e:
        sys.exit(f"Error: {e}")
