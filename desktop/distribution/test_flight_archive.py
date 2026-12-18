"""Offline test of the strict parser against owner-supplied originals.
Usage: python test_flight_archive.py path/to/flight1.bin path/to/flight2.bin
No network or aircraft connection.
"""
import sys
from pathlib import Path
from flight_archive import analyse_bin
expected=[(115.042301,184.908897),(114.167815,185.800699)]
for file,(duration,distance) in zip(sys.argv[1:],expected):
    r=analyse_bin(Path(file).read_bytes())
    assert r['status']=='landed_disarmed',r
    assert abs(r['airborne_s']-duration)<.02,r
    assert abs(r['gps_distance_m']-distance)<.1,r
    assert len(r['route'])>500
    print(Path(file).name,r['airborne_s'],r['gps_distance_m'])
if len(sys.argv)!=3:raise SystemExit('Pass both original BIN files, in chronological order')
