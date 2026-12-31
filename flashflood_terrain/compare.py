"""Compare GLO-30, FABDEM and TINITALY with the same slope and gorge rules.
Usage: compare.py <glo_dir> <fab_dir> <tin_dir> <osm_dir> <out_dir>"""
import sys, glob, csv, xml.etree.ElementTree as ET
import numpy as np, rasterio, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from rasterio.merge import merge
from rasterio.warp import transform, transform_bounds
from scipy.ndimage import maximum_filter
from sites import SITES

glo, fab, tin, osm, out = sys.argv[1:]
RIVER = {"Raganello": "Raganello", "Gorroppu": "Flumineddu", "Furlo": "Candigliano",
         "Celano": "Gole di Celano", "Alcantara": "Alcantara"}
STEEP, SEARCH, BUF = 30.0, 300.0, 60.0
DEMS = {"GLO-30": (glo, "EPSG:4326"), "FABDEM V1-2": (fab, "EPSG:4326"), "TINITALY 1.1": (tin, "EPSG:32632")}

def load(folder, crs, box):
    files = glob.glob(folder + "/**/*.tif", recursive=True)
    b = transform_bounds("EPSG:4326", crs, *box)
    pad = 400 if crs != "EPSG:4326" else 0.006
    b = (b[0]-pad, b[1]-pad, b[2]+pad, b[3]+pad)
    hit = []
    for f in files:
        with rasterio.open(f) as d:
            x = d.bounds
            if x.left < b[2] and x.right > b[0] and x.bottom < b[3] and x.top > b[1]:
                hit.append(f); res = d.res
    a, t = merge(hit, bounds=b, res=res, nodata=-9999, target_aligned_pixels=crs != "EPSG:4326")
    z = a[0].astype("float32")
    assert (z > -9000).all(), f"gap in {folder} {box}"
    return z, t

def analyse(z, dy, dx):
    gy, gx = np.gradient(z, dy, dx)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    def wall(sr, sc):
        best = np.zeros_like(z)
        for k in range(1, int(SEARCH // np.hypot(sr*dy, sc*dx)) + 1):
            np.maximum(best, np.roll(z, (-k*sr, -k*sc), (0, 1)) - z, out=best)
        return best
    H = np.zeros_like(z)    # height of the LOWER wall, best of four azimuths
    for sr, sc in [(0, 1), (1, 0), (1, 1), (1, -1)]:
        np.maximum(H, np.minimum(wall(sr, sc), wall(-sr, -sc)), out=H)
    return slope, H

def river_points(name, box):
    """OSM river points every ~10 m inside the box. With no name, the longest named waterway."""
    root = ET.parse(f"{osm}/{name}.osm").getroot()
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.iter("node")}
    lines = {}
    for w in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in w.findall("tag")}
        if tags.get("waterway") not in ("river", "stream") and tags.get("name") != "Gole di Celano": continue
        xy = np.array([nodes[r.get("ref")] for r in w.findall("nd") if r.get("ref") in nodes])
        if len(xy) < 2: continue
        pts = []
        for a, b in zip(xy[:-1], xy[1:]):
            d = np.hypot((b[0]-a[0]) * 111320*np.cos(np.radians(a[1])), (b[1]-a[1]) * 111320)
            pts += list(a + (b - a) * np.linspace(0, 1, max(int(d / 10), 1), endpoint=False)[:, None])
        p = np.array(pts)
        p = p[(p[:, 0] >= box[0]) & (p[:, 0] <= box[2]) & (p[:, 1] >= box[1]) & (p[:, 1] <= box[3])]
        if len(p): lines.setdefault(tags.get("name", "unnamed"), []).append(p)
    size = lambda k: sum(map(len, lines[k]))
    want = RIVER[name]
    keys = [k for k in lines if want and want in k] or [max((k for k in lines if k != "unnamed"), key=size)]
    print(name, "river:", keys, "from", {k: size(k) for k in lines})
    out_lines = [l for k in keys for l in lines[k]]
    if name == "Alcantara":     # short gorge: keep the river within 400 m of the OSM gorge node
        g = np.array([15.174145, 37.879603])
        m = np.array([111320 * np.cos(np.radians(g[1])), 111320])
        out_lines = [l[np.hypot(*((l - g) * m).T) <= 400] for l in out_lines]
        out_lines = [l for l in out_lines if len(l)]
    return out_lines

rows = []
fig, ax = plt.subplots(len(SITES), 3, figsize=(12, 4.1 * len(SITES)))
for i, (name, box) in enumerate(SITES.items()):
    lines = river_points(name, box); pts = np.vstack(lines)
    for j, (dem, (folder, crs)) in enumerate(DEMS.items()):
        z, t = load(folder, crs, box)
        lat = (box[1] + box[3]) / 2
        if crs == "EPSG:4326":
            dy = 111320 * t.a; dx = dy * np.cos(np.radians(lat)); line_xy = lines
        else:
            dy = dx = t.a
            line_xy = [np.c_[transform("EPSG:4326", crs, l[:, 0], l[:, 1])] for l in lines]
        slope, H = analyse(z, dy, dx)
        ry, rx = int(BUF // dy), int(BUF // dx)
        yy, xx = np.mgrid[-ry:ry+1, -rx:rx+1]
        near = maximum_filter(H, footprint=np.hypot(yy*dy, xx*dx) <= BUF)
        xy = np.vstack(line_xy)
        c, r = (~t) * (xy[:, 0], xy[:, 1])
        h = near[r.astype(int), c.astype(int)]
        b = transform_bounds("EPSG:4326", crs, *box)
        c0, r0 = (~t) * (b[0], b[3]); c1, r1 = (~t) * (b[2], b[1])
        cut = (slice(int(r0), int(r1)), slice(int(c0), int(c1)))
        rows.append([name, dem, round(len(pts) * 0.01, 1), round(float(np.median(h))),
                     *[round(100 * float((h >= T).mean())) for T in (50, 100, 150)],
                     round(100 * float((H[cut] >= 100).mean()), 1),
                     round(100 * float((slope[cut] >= STEEP).mean()), 1)])
        a = ax[i, j]
        ext = [t.c, t.c + t.a * z.shape[1], t.f + t.e * z.shape[0], t.f]
        a.imshow(LightSource(315, 45).hillshade(z, vert_exag=1.5, dx=dx, dy=dy), cmap="gray", extent=ext)
        over = np.zeros(z.shape + (4,))
        over[slope >= STEEP] = (0.95, 0.69, 0.20, 0.6)
        over[H >= 100] = (0.17, 0.50, 0.72, 0.85)
        a.imshow(over, extent=ext, interpolation="nearest")
        for l in line_xy: a.plot(l[:, 0], l[:, 1], c="k", lw=0.7)
        a.set_xlim(b[0], b[2]); a.set_ylim(b[1], b[3])
        a.set_aspect(1 / np.cos(np.radians(lat)) if crs == "EPSG:4326" else 1)
        a.set_xticks([]); a.set_yticks([]); a.set_title(f"{name}: {dem}", fontsize=10)

head = ["site", "dem", "river_km", "median_wall_m", "pct_river_ge50", "pct_river_ge100",
        "pct_river_ge150", "pct_box_gorge100", "pct_box_steep30"]
with open(f"{out}/gorge_comparison.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(head); w.writerows(rows)
for r in [head] + rows: print(",".join(map(str, r)))
fig.legend(handles=[Patch(color="#f2b134", label="Slope ≥ 30°"), Patch(color="#2c7fb8", label="Gorge cell (walls ≥ 100 m)"),
           Line2D([], [], c="k", label="Reference line (OpenStreetMap)")], loc="lower center", ncol=3, bbox_to_anchor=(0.5, 0.01))
fig.text(0.5, 0.003, "Data: Copernicus DEM GLO-30; FABDEM V1-2 (CC BY-NC-SA 4.0); TINITALY 1.1, INGV (CC BY 4.0); "
         "© OpenStreetMap contributors.", ha="center", fontsize=8)
plt.tight_layout(rect=(0, 0.03, 1, 1))
plt.savefig(f"{out}/gorge_comparison.png", dpi=130)
