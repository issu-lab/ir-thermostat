import appdaemon.plugins.hass.hassapi as hass
import json
import math
from datetime import datetime

class Termostato(hass.Hass):

    def initialize(self):
        """Inizializzazione Serramanna - Namespace: APPDAEMON"""

        # --- Parametri da YAML ---
        self.ns = "appdaemon"
        self.device_id = self.args.get("device_id", "termostato_casa")
        self.device_name = self.args.get("device_name", "Termostato Casa")
        
        # Topic MQTT
        self.topic_base = f"appdaemon/{self.device_id}"
        self.topic_state = f"{self.topic_base}/state"
        self.topic_config = f"homeassistant/climate/{self.device_id}/config"
        self.topic_sensor_config = f"homeassistant/sensor/{self.device_id}_stato/config"
        self.topic_sensor_state = f"{self.topic_base}/sensor_stato"

        # Sensori e Switch
        self.sensors_temp = [self.args.get("sensor_temperatura_1"), self.args.get("sensor_temperatura_2")]
        self.sensors_humidity = [self.args.get("sensor_umidita_1"), self.args.get("sensor_umidita_2")]
        self.sensor_pressure = self.args.get("sensor_pressione")
        self.sensor_power = self.args.get("sensor_consumo")
        self.switch_toggle = self.args.get("switch_toggle")

        # Soglie Consumo
        self.p_feedback_ir = 50.0   
        self.p_operative = 200.0    
        self.p_full_load = float(self.args.get("power_threshold_on", 1500))

        # Parametri operativi
        self.retry_timeout = 35     
        self.retry_max_attempts = int(self.args.get("retry_max_attempts", 3))
        
        # Preset
        self.preset_cool = {"home": 26.0, "away": 28.0, "sleep": 26.5, "comfort": 24.0}
        self.preset_heat = {"home": 22.0, "away": 17.0, "sleep": 18.0, "comfort": 21.0}

        # Stato Interno
        self.setpoint = float(self.args.get("setpoint_default", 22.0))
        self.setpoint_min = float(self.args.get("setpoint_min", 16.0))
        self.setpoint_max = float(self.args.get("setpoint_max", 30.0))
        self.isteresi = float(self.args.get("isteresi", 0.5))
        self.mode = "off"
        self.action = "off"
        self.preset = "none"
        self.temp_percepita = 22.0
        self.pending_command = None
        self.retry_count = 0

        # Tracciamento sorgente e stato comando
        self.last_source = "unknown"
        self.stato_comando = "Spento"       # valore pubblicato su sensor_stato
        self.ir_failed = False              # True dopo retry esauriti, reset al prossimo comando
        self._last_snapshot = {}            # per evitare publish inutili

        # --- Listener MQTT (Namespace APPDAEMON) ---
        self.listen_event(self.mqtt_handler, "MQTT_MESSAGE", namespace=self.ns)
        
        for s in self.sensors_temp: self.listen_state(self.on_sensor_change, s)
        for s in self.sensors_humidity: self.listen_state(self.on_sensor_change, s)
        self.listen_state(self.on_sensor_change, self.sensor_pressure)
        self.listen_state(self.on_power_change, self.sensor_power)

        self.run_every(self.check_status_and_manual, "now+120", 120)
        self.run_in(self.pubblica_discovery, 2)
        self.run_in(self.aggiorna_sistema, 5)

        self.log(f"✅ [{self.device_name}] Serramanna pronto su namespace '{self.ns}'")

    def mqtt_handler(self, event_name, data, kwargs):
        topic = data.get("topic", "")
        if not topic.startswith(self.topic_base): return

        try:
            payload = data.get("payload", "").lower().strip()
            # Ogni comando MQTT esplicito azzera lo stato di errore IR e imposta sorgente
            self.ir_failed = False
            self.last_source = "app"
            if "/cmd/mode" in topic: self.cambia_modalita(payload)
            elif "/cmd/setpoint" in topic: self.on_cmd_setpoint(payload)
            elif "/cmd/preset" in topic: self.on_cmd_preset(payload)
        except Exception as e:
            self.log(f"⚠️ Errore MQTT: {e}", level="DEBUG")

    def check_status_and_manual(self, kwargs):
        try:
            watt = float(self.get_state(self.sensor_power))
            if self.pending_command: return
            if self.ir_failed: return  # non interferire dopo un fallimento IR, aspetta comando esplicito

            if watt > self.p_operative and self.mode == "off":
                nuova_modalita = "cool"
                if self.temp_percepita > 22.5: nuova_modalita = "cool"
                elif self.temp_percepita < 21.5: nuova_modalita = "heat"
                
                self.log(f"💡 [MANUAL] Accensione: {watt}W | T:{self.temp_percepita}°C -> {nuova_modalita}")
                self.last_source = "manual"
                self.ir_failed = False
                self.mode = nuova_modalita
                self.aggiorna_sistema({})
                
            elif watt < self.p_feedback_ir and self.mode != "off":
                self.log(f"🌑 [MANUAL] Spegnimento rilevato.")
                self.last_source = "manual"
                self.ir_failed = False
                self.mode = "off"
                self.aggiorna_sistema({})
        except: pass

    def invia_comando_stateless(self, target):
        self.pending_command = target
        self.retry_count = 0
        # Pubblica subito lo stato intermedio
        self.stato_comando = "In attivazione" if target == "on" else "In spegnimento"
        self.pubblica_stato()
        self._esegui_impulso()

    def _esegui_impulso(self):
        self.call_service("switch/turn_on", entity_id=self.switch_toggle)
        self.run_in(self._reset_switch_logic, 2)
        self.run_in(self.verifica_feedback, self.retry_timeout)

    def _reset_switch_logic(self, kwargs):
        self.call_service("switch/turn_off", entity_id=self.switch_toggle)

    def verifica_feedback(self, kwargs):
        if not self.pending_command: return
        try:
            watt = float(self.get_state(self.sensor_power))
            successo = (watt >= self.p_feedback_ir) if self.pending_command == "on" else (watt < self.p_operative)
            if successo:
                self.pending_command = None
            else:
                self.retry_count += 1
                if self.retry_count < self.retry_max_attempts:
                    self._esegui_impulso()
                else:
                    # Retry esauriti: reset stato coerente
                    self.pending_command = None
                    self.ir_failed = True
                    self.stato_comando = "Errore comando"
                    self.mode = "off"
                    self.call_service("notify/my_phone", title="Errore Clima", message="Comando IR fallito.")
                    self.aggiorna_sistema({})
        except: pass

    def aggiorna_sistema(self, kwargs=None):
        self.leggi_sensori()
        self.valuta_termostato()
        self.pubblica_stato()

    def leggi_sensori(self):
        temps = [float(self.get_state(s)) for s in self.sensors_temp if self.get_state(s) not in [None, "unknown", "unavailable"]]
        T = sum(temps) / len(temps) if temps else 20.0
        RH = 50.0
        for s in self.sensors_humidity:
            val = self.get_state(s)
            if val not in [None, "unknown", "unavailable"]:
                RH = float(val); break
        P = float(self.get_state(self.sensor_pressure) or 1013.25)
        delta_P = (1013.25 - P) * 0.005
        if T < 27 or RH < 40:
            self.temp_percepita = round(T + delta_P, 1)
        else:
            c = [-8.78469475556, 1.61139411, 2.33854883889, -0.14611605, -0.012308094, -0.0164248277778, 0.002211732, 0.00072546, -0.000003582]
            HI = (c[0] + c[1]*T + c[2]*RH + c[3]*T*RH + c[4]*T**2 + c[5]*RH**2 + c[6]*T**2*RH + c[7]*T*RH**2 + c[8]*T**2*RH**2)
            self.temp_percepita = round(HI + delta_P, 1)

    def valuta_termostato(self):
        if self.mode == "off":
            self.action = "off"
            # Non sovrascrivere "Errore comando" — persiste fino al prossimo comando
            if not self.ir_failed:
                self.stato_comando = "Spento"
            return
        watt = float(self.get_state(self.sensor_power) or 0)
        acceso = watt > self.p_operative
        if self.mode == "cool":
            if not acceso and self.temp_percepita > (self.setpoint + self.isteresi):
                if not self.pending_command: self.invia_comando_stateless("on")
                self.action = "cooling"
            elif acceso and self.temp_percepita <= (self.setpoint - self.isteresi):
                if not self.pending_command: self.invia_comando_stateless("off")
                self.action = "idle"
            else:
                self.action = "cooling" if acceso else "idle"
        elif self.mode == "heat":
            if not acceso and self.temp_percepita < (self.setpoint - self.isteresi):
                if not self.pending_command: self.invia_comando_stateless("on")
                self.action = "heating"
            elif acceso and self.temp_percepita >= (self.setpoint + self.isteresi):
                if not self.pending_command: self.invia_comando_stateless("off")
                self.action = "idle"
            else:
                self.action = "heating" if acceso else "idle"

        # Aggiorna stato_comando in base all'action corrente (solo se non in pending/errore)
        if not self.pending_command and not self.ir_failed:
            mappa = {"cooling": "Raffrescamento", "heating": "Riscaldamento", "idle": "In pausa", "off": "Spento"}
            self.stato_comando = mappa.get(self.action, self.stato_comando)

    def cambia_modalita(self, mode):
        if mode == "off" and self.mode != "off":
            self.mode = "off"
            self.invia_comando_stateless("off")
        elif mode in ["cool", "heat"] and self.mode == "off":
            self.mode = mode
            self.invia_comando_stateless("on")
        else:
            self.mode = mode
        self.aggiorna_sistema()

    def on_cmd_setpoint(self, val):
        self.setpoint = max(self.setpoint_min, min(self.setpoint_max, float(val)))
        self.preset = "none"
        self.aggiorna_sistema()

    def on_cmd_preset(self, p):
        if p in ["home", "away", "sleep", "comfort"]:
            self.preset = p
            if self.mode == "cool": self.setpoint = self.preset_cool[p]
            elif self.mode == "heat": self.setpoint = self.preset_heat[p]
        self.aggiorna_sistema()

    def on_sensor_change(self, entity, attribute, old, new, kwargs): self.aggiorna_sistema()
    def on_power_change(self, entity, attribute, old, new, kwargs): self.pubblica_stato()

    def pubblica_discovery(self, kwargs):
        # Discovery climate
        p = {
            "name": self.device_name, "unique_id": self.device_id,
            "modes": ["off", "cool", "heat"], 
            "mode_command_topic": f"{self.topic_base}/cmd/mode",
            "mode_state_topic": self.topic_state, "mode_state_template": "{{ value_json.mode }}",
            "temperature_command_topic": f"{self.topic_base}/cmd/setpoint", 
            "temperature_state_topic": self.topic_state, "temperature_state_template": "{{ value_json.setpoint }}",
            "current_temperature_topic": self.topic_state, "current_temperature_template": "{{ value_json.current_temperature }}",
            "action_topic": self.topic_state, "action_template": "{{ value_json.action }}",
            "preset_modes": ["home", "away", "sleep", "comfort"], 
            "preset_mode_command_topic": f"{self.topic_base}/cmd/preset",
            "preset_mode_state_topic": self.topic_state, "preset_mode_value_template": "{{ value_json.preset }}",
            "min_temp": self.setpoint_min, "max_temp": self.setpoint_max, "temp_step": 0.5,
            "device": {"identifiers": [self.device_id], "name": self.device_name, "manufacturer": "AppDaemon"}
        }
        self.call_service("mqtt/publish", topic=self.topic_config, payload=json.dumps(p), retain=True, namespace=self.ns)

        # Discovery sensore stato comando
        s = {
            "name": f"{self.device_name} Stato",
            "unique_id": f"{self.device_id}_stato",
            "state_topic": self.topic_sensor_state,
            "value_template": "{{ value_json.stato }}",
            "json_attributes_topic": self.topic_sensor_state,
            "json_attributes_template": "{{ {'sorgente': value_json.sorgente} | tojson }}",
            "device": {"identifiers": [self.device_id], "name": self.device_name, "manufacturer": "AppDaemon"}
        }
        self.call_service("mqtt/publish", topic=self.topic_sensor_config, payload=json.dumps(s), retain=True, namespace=self.ns)

    def pubblica_stato(self, kwargs=None):
        payload = {
            "mode": self.mode,
            "action": self.action,
            "setpoint": self.setpoint,
            "preset": self.preset,
            "current_temperature": self.temp_percepita,
            "source": self.last_source
        }
        # Pubblica solo se qualcosa è cambiato
        if payload != self._last_snapshot:
            self._last_snapshot = payload.copy()
            self.call_service("mqtt/publish", topic=self.topic_state, payload=json.dumps(payload), retain=True, namespace=self.ns)

        # Sensore stato — pubblica sempre (contiene stato_comando che può cambiare indipendentemente)
        sensor_payload = {"stato": self.stato_comando, "sorgente": self.last_source}
        self.call_service("mqtt/publish", topic=self.topic_sensor_state, payload=json.dumps(sensor_payload), retain=True, namespace=self.ns)
