"""Local, persistent sensor locations. Coordinates are operator supplied."""

import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_S1 = (45.746251, 21.228425)
ID_PATTERN = re.compile(r"S[1-9][0-9]{0,2}\Z")


class SensorRegistry:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid sensor registry")
            self.sensors = data
        else:
            self.sensors = {}
            self.set("S1", *DEFAULT_S1, source="legacy_operator_location")

    def get(self, sensor_id):
        with self.lock:
            item = self.sensors.get(sensor_id)
            return dict(item) if item else None

    def all(self):
        with self.lock:
            return {key: dict(value) for key, value in self.sensors.items()}

    def set(self, sensor_id, latitude, longitude, source="phone_operator_entry"):
        if not ID_PATTERN.fullmatch(sensor_id):
            raise ValueError("Sensor ID must look like S1 or S2")
        try:
            latitude, longitude = float(latitude), float(longitude)
        except (TypeError, ValueError) as exc:
            raise ValueError("Enter numeric latitude and longitude") from exc
        if not (math.isfinite(latitude) and math.isfinite(longitude)
                and -90 <= latitude <= 90 and -180 <= longitude <= 180
                and (latitude != 0 or longitude != 0)):
            raise ValueError("Coordinates are outside the valid range")
        with self.lock:
            if sensor_id not in self.sensors and len(self.sensors) >= 32:
                raise ValueError("Sensor limit reached")
            item = {
                "latitude": latitude, "longitude": longitude,
                "source": source,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "verified_on_site": False,
            }
            new_sensors = {**self.sensors, sensor_id: item}
            self._save(new_sensors)
            self.sensors = new_sensors
            return dict(item)

    def delete(self, sensor_id):
        if sensor_id == "S1":
            raise ValueError("S1 is required by the current flight application")
        with self.lock:
            if sensor_id not in self.sensors:
                raise KeyError(sensor_id)
            new_sensors = dict(self.sensors)
            del new_sensors[sensor_id]
            self._save(new_sensors)
            self.sensors = new_sensors

    def _save(self, sensors):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        try:
            temp.write_text(json.dumps(sensors, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)
