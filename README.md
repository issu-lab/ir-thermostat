![IR Thermostat](assets/ir-thermostat-banner.png)

<div align="center">

[![Status](https://img.shields.io/badge/status-active%20development-F0B429?style=flat-square)](#project-status)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-41BDF5?style=flat-square&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![AppDaemon](https://img.shields.io/badge/AppDaemon-4.x-C346F4?style=flat-square)](https://appdaemon.readthedocs.io/)
[![MQTT](https://img.shields.io/badge/MQTT-required-660066?style=flat-square&logo=eclipsemosquitto&logoColor=white)](https://mqtt.org/)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-C346F4?style=flat-square)](LICENSE)

**A feedback-aware thermostat for stateless infrared climate systems.**

IR Thermostat is an AppDaemon application that controls an infrared air conditioner through Home Assistant and verifies commands using real electrical power consumption.

</div>

---

## Project Status

| Field | Current state |
|---|---|
| **Maturity** | 🟡 Active Development |
| **Used in my homelab** | ✅ Yes |
| **Recommended for production** | ❌ No |
| **Setup difficulty** | 🔴 Advanced |
| **Documentation** | 🟡 In progress |
| **Current code version** | `1.0.0` |

> [!NOTE]
> **Advanced setup:** this project requires AppDaemon, MQTT, an existing IR transmitter integration, a dedicated power sensor and careful calibration for the controlled appliance.

> [!WARNING]
> IR control is stateless and may become desynchronized from the physical appliance. Power feedback reduces this risk but does not provide safety certification. Never use this project as a replacement for electrical protections or manufacturer safety controls.

---

## Why It Exists

Infrared climate devices usually provide no direct confirmation that a command was received. A transmitted command may be missed, the appliance may already be running, or somebody may operate it with the original remote control.

IR Thermostat adds a feedback loop:

1. Home Assistant sends a climate command through MQTT.
2. AppDaemon triggers the configured IR switch.
3. The application waits for a measurable change in electrical consumption.
4. Failed commands are retried.
5. External manual operation is detected from power usage.
6. Home Assistant receives the updated climate and diagnostic state through MQTT Discovery.

The project was built for a specific real installation and is shared as a reusable technical reference.

---

## Features

- 📡 Stateless IR control through a Home Assistant switch.
- ⚡ Command verification using electrical power feedback.
- 🔁 Retry logic with a maximum number of attempts.
- 👁️ Detection of manual power-on and power-off events.
- 🌡️ Average temperature from two sensors.
- 💧 Humidity and pressure inputs for perceived-temperature calculation.
- 🎚️ Heating and cooling presets.
- 📱 MQTT Discovery climate entity.
- 🧾 Additional diagnostic state sensor.
- 🧭 Command-source tracking: application, manual or unknown.
- ⚠️ Persistent IR failure state until the next explicit command.
- 📉 MQTT state deduplication.

---

## Architecture

```text
Home Assistant
├── Climate controls and automations
├── Temperature, humidity and pressure sensors
├── Electrical power sensor
└── Stateless IR switch
          │
          ▼
      AppDaemon
├── MQTT command handler
├── Climate state machine
├── IR pulse and retry control
├── Power-feedback verification
├── Manual-operation detection
└── MQTT Discovery and state publishing
```

### Command flow

```text
MQTT command
    │
    ▼
Queue on/off request
    │
    ▼
Send IR pulse
    │
    ▼
Wait 35 seconds
    │
    ▼
Read power sensor
    ├── Expected power state reached → confirm
    └── Unexpected power state       → retry, then report failure
```

---

## Requirements

- Home Assistant.
- AppDaemon 4.x.
- An MQTT broker available to both Home Assistant and AppDaemon.
- AppDaemon MQTT plugin configured with the `appdaemon` namespace.
- A Home Assistant switch that sends the required IR toggle command.
- A power sensor measuring the controlled appliance.
- One or two temperature sensors.
- Optional humidity and pressure sensors.

The current implementation was developed around a Broadlink IR transmitter and a PZEM power sensor, but equivalent Home Assistant entities may be used after calibration.

---

## Installation

### 1. Copy the application

Copy these files into the AppDaemon `apps` directory:

```text
/config/apps/
├── termostato_casa.py
└── termostato_casa.yaml
```

The Italian filenames are retained for compatibility with the current code version.

### 2. Configure MQTT

The AppDaemon MQTT plugin must use the `appdaemon` namespace and subscribe to the application topics:

```yaml
appdaemon:
  plugins:
    HASS:
      type: hass
      token: !env_var SUPERVISOR_TOKEN
    MQTT:
      type: mqtt
      namespace: appdaemon
      client_host: 192.0.2.10
      client_port: 1883
      client_user: "mqtt-user"
      client_password: "change-me"
      subscribe_topics:
        - "appdaemon/ir_thermostat/#"
```

> [!IMPORTANT]
> Never commit real MQTT credentials, Home Assistant tokens or private entity details.

### 3. Configure the application

Adapt `termostato_casa.yaml` to your entities:

```yaml
ir_thermostat:
  module: termostato_casa
  class: Termostato

  sensor_temperatura_1: sensor.living_room_temperature
  sensor_temperatura_2: sensor.bedroom_temperature

  sensor_umidita_1: sensor.living_room_humidity
  sensor_umidita_2: sensor.bedroom_humidity
  sensor_pressione: sensor.home_pressure

  sensor_consumo: sensor.air_conditioner_power
  switch_toggle: switch.air_conditioner_ir_toggle

  retry_max_attempts: 3

  setpoint_default: 24.0
  setpoint_min: 16.0
  setpoint_max: 30.0
  isteresi: 0.5

  device_name: "IR Thermostat"
  device_id: "ir_thermostat"
```

### 4. Calibrate before use

The current code uses these fixed power thresholds:

| Threshold | Current value | Meaning |
|---|---:|---|
| IR feedback | `50 W` | Minimum reading used to confirm an on command. |
| Operating state | `200 W` | Reading used to consider the compressor active. |

Verify that these values match the real consumption profile of your appliance before enabling automatic control.

### 5. Restart and test

Restart AppDaemon and check its logs. Test with the appliance under supervision:

1. Send one on command.
2. Confirm that the power sensor crosses the feedback threshold.
3. Send one off command.
4. Confirm that consumption falls below the operating threshold.
5. Verify MQTT state and manual-operation detection.
6. Only then enable thermostat automation.

---

## MQTT Interface

The `device_id` determines the base application topic:

```text
appdaemon/<device_id>
```

| Purpose | Topic |
|---|---|
| Climate Discovery | `homeassistant/climate/<device_id>/config` |
| Climate state | `appdaemon/<device_id>/state` |
| Mode command | `appdaemon/<device_id>/cmd/mode` |
| Setpoint command | `appdaemon/<device_id>/cmd/setpoint` |
| Preset command | `appdaemon/<device_id>/cmd/preset` |
| Diagnostic sensor Discovery | `homeassistant/sensor/<device_id>_stato/config` |
| Diagnostic sensor state | `appdaemon/<device_id>/sensor_stato` |

Climate state example:

```json
{
  "mode": "cool",
  "action": "cooling",
  "setpoint": 24.0,
  "preset": "home",
  "current_temperature": 25.3,
  "source": "app"
}
```

Internal diagnostic state values remain in Italian for compatibility with the current implementation.

---

## Presets

The code currently provides four presets:

| Preset | Cooling | Heating |
|---|---:|---:|
| `home` | 26.0 °C | 22.0 °C |
| `away` | 28.0 °C | 17.0 °C |
| `sleep` | 26.5 °C | 18.0 °C |
| `comfort` | 24.0 °C | 21.0 °C |

Preset values are currently defined in the Python file rather than YAML.

---

## Planned Evolution

The next functional update will merge the two versions currently used in separate installations into one configuration-driven application.

Planned changes:

- Support both installations with a dedicated power sensor and installations without one.
- Add an automatic mode that selects power-feedback or stateless behaviour from the available YAML configuration.
- Keep power-based verification, retries and manual-operation detection when a consumption sensor is available.
- Provide an explicit unverified stateless mode when no power sensor exists.
- Read thresholds, timeouts, retry behaviour, notification service, MQTT settings and presets from YAML instead of fixed values in Python.
- Validate entities and configuration at startup with clear diagnostic messages.
- Handle unavailable sensors explicitly instead of silently treating them as zero.
- Preserve compatibility with current MQTT entities or provide a documented migration path.
- Add tests for both operating modes before changing the maturity status.

> [!IMPORTANT]
> Stateless mode cannot confirm whether an IR command reached the appliance and cannot detect operation from the original remote control. The diagnostic state must clearly expose this reduced level of confidence.

---

## Known Limitations

- There is no automated test suite or compatibility matrix.
- The application state is held in memory and resets when AppDaemon restarts.
- The `50 W` feedback threshold, `200 W` operating threshold and `35 s` feedback timeout are currently fixed in code.
- `notification_service`, `retry_timeout`, `retry_delay`, `power_threshold_off` and `mqtt_prefix` from the original YAML are not fully used by the current implementation.
- Failure notifications currently call `notify/my_phone` directly.
- Several broad exception handlers suppress diagnostic details.
- Invalid or unavailable power readings may be treated as zero in some paths.
- The application cannot determine the exact IR mode selected with an external remote; it infers heating or cooling from perceived temperature.
- Filenames, class names and diagnostic state values still use the original Italian naming.

These limitations are why the project is not currently recommended for production use.

---

## Troubleshooting

<details>
<summary><strong>No MQTT climate entity appears</strong></summary>

Confirm the MQTT plugin namespace, broker credentials, subscribed topics and Home Assistant MQTT integration. Check the AppDaemon log for initialization errors.

</details>

<details>
<summary><strong>The IR command is retried even though the appliance started</strong></summary>

Inspect the power graph. The appliance must exceed `50 W` before the fixed 35-second verification runs.

</details>

<details>
<summary><strong>The thermostat detects a false manual start</strong></summary>

The current manual-operation threshold is `200 W`. Ensure the selected sensor measures only the controlled appliance.

</details>

<details>
<summary><strong>Notifications are not delivered</strong></summary>

The current implementation calls `notify/my_phone` directly. Change that service in the Python file until notification configuration is made fully dynamic.

</details>

---

## License

Released under the [MIT License](LICENSE).

---

<div align="center">

This project is part of the **iSSU Open Homelab ecosystem**.

<a href="https://github.com/issu-lab/Open-Homelab">
  <img src="assets/issu-open-homelab-badge.png"
       alt="Explore iSSU Open Homelab"
       width="480">
</a>

</div>
