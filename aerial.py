"""Prepare registered aerial photographs for display, preserving the source rasters."""
import base64
from contextlib import ExitStack
import io
from pathlib import Path
import shutil
import tempfile
import zipfile

import numpy as np
from PIL import Image
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.vrt import WarpedVRT
from scipy.ndimage import distance_transform_edt, maximum_filter, minimum_filter


def read_photo(archive, member, tif, transform, shape):
    with archive.open(member) as src, tif.open("wb") as dst:
        shutil.copyfileobj(src, dst, length=4 << 20)
    with rasterio.open(tif) as src:
        if src.crs is None or src.crs.to_epsg() != 3057:
            raise ValueError(f"Unexpected orthoimage CRS in {member}")
        if ColorInterp.red in src.colorinterp:
            bands = [src.colorinterp.index(c) + 1 for c in (ColorInterp.red, ColorInterp.green, ColorInterp.blue)]
        elif src.count == 3 and src.colorinterp == (ColorInterp.gray, ColorInterp.undefined, ColorInterp.undefined):
            # These airborne mosaics contain three distinct byte channels in file order.
            bands = [1, 2, 3]
        else:
            raise ValueError(f"Unrecognized orthoimage channels in {member}")
        with WarpedVRT(src, crs=src.crs, transform=transform, width=shape[1], height=shape[0],
                       add_alpha=ColorInterp.alpha not in src.colorinterp, resampling=Resampling.average) as aligned:
            return np.moveaxis(aligned.read([*bands, aligned.colorinterp.index(ColorInterp.alpha)+1]), 0, -1)


def tone_adjustments(samples, footprints, anchor):
    """Fit bounded display curves to common unburied terrain across overlapping flights."""
    n = len(samples)
    # A log-odds tone curve changes midtones smoothly while retaining black and white.
    v = np.arange(256, dtype=float)
    log_odds = np.log((v+0.5)/(255.5-v))
    equations, targets = [], []
    for j in range(n):
        for i in range(j):
            a, b = samples[i], samples[j]
            valid = ~(footprints[i] | footprints[j]) & (a[:,:,3] == 255) & (b[:,:,3] == 255)
            x, y = a[valid, :3], b[valid, :3]
            usable = (x.min(1)>18) & (y.min(1)>18) & (x.max(1)<228) & (y.max(1)<228)
            if usable.sum() < 60:
                continue
            delta = log_odds[x[usable]] - log_odds[y[usable]]
            shift = np.median(delta, axis=0)
            scatter = np.median(np.abs(delta-shift))
            weight = np.sqrt(min(usable.sum(),2000)/2000)/(0.15+scatter)
            row = np.zeros(n)
            row[i], row[j] = -weight, weight
            equations.append(row)
            targets.append(shift*weight)
    # Weak regularization also leaves a photographic island at its native tone.
    equations.extend(np.eye(n)*0.2)
    targets.extend(np.zeros((n,3)))
    equations.append(np.eye(n)[anchor]*100)
    targets.append(np.zeros(3))
    shifts = np.linalg.lstsq(equations, targets, rcond=None)[0]
    neutral = shifts.mean(axis=1, keepdims=True)
    shifts = np.clip(neutral,-0.85,0.85)+np.clip(shifts-neutral,-0.25,0.25)
    curves = np.rint(256/(1+np.exp(-(log_odds[None,:,None]+shifts[:,None,:])))-0.5).clip(0,255).astype('uint8')
    return curves


def jpeg_uri(image):
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=87, optimize=True)
    return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")


def photo_series(path, surveys, masks, background, transform):
    photos, marked = [None]*len(surveys), [None]*len(surveys)
    detail_masks = [None]*len(surveys)
    with ExitStack() as cleanup, zipfile.ZipFile(path) as archive:
        def temp(suffix):
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
                p = Path(f.name)
            cleanup.callback(p.unlink, missing_ok=True)
            return p
        tif = temp(".tif")
        members = [n for n in archive.namelist() if n.lower().endswith(".tif") and not Path(n).name.startswith("._")]
        cache, ids, samples, footprints = [], [], [], []
        known = np.zeros(masks[0][::6,::6].shape, dtype=bool)
        for i, stamp in enumerate(surveys):
            known |= masks[i][::6,::6]
            matches = [n for n in members if stamp in Path(n).name]
            if not matches:
                continue
            if len(matches) != 1:
                raise ValueError(f"Ambiguous orthoimage for {stamp}")
            rgba = read_photo(archive, matches[0], tif, transform, masks[i].shape)
            if not rgba[:,:,3].any():
                raise ValueError(f"Empty photographic coverage for {stamp}")
            p = temp(".npy")
            np.save(p, np.ascontiguousarray(rgba))
            cache.append(p); ids.append(i)
            samples.append(rgba[::6,::6].copy()); footprints.append(known.copy())
        if not ids:
            return photos, marked, detail_masks
        anchor = next((j for j,i in enumerate(ids) if surveys[i].startswith('20210626')),len(ids)//2)
        curves = tone_adjustments(samples, footprints, anchor)
        base = Image.fromarray(background)
        previous = np.zeros(masks[0].shape, dtype=bool)
        for j,(i,p) in enumerate(zip(ids,cache)):
            rgba = np.load(p)
            rgb = np.stack([curves[j,rgba[:,:,c],c] for c in range(3)], axis=2)
            photo = base.copy()
            alpha = rgba[:,:,3]
            # A 20 m feather at the irregular flight edge softens the moving seam
            # against the fixed relief. Color and texture inside the mosaic are retained.
            if np.any(alpha==0):
                weight = np.minimum(distance_transform_edt(alpha>0)/10,1)
                alpha = np.rint(alpha*weight).astype(np.uint8)
            photo.paste(Image.fromarray(rgb), mask=Image.fromarray(alpha))
            photos[i] = jpeg_uri(photo)
            mask = masks[i]
            new = mask & ~previous
            # Only brighten photographed new lava, including the feather at flight edges.
            detail = Image.new("LA", photo.size, (255, 0))
            detail.putalpha(Image.fromarray(np.where(new, alpha, 0).astype(np.uint8)))
            buf = io.BytesIO()
            detail.save(buf, "PNG")
            detail_masks[i] = "data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")
            # Frame the mapped boundary and tint just the interval's new ground.
            frame = np.asarray(photo).copy()
            edge = maximum_filter(mask,size=5) ^ minimum_filter(mask,size=5)
            front = maximum_filter(new,size=5) ^ minimum_filter(new,size=5)
            frame[edge] = 0.24*frame[edge]+0.76*np.array([221,227,218])
            frame[new] = 0.65*frame[new]+0.35*np.array([247,171,44])
            frame[front] = 0.13*frame[front]+0.87*np.array([255,194,73])
            marked[i] = jpeg_uri(Image.fromarray(frame))
            previous = mask
    return photos, marked, detail_masks
