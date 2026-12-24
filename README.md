<p align="center">
  <img src="assets/logo.png" width="144" alt="Crescent moon and a turquoise sound wave">
</p>

# KALLSUP White Noise MQTT

[![Tests](https://github.com/florianwittkamp/kallsup-white-noise-mqtt/actions/workflows/tests.yml/badge.svg)](https://github.com/florianwittkamp/kallsup-white-noise-mqtt/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3dd6ba)](LICENSE)

Turn an IKEA KALLSUP Bluetooth speaker into a local player for white, pink and brown noise, rain, airplane cabin ambience and ocean waves. A macOS LaunchAgent plays the audio and exposes controls to Home Assistant through MQTT Discovery. Once playback starts, it continues through broker and Home Assistant outages.

**Independent project.** This project is not affiliated with, endorsed by or sponsored by IKEA. Product names are used solely to identify compatible hardware.

The bridge targets one paired speaker per macOS user. It was tested on Apple Silicon with a KALLSUP. Other speakers must expose a stereo CoreAudio output with a UID such as `AA-BB-CC-DD-EE-FF:output`. The bridge checks the device identity before starting the stream and during playback. It stops if it cannot verify the output.

## Requirements

- A Mac with Bluetooth, a logged-in user and Xcode Command Line Tools (`xcode-select --install`)
- A framework build of Python 3.15 with development headers, such as Homebrew Python
- An MQTT broker, a dedicated account and the Home Assistant MQTT integration with discovery enabled under `homeassistant`
- A paired speaker available as a macOS audio output

## Quick start

Keep the checkout in a permanent location. The native launcher embeds its path.

Follow the steps below, or ask your AI coding assistant to set up and install the bridge for you. Enter your MQTT password directly in the terminal when prompted.

> Read [AGENTS.md](AGENTS.md) and this README, check the prerequisites on my Mac, then help me configure and install the bridge. Verify that Home Assistant detects the speaker without starting playback.

1. Pair the speaker in macOS. Setup lists known Bluetooth devices with connected devices first. Choose the speaker by number. If the inventory is unavailable, or devices look alike, use manual entry and check the full address with `system_profiler SPBluetoothDataType`. Keep the output private.
2. Run the following commands from the repository root.

   ```bash
   ./setup.sh
   ./install.sh
   ```

3. Allow Bluetooth and local network access for KALLSUP when macOS asks. You can review these permissions under **System Settings → Privacy & Security**.
4. Run `./doctor.sh` after granting permissions. In Home Assistant, open **Settings → Devices & services → MQTT** and find the speaker by name. Check Bluetooth connectivity, set a low volume and turn on playback.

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
| Maximum software volume | Integer from 1 to 100. Defaults to 100 for new and existing configurations without `max_volume`. |
| Startup volume | Initial software volume. Playback starts off. |
| Button noise and volume | Preset for a physical Play/Pause press while idle |

Settings are stored in `~/.config/kallsup-bridge/config.json` with file mode 600. The password is stored in plain text. Keep this file out of Git and support requests. To change settings, repeat setup and installation. Reinstallation interrupts playback.

## Controls and recovery

- **Playback, noise and volume** control the local player. The player acknowledges the software level applied in its audio callback. Missing acknowledgements stop playback after two seconds. A percentage does not measure sound pressure.
- **Maximum volume** limits the Home Assistant slider, startup level, physical button preset, resumed playback and direct MQTT commands. Valid requests above the ceiling are clamped. Set **Maximum volume** in Home Assistant (1–100%) or send an integer to `kallsup/<id>/max_volume/set`. Changes persist in the local settings. Lowering the maximum immediately clamps playback. Raising it leaves the current volume unchanged. Restrict write access to this command to trusted users. This does not control the speaker's hardware volume.
- **Playback status** is a read-only MQTT enum on `kallsup/<id>/playback_status/state`. It reports `idle` (ready), `playing` (player started), `disconnected` (output missing), `reconnecting` (manual attempt), `recovering` (automatic resume pending) or `error` (player failure). The switch can remain on during recovery. The status tracks the player, not acoustic output.
- **Play/Pause** starts the configured preset or stops playback. Detection depends on device-specific AVRCP entries in the macOS unified log. System updates can change their format. Other media apps may also respond.
- **Bluetooth** reports whether the configured audio output is available. **Reconnect** makes one attempt to reach the paired speaker. It cannot power on a switched-off speaker.
- **Battery level** is sampled once per minute. Missing readings become unavailable. The optional macOS property `batteryPercentSingle` may change between releases. RSSI is measured in dBm.
- **Automatic recovery** applies only after a Bluetooth interruption during playback. Retry delays are 5, 15, 30 and 60 seconds, then 300 seconds. Playback fades in over five seconds if the output returns within 15 minutes. The switch stays on during recovery so you can cancel with an off command. Restarting the service clears pending recovery.

### Example bedtime preset

During setup, choose **5 (Airplane cabin)** for the button sound and **35%** for the button volume. Set the maximum volume to at least 35%. Press Play/Pause once to start this preset and again to stop.

To match the preset in Home Assistant, set Volume to 35% and select Airplane cabin in the bedtime script. Wait for both values to be confirmed before turning on Playback. In a separate good-night script, set only Volume to 15% so an idle speaker stays off. Use the exact sound label shown on your device if you customized the names.

### Bluetooth audio diagnostics

While playing, the bridge reads fresh macOS Bluetooth A2DP link reports from the same local log stream used for button events. Three diagnostic sensors summarize the last ten seconds about every ten seconds:

- **Signal strength** is the average reported RSSI in dBm. The existing Bluetooth signal strength entity uses this live reading and becomes unavailable while idle. The duplicate Mac A2DP signal strength entity is retired.
- **Retransmissions** is the percentage of transmission attempts that were retries, weighted by packet counts. This is not the fraction of audio lost.
- **TxFlush packets** counts reported TxFlush packets in that window. Zero does not rule out audible gaps.

Retransmissions and TxFlush are disabled by default. Enable them manually on the MQTT device if needed. Previously enabled entities may retain their registry settings.

These are Mac stream measurements. macOS can redact device identity, so the bridge cannot independently prove which speaker generated a report. Use with one active Bluetooth audio output. Windows with multiple reported handles or fewer than three valid samples are skipped. Values are not retained, expire after 25 seconds without updates and require active playback. Changes to Apple's log format or permissions may prevent sampling without interrupting playback.

The player requests high output latency and 4096-frame blocks (about 85 ms at 48 kHz) to tolerate local scheduling delays. This can delay control changes and cannot improve radio reception.

## MQTT security and permissions

The bridge initiates an outbound connection. It needs no port forwarding. Use TLS with a trusted certificate matching the broker hostname or IP. Plain MQTT exposes credentials and commands to anyone able to observe the connection.

Replace `<id>` with your device ID. Only trusted controllers should publish commands.

| Bridge permission | Topics |
| --- | --- |
| Read | `homeassistant/status`, `kallsup/<id>/+/set` |
| Write | `kallsup/<id>/availability`, `kallsup/<id>/+/state` |
| Write | `kallsup/<id>/battery/availability` |
| Write | `homeassistant/+/kallsup_<id>/+/config` |

Send commands without retain. The bridge ignores retained commands on subscription and republishes local state on reconnect. Home Assistant control is unavailable while MQTT is offline.

## Operations

The LaunchAgent runs from login to logout. The app lives at `~/Applications/KALLSUP-Bridge.app`. Logs rotate at approximately 1 MiB with five backups.

```bash
launchctl print "gui/$(id -u)/local.kallsup.bridge"
tail -n 50 "$HOME/Library/Logs/kallsup-bridge.log"
```

If the speaker is unavailable, check the exact name, address and macOS permissions. To restart the service after resolving a problem, run `launchctl kickstart -k "gui/$(id -u)/local.kallsup.bridge"`. This stops active playback.

### Diagnostics and upgrades

`./doctor.sh` checks the framework, developer tools, dependencies, configuration, Bluetooth output, app signature, reconnect helper and LaunchAgent. It authenticates with a temporary MQTT client ID and checks subscription acknowledgements without publishing or playing audio. A broker restricting client IDs may reject the probe. This does not verify publish permissions. Use `./doctor.sh --offline` to skip MQTT.

Run `./install.sh --build-only` for a disposable build without touching the installed app, LaunchAgent or settings. Normal installation stages and verifies the build before unloading the agent. If activation fails, the installer tries to restore the previous app, native helpers and plist. It does not roll back Git changes, settings or Python dependencies. Keep a backup before upgrading and install while playback is idle.

Dependabot checks Python dependencies and GitHub Actions weekly. Review changes and run hardware tests before merging audio stack updates.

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

The two source recordings, `white.wav` and `brown.wav`, were generated with OpenAI Sound from text prompts for steady noise. No reference recordings were supplied. [prepare.py](prepare.py) shapes the white recording into the white and pink loops and processes the brown recording into the brown loop. Additional OpenAI Sound recordings of rain on a roof, airliner ambience and coastal surf were mixed, crossfaded and levelled for continuous playback. Existing three-label configurations keep their original names and append the new English options. To localize all sounds, set `sound_labels` to six unique labels in the order white, pink, brown, rain, airplane cabin and ocean waves. Keep `button_sound` consistent with these labels. Playback uses the six files in `loops/` and requires no streaming account or internet access.

## License

The source code and documentation are available under the [MIT License](LICENSE).
The [Audio License](AUDIO-LICENSE.md) covers the source WAV files and processed loops. Neither license covers the project logo.
