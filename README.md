<p align="center">
  <img src="assets/logo.png" width="144" alt="Crescent moon and a turquoise sound wave">
</p>

# KALLSUP White Noise MQTT

[![Tests](https://github.com/florianwittkamp/kallsup-white-noise-mqtt/actions/workflows/tests.yml/badge.svg)](https://github.com/florianwittkamp/kallsup-white-noise-mqtt/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3dd6ba)](LICENSE)

Turn an IKEA KALLSUP Bluetooth speaker into a local white, pink or brown noise player. A macOS LaunchAgent plays the audio and exposes controls to Home Assistant through MQTT Discovery. Once playback starts, it continues through broker and Home Assistant outages.

**Independent project.** This project is not affiliated with, endorsed by or sponsored by IKEA. Product names are used solely to identify compatible hardware.

The bridge targets one paired speaker per macOS user. It was tested on Apple Silicon with a KALLSUP. Other speakers must expose a stereo CoreAudio output with a UID such as `AA-BB-CC-DD-EE-FF:output`. The bridge checks the device identity before starting the stream and during playback. It stops if it cannot verify the output.

## Requirements

- A Mac with Bluetooth, a logged-in user and Xcode Command Line Tools (`xcode-select --install`)
- A framework build of Python 3.15 with development headers, such as Homebrew Python
- An MQTT broker, a dedicated account and the Home Assistant MQTT integration with discovery enabled under `homeassistant`
- A paired speaker available as a macOS audio output

## Quick start

Keep the checkout in a permanent location. The native launcher embeds its path.

1. Find the speaker's exact name and Bluetooth address with `system_profiler SPBluetoothDataType`. Keep the output private because it can identify other devices.
2. Run the following commands from the repository root.

   ```bash
   ./setup.sh
   ./install.sh
   ```

3. Allow Bluetooth and local network access for KALLSUP when macOS asks. You can review these permissions under **System Settings → Privacy & Security**.
4. In Home Assistant, open **Settings → Devices & services → MQTT** and find the speaker by name. Check Bluetooth connectivity, set a low volume and turn on playback.

`setup.sh` creates a virtual environment and installs the pinned dependencies. To select a Python installation when creating the environment, run `PYTHON="$(brew --prefix python@3.15)/bin/python3.15" ./setup.sh`. Setup validates the input locally. The service checks connectivity after installation.

`install.sh` builds the native components, signs the app locally and starts the user LaunchAgent. Run it without sudo. Moving the checkout requires another installation. Rebuilding can trigger new permission prompts.

## Settings

| Prompt | What to enter |
| --- | --- |
| MQTT broker | IP address or hostname without a scheme or port |
| TLS and port | TLS defaults to enabled on 8883. Plain MQTT defaults to 1883. |
| Username and password | Dedicated broker credentials. Password input is hidden. |
| Bluetooth name | Exact name shown in macOS, including any custom name |
| Bluetooth address | Six hex pairs, for example `02:00:00:00:00:01`. Hyphens also work. |
| Device ID | Stable ID unique on this broker, for example `speaker` |
| Startup volume | Initial software volume. Playback starts off. |
| Button noise and volume | Preset for a physical Play/Pause press while idle |

Settings are stored in `~/.config/kallsup-bridge/config.json` with file mode 600. The password is stored in plain text. Keep this file out of Git and support requests. To change settings, repeat setup and installation. Reinstallation interrupts playback.

### Migrating an existing installation

Stop the previous instance before starting this one. Two clients with the same MQTT client ID will disconnect each other. Changing the device ID can create new entities and leave retained discovery messages behind.

Before installation, you can add these optional keys to the local JSON file. Setup preserves them when the device ID stays the same.

| Key | Purpose |
| --- | --- |
| `topic_base` | Override the default `kallsup/<id>` topic prefix |
| `discovery_id` | Override `kallsup_<id>` in discovery paths, device identifiers and entity unique IDs |
| `client_id` | Override the MQTT client ID `kallsup-<id>` |
| `sound_labels` | Three unique strings for white, pink and brown noise, in that order. Each must fit in 64 UTF-8 bytes. |

The default selection values are `White noise`, `Pink noise` and `Brown noise`. When upgrading from a translated installation, set `sound_labels` to your exact previous options and ensure `button_sound` matches one of them. These strings are MQTT payloads that existing automations may depend on.

## Controls and recovery

- **Playback, noise and volume** control the local player. The player acknowledges the software level applied in its audio callback. Missing acknowledgements stop playback after two seconds. A percentage does not measure sound pressure.
- **Play/Pause** starts the configured preset or stops playback. Detection depends on device-specific AVRCP entries in the macOS unified log. System updates can change their format. Other media apps may also respond.
- **Bluetooth** reports whether the configured audio output is available. **Reconnect** makes one attempt to reach the paired speaker. It cannot power on a switched-off speaker.
- **Battery level and Bluetooth signal strength** are sampled once per minute. Missing readings become unavailable. The optional macOS property `batteryPercentSingle` may change between releases. RSSI is measured in dBm.
- **Automatic recovery** applies only after a Bluetooth interruption during playback. Retry delays are 5, 15, 30 and 60 seconds, then 300 seconds. Playback fades in over five seconds if the output returns within 15 minutes. The switch stays on during recovery so you can cancel with an off command. Restarting the service clears pending recovery.

## MQTT security and permissions

The bridge initiates an outbound connection. It needs no port forwarding. Use TLS with a trusted certificate matching the broker hostname or IP. Plain MQTT exposes credentials and commands to anyone able to observe the connection.

Replace `<id>` with your device ID and adjust the paths for any migration overrides. Only trusted controllers should publish commands.

| Bridge permission | Topics |
| --- | --- |
| Read | `homeassistant/status`, `kallsup/<id>/+/set` |
| Write | `kallsup/<id>/availability`, `kallsup/<id>/+/state` |
| Write | `kallsup/<id>/battery/availability`, `kallsup/<id>/rssi/availability` |
| Write | `homeassistant/+/kallsup_<id>/+/config` |

Send commands without retain. The bridge ignores retained commands on subscription and republishes local state on reconnect. Home Assistant control is unavailable while MQTT is offline.

## Operations

The LaunchAgent runs from login to logout. The app lives at `~/Applications/KALLSUP-Bridge.app`. Logs rotate at approximately 1 MiB with five backups.

```bash
launchctl print "gui/$(id -u)/local.kallsup.bridge"
tail -n 50 "$HOME/Library/Logs/kallsup-bridge.log"
```

If the speaker is unavailable, check the exact name, address and macOS permissions. To restart the service after resolving a problem, run `launchctl kickstart -k "gui/$(id -u)/local.kallsup.bridge"`. This stops active playback.

### Tests

[GitHub Actions](.github/workflows/tests.yml) checks the shell scripts and plist, builds the native audio and Bluetooth helpers, checks the launcher syntax and runs the default tests on macOS for pushes and pull requests. You can also start a run from the Actions tab. CI requires no broker credentials or paired speaker.

Run `.venv/bin/python -m unittest -v` for the default suite. Three hardware tests are skipped. After installation, with the paired speaker connected and playback idle, run the full suite with silent output.

```bash
KALLSUP_HARDWARE_TEST=1 .venv/bin/python -m unittest -v
```

Repeat hardware tests after Python, sounddevice or PortAudio updates. Output verification uses the PortAudio stream pointer and a macOS-specific API. See [AGENTS.md](AGENTS.md) for the code map and development workflow.

### Uninstall

Run `launchctl bootout "gui/$(id -u)/local.kallsup.bridge"`. Remove `~/Library/LaunchAgents/local.kallsup.bridge.plist` and the app. Remove the configuration, logs and checkout separately if no longer needed. Retained discovery entries may remain on the broker.

## Audio

OpenAI Sound provided the two source WAV files. `prepare.py` processes them into three loops under `loops/`. Playback uses the included files and requires no streaming account or internet access.


## License

The source code and documentation are available under the [MIT License](LICENSE).
The WAV recordings, processed loops and logo are separate assets outside this license.
