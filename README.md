# 🌡️ Termostato Casa — Controllo Stateless con Feedback IR

![Home Assistant](https://img.shields.io/badge/Home%20Assistant-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)
![AppDaemon](https://img.shields.io/badge/AppDaemon-4.0+-00B4D8?style=for-the-badge&logo=python&logoColor=white)
![MQTT](https://img.shields.io/badge/MQTT-3.1.1-660099?style=for-the-badge&logo=eclipsemosquitto&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Broadlink](https://img.shields.io/badge/Broadlink%20IR-Stateless-FF6B6B?style=for-the-badge)

> Sistema avanzato di controllo climatico multimodale con **feedback IR via consumo elettrico**, **rilevamento manuale di accensione esterna**, e **retry logic** per garantire affidabilità con climatizzatori IR stateless (Broadlink).

---

## 🎯 Il Problema

I climatizzatori controllati via IR (Broadlink) sono **stateless**: lo switch HA non sa se il comando è arrivato davvero, il climatizzatore potrebbe già essere acceso/spento, o il segnale potrebbe essere stato perso.

Inoltre, in una casa condivisa, qualcuno potrebbe accendere il climatizzatore manualmente: il termostato deve **rilevarlo automaticamente** dai watt consumati, non rimanere fuori sync.

**Termostato Casa** risolve questo:
- 📊 **Feedback reale** via sensore PZEM (consumo elettrico)
- 🔄 **Retry logic** con controllo watt per verificare l'effettivo esito del comando
- 👁️ **Rilevamento manuale** di accensione/spegnimento esterno
- 🌡️ **Media sensori temperatura** per letture stabili
- 📡 **Tracciamento sorgente** (app vs manual vs unknown)
- ⚠️ **Stato errore IR** con notifiche e persistenza fino a comando esplicito

---

## ✨ Funzionalità

- 🔌 **Feedback IR via consumo** (PZEM power sensor)
- ♻️ **Retry logic** con timeout ottimizzato (35s default)
- 👁️ **Rilevamento automatico manuale** (>200W = acceso, <50W = compressore fermo)
- 📏 **Media sensori temperatura** (2+ Netatmo per stabilità)
- 🌡️ **Heat Index Steadman** + isteresi termica
- 🎚️ **Preset setpoint** (home, away, sleep, comfort)
- 📝 **Sensor stato aggiuntivo** con `stato_comando` + sorgente
- 📡 **MQTT Discovery** (climate entity + sensor stato)
- 🔄 **Tracciamento comandi** (source: app/manual/unknown)
- ⚠️ **Persistenza errore IR** fino a comando esplicito
- ⚙️ **100% configurabile** da YAML

---

## 🏗️ Architettura

Sistema a **3 strati** con feedback control loop:

```
📱 Input                    🧠 Logica                      ⚡ Output
├─ MQTT Comandi          ├─ State machine clima       ├─ Broadlink IR
├─ Sensori clima         ├─ Feedback IR via watt      ├─ Notifiche
└─ Sensore PZEM          ├─ Retry logic + timeout     └─ MQTT stato
                         └─ Rilevamento manuale
```

### Flusso di Comando Stateless

```
Comando MQTT (mode/setpoint/preset)
    ↓
🔒 Azzera ir_failed, imposta source="app"
    ↓
⚡ invia_comando_stateless() → accoda pending_command
    ↓
🔄 _esegui_impulso() → toggle switch Broadlink (2s)
    ↓
⏱️ verifica_feedback() dopo 35s → legge watt
    ↓
    ┌─────────────────┐
    │ Feedback OK?    │
    └────┬────────────┘
    ├─YES: pending_command=None
    └─NO: retry_count++
        ├─ < max(3): ri-esegui_impulso()
        └─ = max(3): ir_failed=True, notifica, reset mode="off"
```

### State Machine Clima

```
    ┌─────────────────────────┐
    │  OFF                    │
    │ (stato_comando=Spento)  │
    └──────────┬──────────────┘
               │ cmd: cool/heat
               │ (pending_command="on")
               ↓
    ┌─────────────────────────┐
    │  COOL / HEAT            │
    │ (in attivazione)        │
    └──────────┬──────────────┘
               │ feedback: watt > p_operative (200W)
               ↓
    ┌──────────────────────────────┐
    │  COOLING / HEATING           │
    │  (stato_comando=Raffr./Risch.)│
    └──────────┬───────────────────┘
               │ T ≤ (setpoint - isteresi)
               │ (pending_command="off")
               ↓
    ┌─────────────────────────┐
    │  IDLE                   │
    │ (stato_comando=In pausa)│
    └─────────────────────────┘
```

### Rilevamento Manuale

```
Cambio sensore PZEM
    ↓
check_status_and_manual() ogni 120s
    ↓
    ┌──────────────────────┐
    │ watt > 200W          │ Rilevato accensione esterna
    │ mode = "off"         │
    └────────┬─────────────┘
             │ last_source="manual"
             │ ir_failed=False
             ↓
          mode="cool"|"heat"
        (scelto da T_percepita)
```

---

## 📊 Controllo Feedback IR

### Soglie di Potenza

| **Soglia** | **Valore** | **Significato** |
|-----------|-----------|-----------------|
| `p_feedback_ir` | 50W | Soglia IR arrivato (impulso passato) |
| `p_operative` | 200W | Compressore acceso e in funzione |
| `p_full_load` | 1500W | Pieno regime (configurabile) |

### Ciclo di Verifica

```
verifica_feedback() @ retry_timeout (35s)
    ↓
watt = leggi sensore PZEM
    ↓
pending_command == "on":
  ✓ watt >= 50W   → successo, pending_command=None
  ✗ watt < 50W    → retry
  
pending_command == "off":
  ✓ watt < 200W   → successo, pending_command=None
  ✗ watt >= 200W  → retry
    ↓
retry_count < max_attempts(3):
  retry_count++
  _esegui_impulso() (invia di nuovo)
    ↓
retry_count >= max_attempts(3):
  ir_failed=True
  stato_comando="Errore comando"
  notifica push al telefono
  reset mode="off" (coerente con feedback)
```

### Timeout Ottimizzato

- **35 secondi**: tempo massimo per rilevare il superamento dei 50W
- **5 secondi**: pausa tra un tentativo e l'altro (`retry_delay`)
- **Max 3 tentativi**: evita loop infiniti

> **Nota**: 35s è stato scelto analizzando il grafico di consumo reale del climatizzatore — tempo necessario affinché il segnale IR attivi il compressore e raggiunga feedback misurabile.

---

## 🌡️ Sensori e Medie

### Temperatura

```python
temps = [float(self.get_state(s)) for s in self.sensors_temp 
         if self.get_state(s) not in [None, "unknown", "unavailable"]]
T = sum(temps) / len(temps) if temps else 20.0
```

**Estrategia**: media aritmetica di sensori multipli (es. Netatmo salone + camera).
- Riduce rumore singolo sensore
- Fallback a 20°C se tutti unavailable
- Ricerca primo sensore umidità disponibile (fallback 50%)

### Heat Index Steadman

Identico alla versione base: formula 9 termini applicata se T ≥ 27°C **AND** RH ≥ 40%.

---

## 📡 MQTT Topics & Discovery

### Topics

| **Tipo** | **Topic** | **Direzione** |
|----------|-----------|---------------|
| **Discovery (Climate)** | `homeassistant/climate/termostato_casa/config` | OUT |
| **State (Climate)** | `appdaemon/termostato_casa/state` | OUT |
| **Cmd Mode** | `appdaemon/termostato_casa/cmd/mode` | IN |
| **Cmd Setpoint** | `appdaemon/termostato_casa/cmd/setpoint` | IN |
| **Cmd Preset** | `appdaemon/termostato_casa/cmd/preset` | IN |
| **Discovery (Sensor)** | `homeassistant/sensor/termostato_casa_stato/config` | OUT |
| **State (Sensor)** | `appdaemon/termostato_casa/sensor_stato` | OUT |

### Climate State Payload

```json
{
  "mode": "cool|heat|off",
  "action": "cooling|heating|idle|off",
  "setpoint": 26.0,
  "preset": "home|away|sleep|comfort|none",
  "current_temperature": 25.3,
  "source": "app|manual|unknown"
}
```

### Sensor Stato Payload

```json
{
  "stato": "Spento|In attivazione|Raffrescamento|Riscaldamento|In pausa|In spegnimento|Errore comando",
  "sorgente": "app|manual|unknown"
}
```

**Nota**: `stato_comando` è **testuale** e segue il ciclo di vita del comando (In attivazione → Raffrescamento → In pausa → In spegnimento → Spento).

---

## 🔧 Logica di Sorgente e Errore IR

### Tracciamento Sorgente

```python
self.last_source = "unknown"  # default

# App: qualsiasi comando MQTT
mqtt_handler() → self.last_source = "app"

# Manual: rilevamento watt
check_status_and_manual() → self.last_source = "manual"
```

### Gestione Errore IR

```python
self.ir_failed = False

# Azzera al comando esplicito MQTT
mqtt_handler() → self.ir_failed = False

# Persiste dopo retry esauriti
verifica_feedback() → if retry_count >= max:
                       self.ir_failed = True
                       self.stato_comando = "Errore comando"
                       self.mode = "off"
                       notifica()

# Blocca check_status_and_manual finché non resettato
check_status_and_manual() → if self.ir_failed: return
```

**Comportamento**: dopo un fallimento IR, il sistema rimane inerte e attende un comando esplicito, evitando retry continui.

---

## 🔀 State Management Avanzato

### Stato Interno

```python
self.pending_command       # "on"|"off"|None (durante trasmissione)
self.retry_count           # counter per retry logic
self.ir_failed             # True se retry esauriti
self.last_source           # "app"|"manual"|"unknown"
self.stato_comando         # testuale (Spento, In attivazione, Raffrescamento, ecc.)
self._last_snapshot        # per evitare publish MQTT ridondanti
```

### Transizioni Critiche

- **Comando esplicito MQTT**: azzera `ir_failed`, imposta `source="app"`, accoda comando
- **Retry esaurito**: imposta `ir_failed=True`, reset `mode="off"`, notifica
- **Rilevamento manuale** (watt > 200): disattivato se `ir_failed=True` (evita interferenza)
- **Cambio sensore**: rivaluta termostato solo se `pending_command=None`

---

## 🚨 Edge Cases

| **Scenario** | **Comportamento** |
|-------------|-------------------|
| PZEM sensore unavailable | Fallback a 0W, assume climatizzatore spento |
| Tutti sensori temp unavailable | Fallback a 20°C (non fa nulla) |
| Comando IR fallisce 3 volte | `ir_failed=True`, notifica, rimane inerte |
| Accensione manuale rilevata | Cambia mode auto (cool se T>22.5, heat se T<21.5) |
| Spegnimento manuale durante pending | Prossimo feedback troverà watt basso, reset stato |
| Comando app durante ir_failed | Azzera `ir_failed`, permette nuovo tentativo |
| Sensore cambia durante pending | Ignora valutazione termostat, attende feedback IR |
| Isteresi = 0 | Oscillazione potenziale (sconsigliato) |

---

## 📊 Namespace MQTT

```python
self.ns = "appdaemon"
```

- **Discovery** (`homeassistant/`): registra entità in HA
- **Comandi/Stato** (`appdaemon/`): namespace AppDaemon
- **Listener**: su tutti i topic `appdaemon/termostato_casa/*`

---

## 📝 Note Implementative

✅ **Feedback reale via consumo** — no blind switch commands  
✅ **Retry logic con timeout ottimizzato** — 35s empiricamente scelto  
✅ **Media sensori temperatura** — robustezza multi-sensore  
✅ **Rilevamento manuale** — sync automatica accensione esterna  
✅ **Tracciamento sorgente** — debug e audit trail  
✅ **Persistenza errore IR** — evita retry loop infinito  
✅ **Deduplicazione MQTT** (`_last_snapshot`) — reduce noise  
✅ **Sensor stato aggiuntivo** — diagnostic visibile in HA  
✅ **Fallback sensori** (50% RH, 20°C, 1013.25 hPa, 0W) — robustness  

---

## 🛠️ Tecnologie Utilizzate

| Tecnologia | Ruolo |
|------------|-------|
| [AppDaemon](https://appdaemon.readthedocs.io/) | Runtime Python per automazioni HA |
| [Broadlink IR](https://www.broadlink.com.cn/) | Switch stateless per climatizzatore IR |
| [PZEM-004T v3](https://github.com/ntfshard/Sonoff-Tasmota/wiki/PZEM-004T-v3) | Sensore consumo elettrico (feedback IR) |
| [Netatmo](https://www.netatmo.com/) | Sensori temperatura/umidità/pressione |
| [MQTT](https://mqtt.org/) | Comunicazione stato e comandi |
| [MQTT Discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery) | Creazione automatica entità in HA |
| [PyYAML](https://pyyaml.org/) | Parsing configurazione |
| [Python 3.9+](https://www.python.org/) | Linguaggio di implementazione |

---

## 🔗 Integration Points

### Home Assistant Climate Entity
Auto-registrata via MQTT discovery → `climate.termostato_casa`

### Sensor Stato Diagnostico
Auto-registrato → `sensor.termostato_casa_stato` (testuale con attributo sorgente)

### Comandi HA
- **Card clima nativa** → pubblica su `cmd/mode`, `cmd/setpoint`
- **Automazioni** → pubblicano su `cmd/preset`
- **Notifiche**: integrazione `notify.my_phone` (configurabile)

### Sensori Input
- `sensor.netatmo_casa_salone_temperature` (T1)
- `sensor.netatmo_casa_salone_camera_temperature` (T2, media)
- `sensor.netatmo_casa_salone_humidity` (RH)
- `sensor.netatmo_casa_salone_pressure` (P)
- `sensor.pzem04_pzem_004t_v3_power` (Watt — **feedback IR**)

### Switch Output
- `switch.climatizzatore` (Broadlink, impulso IR)

---

## 🎛️ Configurazione (termostato_casa.yaml)

```yaml
termostato_casa:
  module: termostato_casa
  class: Termostato
  
  # Sensori temperatura (media)
  sensor_temperatura_1: sensor.netatmo_casa_salone_temperature
  sensor_temperatura_2: sensor.netatmo_casa_salone_camera_temperature
  
  # Sensori umidità (first available)
  sensor_umidita_1: sensor.netatmo_casa_salone_humidity
  sensor_umidita_2: sensor.netatmo_casa_salone_camera_humidity
  
  # Sensore pressione
  sensor_pressione: sensor.netatmo_casa_salone_pressure
  
  # Sensore consumo PZEM (FONDAMENTALE per feedback IR)
  sensor_consumo: sensor.pzem04_pzem_004t_v3_power
  
  # Switch Broadlink stateless
  switch_toggle: switch.climatizzatore
  
  # Soglie consumo
  power_threshold_on: 1500    # >1500W = pieno regime
  power_threshold_off: 200    # <200W = compressore fermo
  
  # Parametri retry IR
  retry_timeout: 35           # secondi per feedback
  retry_max_attempts: 3       # max tentativi
  retry_delay: 5              # pausa tra tentativi
  
  # Notifiche
  notification_service: "notify.my_phone"
  
  # Termostato
  setpoint_default: 24.0
  setpoint_min: 16.0
  setpoint_max: 30.0
  isteresi: 0.5
  
  # Device
  device_name: "Termostato Casa"
  device_id: "termostato_casa"
  mqtt_prefix: "homeassistant"
```

---

## 📋 Flow Diagramma: Comando → Feedback → Stato

```
[Comando MQTT] (mode/setpoint/preset)
    ↓
[mqtt_handler]
  ir_failed = False
  last_source = "app"
    ↓
[invia_comando_stateless("on"|"off")]
  pending_command = target
  stato_comando = "In attivazione"|"In spegnimento"
    ↓
[_esegui_impulso]
  call_service switch/turn_on (Broadlink)
    ↓
[_reset_switch_logic @ 2s]
  call_service switch/turn_off
    ↓
[verifica_feedback @ 35s]
  watt = read PZEM
    ├─ SUCCESS: pending_command = None
    └─ FAIL:
        retry_count++
        ├─ < 3: _esegui_impulso() (retry)
        └─ >= 3:
            ir_failed = True
            stato_comando = "Errore comando"
            mode = "off"
            notifica()
            ↓
[pubblica_stato]
  MQTT climate state +
  MQTT sensor stato
    ↓
[HA aggiorna card]
```

