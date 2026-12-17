"""Reproduce the published aggregate CSV and camera/weather extracts.
Usage: python reproduce.py /path/to/environment.sqlite3
The source is opened read-only. Exports omit locations and network data.
"""
import csv
import hashlib
import sqlite3
import sys
from pathlib import Path

source = Path(sys.argv[1]).resolve()
expected = "90483202fbb56b81373cdd23f452d5742d188c16dbdfbd2067525c1a503a5100"
digest = hashlib.sha256(source.read_bytes()).hexdigest()
if digest != expected:
    raise SystemExit("Source SHA-256 differs from audited snapshot.")
db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
start = "2026-12-16T06:30:07.152635+00:00"
end = "2026-12-16T12:22:17.635936+00:00"
operation = "6ebef216c66d4c0288da47fb89c6fcdb"
out = Path("reproduced-evidence")
out.mkdir(exist_ok=True)

def export(name, headers, rows):
    with (out / name).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)

rows = db.execute(
    "SELECT kind, COUNT(*) FROM app_events WHERE stamp BETWEEN ? AND ? GROUP BY kind ORDER BY COUNT(*) DESC, kind",
    (start, end)).fetchall()
assert sum(count for _, count in rows) == 286
export("event_counts.csv", ["kind", "count"], rows)
rows = db.execute("""
SELECT i.path, i.observation_id, i.digest
FROM camera_psram_imports i JOIN observation_context c ON c.id=i.observation_id
WHERE c.operation_id=? ORDER BY i.path
""", (operation,)).fetchall()
assert len(rows) == 12
export("camera_manifest.csv", ["filename", "observation_id", "recorded_sha256"],
       [(p.replace(chr(92), "/").split("/")[-1], oid, digest) for p, oid, digest in rows])
fields = ["observed_utc", "retrieved_utc", "temperature_c", "humidity_pct",
          "wind_kmh", "gusts_kmh", "precipitation_mm", "source"]
rows = db.execute("SELECT " + ", ".join(fields) +
                  " FROM weather_observations WHERE retrieved_utc BETWEEN ? AND ? ORDER BY retrieved_utc",
                  (start, end)).fetchall()
assert len(rows) == 4
export("weather_observations.csv", fields, rows)
print("Reproduced 286 app events, 12 camera registrations and 4 weather observations.")
db.close()
