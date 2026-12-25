"""座標 → 臺北市行政區（taipei_districts.geojson，內政部國土測繪中心）。不在臺北市回傳 None。"""
import json
from functools import lru_cache

from . import config


@lru_cache(maxsize=1)
def _polys():
    g = json.load(open(config.DISTRICTS_GEOJSON, encoding='utf-8'))
    out = []
    for f in g['features']:
        geom = f['geometry']
        rings = [geom['coordinates']] if geom['type'] == 'Polygon' else geom['coordinates']
        out.append((f['properties']['TOWNNAME'], rings))
    return out


def _in_ring(x, y, ring):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def district_of(lat: float, lon: float):
    for name, polys in _polys():
        for poly in polys:
            if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return name
    return None
