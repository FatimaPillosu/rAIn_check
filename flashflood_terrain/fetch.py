"""Fetch FABDEM, TINITALY and OSM waterways for the sites. Usage: fetch.py <fab_dir> <tin_dir> <osm_dir>"""
import sys, os, math, time, zipfile, urllib.request
from remotezip import RemoteZip
from rasterio.warp import transform_bounds
from sites import SITES
fab, tin, osm = sys.argv[1:]

def get(url, dst):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "generic-research-client"})
            with urllib.request.urlopen(req, timeout=300) as r: data = r.read()
            open(dst, "wb").write(data); return
        except Exception as e:
            err = e; time.sleep(5 * 2 ** i)
    print("FAILED", url, err)

for name, (w, s, e, n) in SITES.items():
    dst = f"{osm}/{name}.osm"
    if not os.path.exists(dst):
        get(f"https://api.openstreetmap.org/api/0.6/map?bbox={w},{s},{e},{n}", dst)
    la, lo = math.floor(s), math.floor(w)
    la0, lo0 = la // 10 * 10, lo // 10 * 10
    member = f"N{la:02d}E{lo:03d}_FABDEM_V1-2.tif"
    if not os.path.exists(f"{fab}/{member}"):
        url = ("https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/"
               f"N{la0:02d}E{lo0:03d}-N{la0+10:02d}E{lo0+10:03d}_FABDEM_V1-2.zip")
        with RemoteZip(url) as z: z.extract(member, fab)
        print(member)
    # TINITALY 50 km tiles, UTM 32N: w<northing/10 km><easting/10 km, last two digits>
    x0, y0, x1, y1 = transform_bounds("EPSG:4326", "EPSG:32632", w, s, e, n)
    for x in range(int((x0 - 2000) // 50000), int((x1 + 2000) // 50000) + 1):
        for y in range(int((y0 - 2000) // 50000), int((y1 + 2000) // 50000) + 1):
            code = f"w{y*5:03d}{(x*5) % 100:02d}_s10"
            zp = f"{tin}/{code}.zip"
            if not os.path.exists(zp):
                get(f"https://tinitaly.pi.ingv.it/data_1.1/{code}/{code}.zip", zp)
                if os.path.exists(zp):
                    zipfile.ZipFile(zp).extractall(f"{tin}/{code}"); print(name, code)
