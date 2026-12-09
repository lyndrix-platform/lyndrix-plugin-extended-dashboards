"""Plausible invented states, by entity id, for the demo connector.

Nothing here talks to anything: ``initial_state`` derives a state from the
entity id alone, so the same id always starts the same way.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ..model.catalog import domain_of

# What a demo house-mode select offers; the example configuration uses these.
DEMO_OPTIONS = ("Tag", "Abend", "Nacht", "Schlafen")


def _seed(entity_id: str) -> int:
    return int.from_bytes(hashlib.sha256(entity_id.encode("utf-8")).digest()[:4], "big")


def _sensor(entity_id: str, seed: int) -> dict[str, Any]:
    name = entity_id.split(".", 1)[1]
    if re.search(r"cpu|core|package|disk|node|server|nas", name) and "temp" in name:
        return {"s": f"{34 + seed % 260 / 10:.1f}", "a": {"unit_of_measurement": "°C", "device_class": "temperature"}}
    if "temperature" in name:
        return {"s": f"{18 + seed % 50 / 10:.1f}", "a": {"unit_of_measurement": "°C", "device_class": "temperature"}}
    if "free" in name or "storage" in name:
        return {"s": f"{120 + seed % 900}", "a": {"unit_of_measurement": "GB", "device_class": "data_size"}}
    if "usage" in name or "load" in name:
        return {"s": str(5 + seed % 80), "a": {"unit_of_measurement": "%"}}
    if "humidity" in name:
        return {"s": str(40 + seed % 25), "a": {"unit_of_measurement": "%", "device_class": "humidity"}}
    if "price" in name:
        return {"s": f"{24 + seed % 120 / 10:.1f}", "a": {"unit_of_measurement": "ct/kWh"}}
    if "power" in name:
        return {"s": str(300 + seed % 900), "a": {"unit_of_measurement": "W", "device_class": "power"}}
    if "cost" in name:
        return {"s": f"{80 + seed % 900 / 10:.2f}", "a": {"unit_of_measurement": "€"}}
    if "energy" in name:
        return {"s": str(200 + seed % 400), "a": {"unit_of_measurement": "kWh", "device_class": "energy"}}
    if "waste" in name:
        return {"s": "Gelber Sack morgen", "a": {}}
    if "alarm" in name:
        return {"s": "06:15", "a": {}}
    return {"s": str(seed % 100), "a": {}}


def initial_state(entity_id: str, now: float) -> dict[str, Any]:
    """A deterministic invented state in Home Assistant's compressed form."""
    domain = domain_of(entity_id)
    seed = _seed(entity_id)
    on = seed % 3 == 0
    state: dict[str, Any]
    if domain == "light":
        # Every other lamp can show colours as well, like a mixed real house.
        modes = ["color_temp", "hs"] if seed % 2 == 0 else ["color_temp"]
        state = {"s": "on" if on else "off", "a": {"supported_color_modes": modes}}
        if on:
            state["a"].update(brightness=60 + seed % 190, color_temp_kelvin=2700, color_mode="color_temp")
    elif domain in ("switch", "input_boolean", "fan"):
        # A light automation is on unless someone switched it off.
        state = {"s": "on" if on or "auto" in entity_id else "off", "a": {}}
    elif domain == "cover":
        position = (seed % 5) * 25
        state = {"s": "closed" if position == 0 else "open", "a": {"current_position": position}}
    elif domain == "sensor":
        state = _sensor(entity_id, seed)
    elif domain == "binary_sensor":
        name = entity_id.split(".", 1)[1]
        quiet = next((c for c in ("smoke", "problem", "fault", "battery", "end_of_life") if c in name), None)
        if "healthy" in name or "online" in name:
            state = {"s": "on", "a": {"device_class": "connectivity"} if "online" in name else {}}
        elif quiet:
            # A demo house is not on fire: alarms and faults start quiet.
            state = {"s": "off", "a": {"device_class": "smoke" if quiet == "smoke" else "problem"}}
        else:
            device_class = next((c for c in ("window", "door", "motion") if c in name), "occupancy")
            state = {"s": "on" if seed % 4 == 0 else "off", "a": {"device_class": device_class}}
    elif domain in ("input_select", "select"):
        state = {"s": DEMO_OPTIONS[0], "a": {"options": list(DEMO_OPTIONS)}}
    elif domain == "climate":
        current = 18 + seed % 50 / 10
        state = {
            "s": "heat",
            "a": {
                "current_temperature": current,
                "temperature": 21.0,
                "hvac_action": "heating" if current < 21 else "idle",
                "min_temp": 7,
                "max_temp": 30,
                "target_temp_step": 0.5,
            },
        }
    elif domain == "weather":
        state = {"s": "cloudy", "a": {"temperature": 3, "temperature_unit": "°C", "humidity": 81}}
    elif domain in ("person", "device_tracker"):
        state = {"s": "home" if seed % 3 else "not_home", "a": {}}
    elif domain == "alarm_control_panel":
        state = {"s": "disarmed", "a": {}}
    elif domain == "media_player":
        state = {"s": "playing", "a": {"media_title": "Jazz am Abend", "media_artist": "Radio", "volume_level": 0.3}}
    elif domain == "vacuum":
        state = {"s": "docked", "a": {"battery_level": 100, "status": "Docked"}}
    else:
        state = {"s": "unknown", "a": {}}
    state["lc"] = now - seed % 3600
    return state
