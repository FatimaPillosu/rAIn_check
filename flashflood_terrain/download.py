"""Download the Copernicus GLO-30 tiles intersecting Italy. Usage: download.py <ne_dir> <dem_dir>"""
import sys, os, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
import shapefile
from matplotlib.path import Path
import numpy as np

def italy_rings(ne_dir):
    r = shapefile.Reader(os.path.join(ne_dir, "ne_10m_admin_0_countries.shp"))
    i = [f[0] for f in r.fields[1:]].index("ADM0_A3")
    shp = next(sr.shape for sr in r.iterShapeRecords() if sr.record[i] == "ITA")
    parts = list(shp.parts) + [len(shp.points)]
    return [np.array(shp.points[a:b]) for a, b in zip(parts[:-1], parts[1:])]

def tiles(rings):
    out = []
    g = np.linspace(0, 1, 201)
    for lat in range(35, 48):
        for lon in range(6, 19):
            xx, yy = np.meshgrid(lon + g, lat + g)
            p = np.c_[xx.ravel(), yy.ravel()]
            if any(Path(r).contains_points(p).any() for r in rings):
                out.append((lat, lon))
    return out

def name(lat, lon):
    return f"Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM"

def fetch(t, dem_dir):
    n = name(*t); dst = os.path.join(dem_dir, n + ".tif")
    if os.path.exists(dst): return "ok"
    try:
        urllib.request.urlretrieve(f"https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif", dst + ".part")
    except urllib.error.HTTPError as e:
        return f"{n}: {e.code}"
    os.replace(dst + ".part", dst); return "ok"

if __name__ == "__main__":
    ne_dir, dem_dir = sys.argv[1:]
    t = tiles(italy_rings(ne_dir))
    with ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda x: fetch(x, dem_dir), t))
    print(len(t), "tiles;", [r for r in res if r != "ok"])
