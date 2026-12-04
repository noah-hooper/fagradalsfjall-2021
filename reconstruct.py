"""Reconstruct the archived 2021 surveys on a common ISN93 grid."""
import argparse
import base64
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import warnings
import zipfile
from contextlib import nullcontext
from time import perf_counter

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling
import shapely
from PIL import Image
from scipy.ndimage import distance_transform_edt, median_filter

HERE = Path(__file__).resolve().parent
OUTLINES = {p.name.split("_", 1)[1][:13]: p for p in sorted((HERE/"data").rglob("Outline_*.gpkg"))
            if "__MACOSX" not in p.parts}
PACKAGED = json.loads((HERE/"data"/"flow-outlines.json").read_text(encoding="utf8"))
if PACKAGED["crs"] != "EPSG:3057":
    raise ValueError("Packaged flow outlines must use ISN93")
SURVEYS = tuple(sorted(PACKAGED["wkb"]))
REFERENCE = {"20210426_1515": (18.4, "greater than"), "20210626_1330": (80., "rounded"),
             "20210909_1600": (143., "rounded")}


def eruption_phase(stamp):
    # The two April 5 flights bracket the opening of the new fissure around noon.
    for limit, phase in (("20210405_1200", 1), ("20210427", 2), ("20210628", 3),
                         ("20210902", 4), ("20210919", 5)):
        if stamp < limit:
            return phase
    return 0  # post-eruption survey
DX = 2
WEST, NORTH, EAST, SOUTH = 337800, 381650, 342450, 377200
GRID = from_origin(WEST, NORTH, DX, DX)
X = np.arange(WEST + DX / 2, EAST, DX)
Y = np.arange(NORTH - DX / 2, SOUTH, -DX)
SHAPE = (len(Y), len(X))
# A west-east section in Geldingadalir. Choose exact cell centres.
SECTION = (338651, 339851, 380201)


def polygon_from_gpkg(file):
    with sqlite3.connect(file.as_uri() + "?mode=ro", uri=True) as db:
        table, column, crs = db.execute(
            "SELECT table_name,column_name,srs_id FROM gpkg_geometry_columns"
        ).fetchone()
        if not all(re.fullmatch(r"\w+", n) for n in (table, column)):
            raise ValueError(f"Unexpected geometry column identifier in {file.name}")
        if crs != 3057 and not (crs == 0 and "20210428_1249" in file.name):
            raise ValueError(f"Unexpected outline CRS in {file.name}: {crs}")
        blobs = db.execute(f'SELECT "{column}" FROM "{table}"').fetchall()
    parts = []
    for (blob,) in blobs:
        if blob[:2] != b"GP":
            raise ValueError("Missing GeoPackage header")
        envelope_bytes = (0, 32, 48, 48, 64)[(blob[3] >> 1) & 7]
        parts.append(shapely.from_wkb(blob[8 + envelope_bytes:]))
    polygon = shapely.union_all(parts)
    if not polygon.is_valid or polygon.is_empty:
        raise ValueError(f"Invalid outline in {file.name}")
    if not shapely.box(WEST, SOUTH, EAST, NORTH).covers(polygon):
        raise ValueError("The analysis grid clips this outline")
    return polygon


def survey_polygons():
    """Use original GeoPackages when available, or their bundled 2D geometry."""
    return [polygon_from_gpkg(OUTLINES[s]) if s in OUTLINES else
            shapely.from_wkb(base64.b64decode(PACKAGED["wkb"][s], validate=True))
            for s in SURVEYS]


def footprint_masks(polygons, backend, verify=False):
    """Each survey is classified on the same grid, including boundary centres."""
    if backend == "cugeo":
        from cugeo_device import make_masks
        masks, device = make_masks(polygons, SHAPE, WEST, NORTH, DX)
    else:
        masks, device = [], "CPU (GEOS)"
    if backend == "cpu" or verify:
        for i, polygon in enumerate(polygons):
            shapely.prepare(polygon)
            reference = shapely.intersects_xy(polygon, X[None, :], Y[:, None])
            if backend == "cpu":
                masks.append(reference)
            elif not np.array_equal(masks[i], reference):
                count = int(np.count_nonzero(masks[i] != reference))
                raise ValueError(f"Survey {SURVEYS[i]} has {count} differing GPU/CPU labels")
    return masks, device


def load_dem(archive, member, engine=None):
    # GDAL handles the original ZSTD compression, internal masks and no-data tags.
    with rasterio.MemoryFile(archive.read(member)) as memory, memory.open() as src:
        if src.crs is None or src.crs.to_epsg() != 3057:
            raise ValueError(f"Unexpected CRS in {member}: {src.crs}")
        source = src.read(1, masked=True).astype(np.float32).filled(np.nan)
        if engine is not None:
            return engine.align(source,src.transform,GRID,SHAPE)
        result = np.full(SHAPE, np.nan, dtype=np.float32)
        reproject(source, result, src_transform=src.transform, src_crs=src.crs,
                  dst_transform=GRID, dst_crs=src.crs, src_nodata=np.nan,
                  dst_nodata=np.nan, resampling=Resampling.bilinear)
    return result


def one_member(archive, term):
    matches = [s for s in archive.namelist() if term in Path(s).name and s.lower().endswith(".tif")
               and not Path(s).name.startswith("._")]
    if len(matches) != 1:
        raise ValueError(f"Expected one GeoTIFF for {term}, found {matches}")
    return matches[0]


def elevation_series(path, masks, engine):
    digest = hashlib.sha256()  # record provenance in the output
    md5 = hashlib.md5()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
            md5.update(block)
    if md5.hexdigest() != "82d51d5cedd1353958e24a13b097de50":
        raise ValueError("DEM ZIP differs from the Zenodo v1.2 archive (MD5 mismatch)")
    with zipfile.ZipFile(path) as archive:
        pre = load_dem(archive, one_member(archive, "preeruption"),engine)
        surfaces, offsets, controls = [], [], []
        known_lava = np.zeros(SHAPE, dtype=bool)
        for stamp, mask in zip(SURVEYS, masks):
            dem = load_dem(archive, one_member(archive, stamp),engine)
            known_lava |= mask
            stable = distance_transform_edt(~known_lava, sampling=DX) > 30
            if engine is None:
                differences=(dem-pre)[stable]
                differences=differences[np.isfinite(differences)]
                count,offset=differences.size,float(np.median(differences))
                corrected=dem-offset
            else:
                stable=engine.array(stable)
                count,offset=engine.median(engine.subtract(dem,pre),stable)
                corrected=engine.subtract(dem,np.float32(offset))
            if count < 1000:
                raise ValueError(f"Insufficient stable terrain for {stamp}")
            surfaces.append(corrected)
            offsets.append(offset)
            controls.append(stable)
    return pre, surfaces, offsets, controls, digest.hexdigest()


def volume(dh, mask):
    valid = mask & np.isfinite(dh)
    if not valid.any():
        return None if mask.any() else 0.0
    return float(dh[valid].sum(dtype=np.float64) * DX**2 / 1e6)


def coverage(values, mask):
    return float(np.isfinite(values[mask]).mean() * 100) if mask.any() else None


def off_flow_stats(change, stable, stamp):
    control = change[stable & np.isfinite(change)]
    if len(control) < 1000:
        raise ValueError(f"Insufficient off-flow overlap for {stamp}")
    centre = float(np.median(control))
    nmad = float(1.4826 * np.median(np.abs(control-centre)))
    return len(control), centre, nmad, abs(centre) + 1.96*nmad


def compare_interval(dem,previous,pre,mask,new,shared,stable,stamp,engine):
    if engine is None:
        change,thickness=dem-previous,dem-pre
        count,centre,nmad,threshold=off_flow_stats(change,stable,stamp)
        def measure(z,m):
            return volume(z,m),coverage(z,m)
    else:
        change,thickness=engine.subtract(dem,previous),engine.subtract(dem,pre)
        count,centre=engine.median(change,stable)
        if count<1000:raise ValueError(f"Insufficient off-flow overlap for {stamp}")
        _,mad=engine.median(change,stable,centre)
        nmad=float(np.float32(1.4826)*np.float32(mad))
        threshold=abs(centre)+1.96*nmad
        def measure(z,m):
            stats=engine.measure(z,engine.array(m))
            return stats.volume(DX),stats.coverage
    v_new,p_new=measure(thickness,new)
    v_old,p_old=measure(change,shared)
    v_total,p_total=measure(thickness,mask)
    row=dict(stable_cells=count,stable_median_m=centre,stable_NMAD_m=nmad,display_threshold_m=threshold,
             new_volume_Mm3=v_new,old_net_volume_Mm3=v_old,new_valid_pct=p_new,shared_valid_pct=p_old,
             cumulative_valid_pct=p_total,cumulative_Mm3=v_total)
    return (engine.host(change) if engine else change),row


def photo_intervals(photos, masks, surfaces, pre, controls, engine):
    """Compare each photograph with the previous actual photograph in the archive."""
    previous_mask = np.zeros(SHAPE, dtype=bool)
    previous_surface = pre
    results = [None]*len(photos)
    hybrids = [None]*len(photos)
    for i,img in enumerate(photos):
        if img is None:
            continue
        mask, dem = masks[i], surfaces[i]
        new, shared = mask & ~previous_mask, mask & previous_mask
        row = dict(new_km2=float(new.sum()*DX**2/1e6),
                   earlier_only_km2=float((previous_mask & ~mask).sum()*DX**2/1e6))
        if dem is not None:
            from aerial import jpeg_uri
            change,values=compare_interval(dem,previous_surface,pre,mask,new,shared,controls[i],SURVEYS[i],engine)
            for key in ('display_threshold_m','new_volume_Mm3','old_net_volume_Mm3','new_valid_pct','shared_valid_pct'):
                row[key]=values[key]
            with Image.open(io.BytesIO(base64.b64decode(img.split(",", 1)[1]))) as photo:
                rgb = np.array(photo)
            paint_change(rgb, new, shared, change, row['display_threshold_m'])
            hybrids[i] = jpeg_uri(Image.fromarray(rgb))
        results[i] = row
        previous_mask, previous_surface = mask, dem
    return results, hybrids


def png_uri(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def relief(pre):
    if pre is None:
        return np.full((*SHAPE, 3), [34, 41, 44], dtype=np.uint8)
    dy, dx = np.gradient(pre, DX, DX)
    # Northwest illumination on the pre-eruption relief.
    shade = (.52 * dx - .57 * dy + .64) / np.sqrt(1 + dx*dx + dy*dy)
    shade = np.nan_to_num(np.clip(shade, -1, 1), nan=-.25)
    level = (27 + 46 * (shade+1)/2).astype(np.uint8)
    return np.stack([level-5, level+1, level+3], axis=-1)


def paint_change(rgb, new, shared, change, threshold):
    rgb[new] = [244, 187, 69]
    rgb[shared] = [119, 119, 113]
    if change is not None:
        missing = shared & ~np.isfinite(change)
        rgb[missing] = [159, 132, 164]
        rgb[shared & (change < -threshold)] = [78, 149, 180]
        pos = shared & (change > threshold)
        ramp = np.array([[232, 145, 123], [227, 100, 77], [197, 49, 49], [139, 23, 44]])
        values = np.clip(change[pos], 0, 40)
        rgb[pos] = np.column_stack([np.interp(values, [0, 10, 25, 40], c) for c in ramp.T])


def map_image(base, new, shared, change, threshold):
    rgb = base.copy()
    paint_change(rgb, new, shared, change, threshold)
    img = Image.fromarray(rgb)
    return png_uri(img.resize((len(X)//2, len(Y)//2), Image.Resampling.LANCZOS))


def profile(surface):
    left, right, north = SECTION
    row = int((NORTH-north)/DX)
    cols = ((np.arange(left, right+1, 4) - WEST)/DX).astype(int)
    return [round(float(v), 2) if np.isfinite(v) else None for v in surface[row,cols]]


def display_mesh(terrain, masks):
    """Render stable topography outside lava and reject transient, unsupported DEM excursions."""
    shape = terrain["rows"], terrain["cols"]
    ys, xs = [np.unique(np.r_[np.arange(0,n,3),n-1]) for n in shape]
    at = np.ix_(ys,xs)
    def unpack(blob):
        data = np.frombuffer(base64.b64decode(blob), dtype="<i2").reshape(shape).astype(np.float32)/10
        data[data == np.float32(-3276.8)] = np.nan
        return data
    pre = unpack(terrain["frames"][0])
    heights = [np.zeros((len(ys),len(xs)),dtype=np.float32)]
    covered = []
    for packed,mask in zip(terrain["frames"][1:],masks):
        footprint = mask[::5,::5]
        dz = unpack(packed)-pre
        dz[~footprint] = 0
        # At the 30 m mesh resolution use the local 10 m thickness neighborhood.
        valid = np.isfinite(dz)
        smooth = median_filter(np.where(valid,dz,0),size=3,mode='nearest')
        smooth[~valid] = np.nan
        smooth[~footprint] = 0
        heights.append(smooth[at]); covered.append(footprint[at])
    times = np.array([datetime.strptime(s,"%Y%m%d_%H%M").toordinal()+
                      (int(s[9:11])+int(s[11:13])/60)/24 for s in SURVEYS])
    times = np.r_[times[0]-1,times]
    heights = np.stack(heights)
    frames = []
    for i,mask in enumerate(covered,1):
        z = heights[i].copy()
        # A supported cliff or growing cone persists in neighboring acquisitions.
        # Cap neither total thickness nor the height of a lasting feature.
        if i < len(times)-1:
            a, b = max(0,i-2), min(len(times),i+3)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)  # genuine no-data neighborhoods
                before = np.nanmedian(heights[a:i],axis=0)
                after = np.nanmedian(heights[i+1:b],axis=0)
            unsupported = ((z>np.maximum(before,after)+20) | (z<np.minimum(before,after)-20))
            t0,t1 = times[a:i].mean(), times[i+1:b].mean()
            w = (times[i]-t0)/(t1-t0)
            z[unsupported] = ((1-w)*before+w*after)[unsupported]
        z[~mask | ~np.isfinite(z)] = 0
        elevation = pre[at]+z
        packed = np.where(np.isfinite(elevation),np.rint(elevation*10),-32768).astype("<i2")
        frames.append(base64.b64encode(packed.tobytes()).decode("ascii"))
    return frames


def terrain_grid(surfaces, masks):
    stride = 5
    frames = []
    for surface in surfaces:
        grid = surface[::stride, ::stride]
        # Signed decimetres; int16 minimum marks areas outside the survey.
        packed = np.full(grid.shape, -32768, dtype="<i2")
        valid = np.isfinite(grid)
        values = np.rint(grid[valid] * 10)
        if np.any((values <= -32768) | (values > 32767)):
            raise ValueError("Elevation exceeds the display grid's encoding range")
        packed[valid] = values.astype("<i2")
        frames.append(base64.b64encode(packed.tobytes()).decode("ascii"))
    terrain = dict(cols=grid.shape[1], rows=grid.shape[0], spacing=DX*stride,
                   x0=float(X[0]), y0=float(Y[0]), frames=frames)
    terrain["mesh"] = display_mesh(terrain,masks)
    return terrain


def reconstruct(args,engine):
    started=perf_counter()
    timings={}
    if not SURVEYS:
        raise ValueError("No dated flow outlines found in data/")
    polygons = survey_polygons()
    # April 28 lacks a CRS tag. The archive identifies ISN93, and the coordinates
    # can be checked directly against the dated ISN93 outlines on either side.
    if "20210428_1249" in SURVEYS:
        i = SURVEYS.index("20210428_1249")
        for neighbor in (polygons[i-1], polygons[i+1]):
            overlap = neighbor.intersection(polygons[i]).area / min(neighbor.area, polygons[i].area)
            if overlap < 0.95:
                raise ValueError("April 28 outline does not match its ISN93 neighbors")
    t=perf_counter()
    masks, device = footprint_masks(polygons, args.backend, args.verify_cpu)
    timings['footprint_masks_s']=perf_counter()-t
    pre, surfaces, offsets, digest = None, [None]*len(SURVEYS), [None]*len(SURVEYS), None
    controls = []
    if args.dem_zip:
        t=perf_counter()
        pre, surfaces, offsets, controls, digest = elevation_series(args.dem_zip, masks,engine)
        timings['alignment_and_vertical_registration_s']=perf_counter()-t
    host_pre=engine.host(pre) if engine and pre is not None else pre
    base = relief(host_pre)
    t=perf_counter()
    metrics, images = [], []
    previous_mask = np.zeros(SHAPE, dtype=bool)
    previous = pre
    for i, (stamp, mask, dem) in enumerate(zip(SURVEYS, masks, surfaces)):
        new, shared, lost = mask & ~previous_mask, mask & previous_mask, previous_mask & ~mask
        dt = datetime.strptime(stamp, "%Y%m%d_%H%M")
        ref, qualifier = REFERENCE.get(stamp, (None, None))
        row = dict(survey=stamp, date=f"{dt.day} {dt:%b} {dt:%H:%M}", phase=eruption_phase(stamp),
                   backend=args.backend, device=device, grid_cells_per_survey=int(mask.size),
                   verified_against_cpu=bool(args.backend == "cugeo" and args.verify_cpu),
                   area_km2=float(mask.sum()*4/1e6), new_km2=float(new.sum()*4/1e6),
                   earlier_only_km2=float(lost.sum()*4/1e6), shared_km2=float(shared.sum()*4/1e6),
                   published_volume_Mm3=ref, published_qualifier=qualifier, datum_offset_m=offsets[i])
        diff, threshold = None, None
        if dem is not None:
            diff,values=compare_interval(dem,previous,pre,mask,new,shared,controls[i],stamp,engine)
            row.update(values)
            threshold=values['display_threshold_m']
            v_total=values['cumulative_Mm3']
            row['published_difference_Mm3']=v_total-ref if v_total is not None and qualifier=='rounded' else None
            row['raster_engine']=engine.label if engine else 'GDAL + NumPy'
        images.append(map_image(base, new, shared, diff, threshold))
        metrics.append(row)
        previous_mask, previous = mask, dem
    timings['intervals_and_change_maps_s']=perf_counter()-t
    host_surfaces=[engine.host(v) for v in surfaces] if engine and pre is not None else surfaces
    profiles = [profile(v) for v in [host_pre, *host_surfaces]] if pre is not None else []
    data = dict(metrics=metrics, maps=images, profiles=profiles, bounds=[WEST,NORTH,EAST,SOUTH],
                section=SECTION, device=device, sha256=digest, step=4, backend=args.backend)
    if pre is not None:
        data["terrain"] = terrain_grid([host_pre, *host_surfaces],masks)
    if args.ortho_zip:
        from aerial import photo_series
        data["photos"],data["markedPhotos"],data["detailMasks"] = photo_series(args.ortho_zip,SURVEYS,masks,base,GRID)
        data["photoIntervals"],data["hybrids"] = photo_intervals(data["photos"],masks,surfaces,pre,controls,engine)
    data['version']=2
    data['rasterEngine']=(engine.label if engine else 'GDAL + NumPy') if pre is not None else None
    args.output.mkdir(parents=True, exist_ok=True)
    html = build_viewer(data)
    (args.output/"Fagradalsfjall.html").write_text(html,encoding="utf8")
    with (args.output/"survey_metrics.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(metrics[-1]))
        w.writeheader()
        w.writerows(metrics)
    timings['reconstruction_s']=perf_counter()-started
    receipt=dict(version=2,footprints=args.backend,raster=data['rasterEngine'],surveys=len(metrics),
                 aerial_flights=sum(bool(p) for p in data.get('photos',[])),timings=timings)
    (args.output/'processing.json').write_text(json.dumps(receipt,indent=2),encoding='utf8')
    print(json.dumps(receipt,indent=2))


def build_viewer(data):
    scripts = "\n".join((HERE/name).read_text(encoding="utf8") for name in ("terrain.js", "sections.js", "viewer.js"))
    return (HERE/"viewer.html").read_text(encoding="utf8").replace("/*VIEWER_SCRIPTS*/", scripts).replace(
        "/*SURVEY_DATA*/null", json.dumps(data, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dem-zip", type=Path, help="Original dems_pedersen_etal2022.zip (omit for outline-only analysis)")
    parser.add_argument("--ortho-zip", type=Path, help="Embed the matching photographs from orthoimages_pedersen_etal2022.zip")
    parser.add_argument("--backend", choices=["cugeo","cpu"], default="cugeo", help="Footprint spatial join")
    parser.add_argument("--output", type=Path, default=HERE/"output")
    parser.add_argument("--verify-cpu", action="store_true", help="Cross-check every GPU label against GEOS")
    parser.add_argument("--raster-engine", choices=["cugeo","cuda-native","reference"],
                        help="DEM processing: cuGeo Raster + CuPy (default), explicit native CUDA, or GDAL/NumPy")
    args=parser.parse_args()
    selected=args.raster_engine or ('reference' if args.backend=='cpu' else 'cugeo')
    if selected=='reference' or args.dem_zip is None:
        runtime=nullcontext(None)
    else:
        from raster_gpu import CuGeoRaster,NativeRaster
        runtime=CuGeoRaster() if selected=='cugeo' else NativeRaster()
    with runtime as engine:
        reconstruct(args,engine)
