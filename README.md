# KALLSUP Bridge für macOS und Home Assistant

Ein Mac spielt weißes, rosa oder braunes Rauschen auf einem gekoppelten
Bluetooth-Lautsprecher ab. Home Assistant steuert die Wiedergabe über MQTT.
Die Audiodateien liegen lokal. Eine laufende Wiedergabe bleibt bei einem
Ausfall des Brokers oder von Home Assistant aktiv.

Entwickelt für IKEA KALLSUP auf Apple Silicon. Andere Lautsprecher sind
nicht getestet. Die Bridge setzt einen Stereoausgang mit der CoreAudio-UID
in der Form `AA-BB-CC-DD-EE-FF:output` voraus. Sie prüft die Identität vor
und während der Wiedergabe. Bei fehlender Übereinstimmung bleibt sie stumm.

## Voraussetzungen

- Mac mit angemeldetem Benutzer, Bluetooth und Xcode Command Line Tools
  (`xcode-select --install`)
- Homebrew-Python 3.15 als Framework, inklusive Entwicklungsheadern.
  Die Abhängigkeiten sind in `requirements.txt` festgelegt.
- MQTT-Broker, eigener MQTT-Benutzer und MQTT-Integration in Home Assistant
  mit Discovery-Präfix `homeassistant`
- Lautsprecher mit dem Mac gekoppelt und als Audioausgang verfügbar

## Einrichtung

Das Repository an einem dauerhaften, für den Benutzer beschreibbaren Ort
ablegen. Im Terminal in diesen Ordner wechseln. Der App-Starter enthält den
lokalen Projektpfad. Nach einem Umzug ist die Installation zu wiederholen.

1. Den Bluetooth-Namen und die Adresse des eigenen Lautsprechers lokal mit
   `system_profiler SPBluetoothDataType` nachsehen. Diese Ausgabe kann auch
   Kennungen anderer Geräte enthalten.
2. `./setup.sh` ausführen. Für eine bestimmte Python-Installation zum Beispiel
   `PYTHON="$(brew --prefix python@3.15)/bin/python3.15" ./setup.sh` verwenden.
   Das Skript richtet eine virtuelle Umgebung ein und fragt die Einstellungen ab.
3. `./install.sh` ausführen. Das baut die lokalen Programme und startet den
   LaunchAgent für den aktuellen Benutzer. Kein sudo erforderlich.
4. Zugriffe auf Bluetooth und das lokale Netzwerk für die App erlauben.
   Bei Problemen die Freigaben unter Systemeinstellungen → Datenschutz &
   Sicherheit kontrollieren.
5. In Home Assistant unter Einstellungen → Geräte & Dienste → MQTT den
   konfigurierten Lautsprecher öffnen. Erst den Bluetooth-Status prüfen,
   dann die Lautstärke niedrig einstellen und die Wiedergabe einschalten.

### Was fragt das Setup ab?

| Feld | Bedeutung |
|---|---|
| MQTT-Broker | IP-Adresse oder DNS-Name ohne Protokoll und Port |
| TLS und Port | TLS mit Zertifikatsprüfung ist voreingestellt. Standardport 8883, ohne TLS 1883 |
| Benutzer und Passwort | Eigener MQTT-Zugang. Die Passworteingabe bleibt verdeckt |
| Bluetooth-Name | Exakter Gerätename in macOS, auch bei umbenannten Lautsprechern |
| Bluetooth-Adresse | Sechs Hexadezimalpaare, z. B. `02:00:00:00:00:01`. Bindestriche sind ebenfalls möglich |
| Geräte-ID | Eindeutiger stabiler Bezeichner für MQTT und Home Assistant, z. B. `speaker` |
| Startlautstärke | Voreinstellung nach einem Dienststart. Wiedergabe bleibt zunächst aus |
| Lautsprechertaste | Rauschart und Lautstärke für den Start per Play/Pause |

Die Konfiguration liegt in `~/.config/kallsup-bridge/config.json`. Das Passwort
steht dort im Klartext mit Dateimodus 600. Die Datei gehört nicht ins Repository.
Das Setup prüft Eingaben lokal. Erst beim Start des Dienstes werden die
Brokerverbindung und die tatsächliche Geräteverfügbarkeit geprüft.

Bei Änderungen erneut `./setup.sh` und danach `./install.sh` ausführen.
Die Installation startet die Bridge neu und unterbricht laufende Wiedergabe.
Pro macOS-Benutzer wird eine Instanz unterstützt. Beim Wechsel der Geräte-ID
entstehen neue Discovery-Einträge. Alte Einträge bei Bedarf separat entfernen.

## Bedienung

Home Assistant erhält Schalter, Rauschauswahl, Lautstärkeregler, die Taste
„Neu verbinden“ und Sensoren für Bluetooth, Akkustand und Signalstärke.
Es werden keine Dashboards, Szenen oder Automationen vorausgesetzt.

- Die Lautsprechertaste startet das konfigurierte Rauschen oder stoppt es.
  Die Erkennung nutzt gerätespezifische AVRCP-Einträge im macOS-Protokoll.
  Das Format kann sich mit macOS-Updates ändern. Andere Medien-Apps können
  ebenfalls auf den Systembefehl reagieren.
- Bei Bluetooth-Abbruch während der Wiedergabe versucht die Bridge bis zu
  15 Minuten, die Verbindung wiederherzustellen. Die Wartezeiten betragen
  5, 15, 30, 60 und anschließend jeweils 300 Sekunden. Bei Rückkehr blendet
  die Wiedergabe über fünf Sekunden ein. Der Schalter bleibt während der
  Wartezeit an, damit Ausschalten eine Wiederaufnahme abbrechen kann.
- „Neu verbinden“ versucht einmal, den bereits gekoppelten Lautsprecher zu
  erreichen. Ein ausgeschaltetes Gerät lässt sich damit nicht einschalten.
- Akku und RSSI werden einmal pro Minute abgefragt. Unterstützt das Gerät
  einen Wert nicht, bleibt der Sensor unverfügbar. Die optionale Eigenschaft
  `batteryPercentSingle` kann je nach macOS-Version fehlen.
- Der Player bestätigt den im Audio-Callback übernommenen Sollpegel.
  Ohne Bestätigung nach zwei Sekunden stoppt die Wiedergabe. Prozentwerte
  sind Softwarepegel, keine Messung der tatsächlichen Lautstärke.

## MQTT und Sicherheit

Die Bridge stellt ausgehende Verbindungen her. Sie benötigt keine
Portweiterleitung. Ohne TLS sind Zugangsdaten und Befehle im Netzwerk
unverschlüsselt. Bei TLS müssen die Zertifikatskette und der konfigurierte
Hostname oder die IP-Adresse für Python gültig sein.

Für minimale Brokerrechte `<id>` durch die Geräte-ID ersetzen. Nur die
vorgesehenen Steuerclients sollten Befehle veröffentlichen dürfen.

| Richtung für die Bridge | MQTT-Themen |
|---|---|
| Lesen | `homeassistant/status`, `kallsup/<id>/+/set` |
| Schreiben | `kallsup/<id>/availability`, `kallsup/<id>/+/state` |
| Schreiben | `kallsup/<id>/battery/availability`, `kallsup/<id>/rssi/availability` |
| Schreiben | `homeassistant/+/kallsup_<id>/+/config` |

Steuerbefehle ohne Retain senden. Der Dienst verwirft gespeicherte Befehle
bei der Anmeldung und veröffentlicht den aktuellen Zustand erneut.
Bei unterbrochener MQTT-Verbindung ist keine Steuerung über Home Assistant möglich.

## Betrieb und Diagnose

Der LaunchAgent startet bei der Anmeldung und endet beim Abmelden.
Die App liegt in `~/Applications/KALLSUP-Bridge.app`. Die lokale Signatur
kann nach Neubauten erneute Freigaben erfordern.

```bash
launchctl print "gui/$(id -u)/local.kallsup.bridge"
tail -n 50 "$HOME/Library/Logs/kallsup-bridge.log"
launchctl kickstart -k "gui/$(id -u)/local.kallsup.bridge"
```

Die Logrotation hält eine aktive Datei und fünf Archive mit je etwa 1 MiB.
Bei fehlender Ausgabe Namen und Adresse prüfen. Nach Änderungen an Python,
PortAudio oder sounddevice die Hardwaretests wiederholen. Die Geräteprüfung
benötigt den PortAudio-Streamzeiger und die macOS-spezifische Geräteabfrage.

### Tests

```bash
.venv/bin/python -m unittest -v
```

Die Standardtests verwenden Testdaten und überspringen drei Hardwaretests.
Für die zusätzlichen stummen Tests zuerst die Bridge einrichten und den
Lautsprecher verbinden. Außerhalb einer laufenden Wiedergabe ausführen.

```bash
KALLSUP_HARDWARE_TEST=1 .venv/bin/python -m unittest -v
```

### Deinstallation

```bash
launchctl bootout "gui/$(id -u)/local.kallsup.bridge"
```

Danach die Datei `~/Library/LaunchAgents/local.kallsup.bridge.plist` und
die App aus dem Benutzerordner entfernen. Konfiguration, Logs und
Projektordner separat entfernen, falls sie nicht mehr benötigt werden.
Gespeicherte Discovery-Einträge können im Broker zurückbleiben.

## Audiodateien

Die beiden WAV-Quellen stammen aus OpenAI Sound. `prepare.py` bearbeitet
sie zu den drei mitgelieferten Schleifen in `loops/`. Die Wiedergabe
benötigt weder ein externes Medienkonto noch eine Internetverbindung.

## Bestehende MQTT-Installation übernehmen

Vor dem ersten Start können in der lokalen JSON-Konfiguration drei optionale
Zeichenketten gesetzt werden. `topic_base` ersetzt das Präfix `kallsup/<id>`,
`discovery_id` ersetzt `kallsup_<id>` in den Discovery-Themen, Geräte- und
Entitätskennungen. `client_id` ersetzt die MQTT-Client-ID `kallsup-<id>`.
Bei unveränderter Geräte-ID erhält ein erneutes Setup diese Einstellungen.
Die bisherige Instanz vor der Übernahme stoppen. Niemals zwei Clients mit
derselben MQTT-Client-ID gleichzeitig betreiben.
