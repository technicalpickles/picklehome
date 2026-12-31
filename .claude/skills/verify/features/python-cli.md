# Python CLIs

Each integration is a module with a command-line tool behind a `just` recipe. The [README table](../../../../README.md#whats-here) lists them.

## Sub-features

- `cli-args`: commands and options parse.
- `cli-output`: a command prints the right thing for a given device state.
- `cli-refusal`: a command with no credentials says so and exits non-zero.

## How to get to it (user POV)

- `just <module> <command>`, or `just climate-<command>`.

## Driving it with pytest and just

Preconditions: Launch and Doctor passed.

- **Behavior.** Run the module's tests: `uv run pytest tests/<module> -v`. Device responses are mocked, so this is the only offline proof of what a command does with a device. Add a test that fails without your change.
- **Arguments.** `just <module> --help` lists the commands. For climate, run `uv run python -m climate.sync --help`.
- **Refusal.** `just climate-status` prints `ECOBEE_API_KEY not set` and exits 1.
- **A real command, end to end.** `just climate-locations` needs no device. It prints one location at `(10.0000, 20.0000)`, the fake one.

## Gotchas

- Use `just`, not `uv run`, for anything past `--help`. See Traps in [SKILL.md](../SKILL.md).
- `just sonos` and `just bgw` need no login, so the fake `.env` does not stop them reaching real devices. They only read.
