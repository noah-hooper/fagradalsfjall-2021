"""Check every aligned DEM against GDAL, including coverage at the flow edge."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
from scipy.ndimage import binary_dilation, binary_erosion, distance_transform_edt
import reconstruct as r
from raster_gpu import CuGeoRaster,NativeRaster


def errors(actual,expected,region):
    a=np.isfinite(actual);b=np.isfinite(expected)
    both=region&a&b
    delta=np.subtract(actual[both],expected[both],dtype=np.float64)
    return dict(common_cells=int(both.sum()),validity_mismatches=int(np.count_nonzero(region&(a!=b))),
                max_abs_m=float(np.max(np.abs(delta),initial=0)),
                rmse_m=float(np.sqrt(np.mean(delta**2))) if delta.size else None)


def validate(args):
    backend=CuGeoRaster if args.raster_engine=='cugeo' else NativeRaster
    masks,_=r.footprint_masks(r.survey_polygons(),"cugeo",verify=True)
    all_cells=np.ones(r.SHAPE,bool)
    known_lava=np.zeros(r.SHAPE,bool)
    previous_mask=np.zeros(r.SHAPE,bool)
    reports=[]
    with backend() as gpu,ZipFile(args.dem_zip) as archive:
        for index,stamp in enumerate(('preeruption',*r.SURVEYS)):
            member=r.one_member(archive,stamp)
            expected=(np.load(args.cached_reference/f'warp-{index:02}.npy') if args.cached_reference
                      else r.load_dem(archive,member))
            actual=r.load_dem(archive,member,gpu)
            row=dict(survey=stamp,grid=errors(gpu.host(actual),expected,all_cells))
            if index:
                mask=masks[index-1]
                edge=binary_dilation(mask)^binary_erosion(mask)
                row['flow_edge']=errors(gpu.host(actual),expected,edge)
                known_lava |= mask
                stable=distance_transform_edt(~known_lava,sampling=r.DX)>30
                reference_offset=np.nanmedian((expected-ref_pre)[stable])
                _,offset=gpu.median(gpu.subtract(actual,pre),gpu.array(stable))
                corrected=gpu.subtract(actual,np.float32(offset))
                ref_corrected=expected-reference_offset
                row['offset_error_m']=abs(offset-float(reference_offset))
                thick=gpu.host(gpu.subtract(corrected,pre))
                diff=gpu.host(gpu.subtract(corrected,previous))
                row['thickness']=errors(thick,ref_corrected-ref_pre,mask)
                row['change_on_earlier_lava']=errors(diff,ref_corrected-ref_previous,mask&previous_mask)
                previous,ref_previous,previous_mask=corrected,ref_corrected,mask
            else:
                pre,ref_pre=actual,expected
                previous,ref_previous=pre,ref_pre
            reports.append(row)
            print(stamp,row['grid'],flush=True)
    checks=[check for row in reports for check in row.values() if isinstance(check,dict)]
    result=dict(raster_engine=backend.label,surfaces=reports,footprints_verified_against_GEOS=True,
                tolerance_m=0.001,passed=all(c['validity_mismatches']==0 and c['max_abs_m']<=0.001 for c in checks)
                and all(row.get('offset_error_m',0)<=0.001 for row in reports))
    args.report.parent.mkdir(exist_ok=True,parents=True)
    args.report.write_text(json.dumps(result,indent=2),encoding='utf8')
    if not result['passed']:raise SystemExit("DEM alignment differed from GDAL; see the report.")


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dem-zip',type=Path,required=True)
    p.add_argument('--raster-engine',choices=['cugeo','cuda-native'],default='cugeo')
    p.add_argument('--cached-reference',type=Path,help='Optional previously saved GDAL grids, in survey order')
    p.add_argument('--report',type=Path,default=Path(__file__).parent/'output'/'alignment-check.json')
    validate(p.parse_args())
