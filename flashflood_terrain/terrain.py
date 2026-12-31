"""Slope and gorge screening of Italy from Copernicus GLO-30.
Usage: terrain.py <dem_dir> <ne_dir> <out_dir>"""
import sys, os, glob, re
from concurrent.futures import ProcessPoolExecutor
import numpy as np, rasterio, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from rasterio.merge import merge
from matplotlib.colors import ListedColormap, LightSource
from matplotlib.patches import Patch, Rectangle
from matplotlib.path import Path
from download import italy_rings

STEEP_DEG = 30.0      # steep slope
WALL_M = 100.0        # minimum rise of BOTH walls above the floor ...
SEARCH_M = 300.0      # ... within this horizontal distance
BLOCK = 30            # pixels per summary block (about 0.9 km x 0.7 km)
STEEP_FRAC, GORGE_FRAC = 0.20, 0.01
RES = 1 / 3600
PAD = 20

def read(dem_dir, bounds):
    """Mosaic the tiles overlapping bounds; missing tiles (sea) are 0 m."""
    files = []
    for f in glob.glob(os.path.join(dem_dir, "*.tif")):
        la, lo = map(int, re.search(r"N(\d+)_00_E(\d+)", f).groups())
        if lo < bounds[2] and lo + 1 > bounds[0] and la < bounds[3] and la + 1 > bounds[1]:
            files.append(f)
    a, _ = merge(files, bounds=bounds, res=(RES, RES), nodata=0)
    return a[0].astype("float32")

def analyse(z, lat):
    dy = 111_320 * RES
    dx = dy * np.cos(np.radians(lat))
    gy, gx = np.gradient(z, dy, dx)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))

    def wall(sr, sc):
        """Highest rise above each cell along one direction, up to SEARCH_M."""
        n = int(SEARCH_M // np.hypot(sr * dy, sc * dx))
        best = np.zeros_like(z)
        for k in range(1, n + 1):
            np.maximum(best, np.roll(z, (-k * sr, -k * sc), (0, 1)) - z, out=best)
        return best

    gorge = np.zeros(z.shape, bool)
    for sr, sc in [(0, 1), (1, 0), (1, 1), (1, -1)]:   # four cross-section azimuths
        gorge |= np.minimum(wall(sr, sc), wall(-sr, -sc)) >= WALL_M
    return slope, gorge

def tile(args):
    dem_dir, f = args
    la, lo = map(int, re.search(r"N(\d+)_00_E(\d+)", f).groups())
    p = PAD * RES
    z = read(dem_dir, (lo - p, la - p, lo + 1 + p, la + 1 + p))
    slope, gorge = analyse(z, la + 0.5)
    c = (slice(PAD, PAD + 3600),) * 2
    frac = lambda m: m[c].reshape(3600 // BLOCK, BLOCK, 3600 // BLOCK, BLOCK).mean((1, 3))
    return la, lo, frac(slope >= STEEP_DEG), frac(gorge)

def main(dem_dir, ne_dir, out_dir):
    files = sorted(glob.glob(os.path.join(dem_dir, "*.tif")))
    n = 3600 // BLOCK
    W, E, So, N = 6, 19, 35, 48
    steep = np.zeros(((N - So) * n, (E - W) * n)); gorge = steep.copy()
    with ProcessPoolExecutor(3) as ex:
        for la, lo, s, g in ex.map(tile, [(dem_dir, f) for f in files]):
            r, c = (N - la - 1) * n, (lo - W) * n
            steep[r:r+n, c:c+n] = s; gorge[r:r+n, c:c+n] = g

    lon = W + (np.arange(steep.shape[1]) + 0.5) / n
    lat = N - (np.arange(steep.shape[0]) + 0.5) / n
    xx, yy = np.meshgrid(lon, lat)
    pts = np.c_[xx.ravel(), yy.ravel()]
    rings = italy_rings(ne_dir)
    inside = np.zeros(len(pts), bool)
    for r in rings: inside |= Path(r).contains_points(pts)
    inside = inside.reshape(xx.shape)

    cls = (steep >= STEEP_FRAC) * 1 + (gorge >= GORGE_FRAC) * 2
    area = np.cos(np.radians(yy))
    share = [100 * area[inside & (cls == k)].sum() / area[inside].sum() for k in range(4)]
    print("class shares (%):", np.round(share, 1))
    with rasterio.open(os.path.join(out_dir, "italy_terrain_1km.tif"), "w", driver="GTiff",
                       height=cls.shape[0], width=cls.shape[1], count=3, dtype="float32",
                       crs="EPSG:4326", nodata=-1, compress="deflate",
                       transform=rasterio.transform.from_origin(W, N, 1 / n, 1 / n)) as d:
        for i, a in enumerate([steep, gorge, cls], 1):
            d.write(np.where(inside, a, -1).astype("float32"), i)

    cols = ["#e6e6e6", "#f2b134", "#2c7fb8", "#b2182b"]
    labels = ["Neither", "Steep slopes only", "Gorges only", "Steep slopes and gorges"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(15, 9.5), gridspec_kw={"width_ratios": [1.15, 1]})
    a.imshow(np.ma.masked_where(~inside, cls), extent=[W, E, So, N], cmap=ListedColormap(cols),
             vmin=-0.5, vmax=3.5, interpolation="nearest")
    for r in rings: a.plot(r[:, 0], r[:, 1], c="k", lw=0.3)
    a.set_xlim(6.4, 18.7); a.set_ylim(36.4, 47.2); a.set_aspect(1 / np.cos(np.radians(42)))
    a.legend(handles=[Patch(color=c, label=f"{l} ({s:.0f} %)") for c, l, s in zip(cols, labels, share)],
             loc="lower left", fontsize=9)
    a.set_title("Terrain screening, ~1 km blocks (not a risk map)")

    bb = (16.27, 39.81, 16.38, 39.89)     # Raganello gorge, Calabria
    m = PAD * RES
    zp = read(dem_dir, (bb[0]-m, bb[1]-m, bb[2]+m, bb[3]+m))
    slope, g = analyse(zp, 39.85)
    z, slope, g = (a[PAD:-PAD, PAD:-PAD] for a in (zp, slope, g))
    ext = [bb[0], bb[2], bb[1], bb[3]]
    hs = LightSource(315, 45).hillshade(z, vert_exag=1.5, dx=23.8, dy=30.9)
    b.imshow(hs, cmap="gray", extent=ext)
    over = np.zeros(z.shape + (4,))
    over[slope >= STEEP_DEG] = (0.95, 0.69, 0.20, 0.65)
    over[g] = (0.17, 0.50, 0.72, 0.85)
    b.imshow(over, extent=ext, interpolation="nearest")
    b.set_aspect(1 / np.cos(np.radians(39.85)))
    b.legend(handles=[Patch(color=cols[1], label="Slope ≥ 30°"), Patch(color=cols[2], label="Gorge cell")],
             loc="lower left", fontsize=9)
    b.set_title("Raganello gorge (Calabria), 30 m")
    a.add_patch(Rectangle((bb[0], bb[1]), bb[2]-bb[0], bb[3]-bb[1], fill=False, lw=1.5))
    fig.text(0.5, 0.01, "Data: Copernicus DEM GLO-30 (© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH "
             "2014-2018, provided under COPERNICUS by the European Union and ESA); boundary: Natural Earth.",
             ha="center", fontsize=7)
    plt.tight_layout(rect=(0, 0.02, 1, 1))
    plt.savefig(os.path.join(out_dir, "italy_flashflood_terrain.png"), dpi=170)

if __name__ == "__main__":
    main(*sys.argv[1:])
