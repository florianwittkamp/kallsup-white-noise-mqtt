# Working on KALLSUP White Noise MQTT

These instructions apply to the entire repository. Keep tracked documentation, code comments, UI defaults, tests, logs and commit messages in English. Reply to the user in their preferred language.

## Start here

1. Read [README.md](README.md) and check `git status -sb`, the current branch and the requested scope. Preserve unrelated work.
2. Treat the checkout as potentially live. On macOS, inspect `launchctl print "gui/$(id -u)/local.kallsup.bridge"` and compare the working directory with the checkout before changing runtime files.
3. Identify which layers change. A documentation task should not rebuild, restart, pair a device, play audio, publish MQTT messages or change Home Assistant.
4. Keep hostnames, addresses, user paths, real entity IDs, config files, credentials, private logs and local signing details outside Git. Use synthetic fixtures. Do not print the live configuration or paste a full Bluetooth inventory into an issue.

## Code map

| File | Responsibility |
| --- | --- |
| `setup.sh`, `service.py` | Virtual environment, interactive settings, validation, atomic config write |
| `install.sh`, `installer.py`, `build-app.sh`, `launcher.c` | User LaunchAgent, locally signed app, isolated Python entry point |
| `build-audio.sh`, `audio.m` | CoreAudio output identity, connection status and macOS media registration |
| `reconnect.m`, `reconnect.plist` | Paired-device connection, battery and raw RSSI queries |
| `service.py` | MQTT Discovery, event queue, controller state, recovery, AVRCP monitor, rotating logs |
| `player.py` | Per-playback process, verified output, loop playback, gain ramp and acknowledgement protocol |
| `prepare.py`, `loops/` | Offline WAV processing and shipped playback assets |
| `doctor.sh`, `doctor.py` | Read-only diagnostics with an optional isolated MQTT probe |
| `test_service.py`, `test_bridge.py` | Unit tests, mocked failures and opt-in silent hardware tests |

## Runtime boundaries

The service reads settings from `~/.config/kallsup-bridge/config.json`. Setup writes this file and installation replaces the app and restarts the agent. Neither command is a harmless test on a production Mac. Prefer a disposable checkout for builds, with a temporary HOME for filesystem output. Changing HOME alone does not isolate launchctl, Bluetooth, audio hardware or MQTT.

The launcher embeds the checkout path and invokes the virtual environment with Python isolation enabled. A running service can load an edited player, dylib, helper or loop on the next action. Stage coupled changes away from a live checkout. Coordinate activation and rollback when changing the process protocol. Keep the prior working build available until verification finishes.

## Invariants

- Keep credentials in the local config, mode 600, inside a private directory. Preserve TLS verification. Validate topic components and addresses before use. Never execute arbitrary MQTT payloads or accept arbitrary file paths as sounds.
- Treat device IDs, discovery topics, unique IDs, noise option strings and availability conventions as public interfaces. Preserve migration overrides. The speaker name only narrows candidates. Verify the configured CoreAudio UID against the opened PortAudio stream before playback and periodically thereafter. Fail closed without using the default output.
- The MQTT thread hands work to the controller queue. Keep blocking device queries and reconnect attempts off the main loop. A broker outage must not stop local playback. Republish current state on reconnect. Never run two instances with the same client ID.
- The player reads one volume byte per command. It may coalesce slider updates. Its binary reply uses `!QB` for the cumulative command count and applied level. Reserve player stdout for this protocol. Keep startup and runtime acknowledgements synchronized with the parent.
- Only a Bluetooth interruption during active playback may arm recovery. Respect the 15-minute window, manual cancellation, five-second fade and one reconnect worker at a time. Avoid duplicate toggles between AVRCP and macOS media callbacks.
- Only the configured speaker's new AVRCP events should toggle playback. Keep Bluetooth connectivity distinct from MQTT availability. Never report stale battery or RSSI values as current after disconnection.
- Preserve the source recordings and loop gain unless the task specifically changes audio. `prepare.py` overwrites tracked WAV files.

## Verification

Run the following from the repository root using a prepared environment.

```bash
git diff --check
for script in *.sh; do bash -n "$script" || exit 1; done
.venv/bin/python -m pip check
.venv/bin/python -m unittest -v
```

For a fresh development checkout create a virtual environment with `python3 -m venv .venv` and install `.venv/bin/python -m pip install -r requirements.txt`. This avoids the interactive setup and production configuration.

- Add regression tests for changed behavior. Use mocks, temporary directories and controlled clocks for MQTT, configuration, subprocesses and recovery deadlines. Verify both positive and negative paths.
- For native changes, compile in a scratch directory with the same flags as the build scripts. Verify the app signature and lint plists. Do not invoke the installer just to check compilation.
- Only run the hardware suite when the speaker is idle and the user has authorized hardware testing. It opens real streams at volume zero. Use `KALLSUP_HARDWARE_TEST=1 .venv/bin/python -m unittest -v`. Never run the full bedtime or security scenes as a smoke test.
- For an authorized deployment, record the current settings first. Verify one agent, one broker connection, the eleven expected entities and their identifiers. Check the actual playback state after migration. Report any unverified physical behavior separately from simulated results.

## Handoff

Review `git diff` and `git diff --cached` for accidental local data or binary changes. Update the README when setup, MQTT contracts or user-visible behavior changes. Commit only relevant files. Push only when requested. Report checks, skipped tests, runtime changes and any outstanding migration steps. Avoid publishing private deployment history.
