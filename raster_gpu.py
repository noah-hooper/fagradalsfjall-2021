"""GPU raster backends. The selected backend is recorded in every result."""
import ctypes as ct
from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import Path
import numpy as np
from cugeo_device import P,I,Z,U64,bind,check,compiler,compile_ptx


@dataclass
class Measurement:
    cells: int
    valid: int
    metres_sum: float

    def volume(self,spacing):
        return self.metres_sum*spacing**2/1e6 if self.valid or not self.cells else None

    @property
    def coverage(self):
        return 100*self.valid/self.cells if self.cells else None


class CuGeoRaster:
    label="cuGeo Raster + CuPy"

    def __enter__(self):
        try:
            import cupy
            from cugeo.raster import Affine
            from cugeo.raster.enums import Resampling
            from cugeo.raster.warp import reproject
        except ImportError as exc:
            raise RuntimeError("Install the CUDA-enabled cuGeo Raster build and CuPy in Linux/WSL. "
                               "For the independent Windows CUDA backend pass --raster-engine cuda-native.") from exc
        self.cp,self.Affine,self.method,self.warp=cupy,Affine,Resampling,reproject
        return self

    def __exit__(self,*exc):
        self.cp.cuda.get_current_stream().synchronize()

    def array(self,a):
        return self.cp.asarray(a)

    def host(self,a):
        return self.cp.asnumpy(a)

    def align(self,source,transform,grid,shape):
        cp = self.cp
        # Raster's bilinear sampler rejects an invalid mapped cell and
        # renormalizes the weights of its remaining finite neighbors.
        src = self.array(source)[None, :, :]
        nodata = float(np.finfo(np.float32).min)
        result = self.warp(
            cp.where(cp.isfinite(src), src, cp.float32(nodata)),
            cp.empty((1, *shape), dtype=cp.float32),
            src_transform=self.Affine.from_gdal(*transform.to_gdal()),
            dst_transform=self.Affine.from_gdal(*grid.to_gdal()),
            src_crs="EPSG:3057", dst_crs="EPSG:3057",
            src_nodata=nodata, dst_nodata=nodata,
            resampling=self.method.bilinear, return_status=True,
        )
        if not all(isinstance(a, cp.ndarray) for a in (result.data, result.validity)):
            raise RuntimeError("cuGeo Raster did not return CUDA-backed pixels and validity")
        return cp.where(result.validity.reshape(shape), result.data[0], cp.float32(np.nan))

    def subtract(self,a,b):
        return a-b

    def median(self,z,mask,centre=None):
        cp=self.cp
        selected=z[mask&cp.isfinite(z)]
        if not selected.size:
            raise ValueError("No finite stable terrain")
        values=selected if centre is None else cp.abs(selected-cp.float32(centre))
        return int(values.size),float(cp.median(values).item())

    def measure(self,z,mask):
        cp=self.cp
        valid=mask&cp.isfinite(z)
        values=cp.stack((cp.count_nonzero(mask),cp.count_nonzero(valid),cp.sum(cp.where(valid,z,0),dtype=cp.float64)))
        count,n,total=cp.asnumpy(values)
        return Measurement(int(count),int(n),float(total))


class Buffer:
    def __init__(self,owner,shape,dtype):
        self.owner=owner
        self.shape=shape
        self.dtype=np.dtype(dtype)
        self.size=int(np.prod(shape))
        self.ptr=U64()
        check(owner.alloc(ct.byref(self.ptr),self.size*self.dtype.itemsize),"cuMemAlloc")
        owner.live.add(self.ptr.value)

    def __del__(self):
        if self.ptr.value in self.owner.live:
            self.owner.free(self.ptr)
            self.owner.live.discard(self.ptr.value)


class NativeRaster:
    label="native CUDA raster"

    def __enter__(self):
        self.stack=ExitStack()
        self.live=set()
        try:
            lib=ct.WinDLL("nvcuda.dll") if os.name=="nt" else ct.CDLL("libcuda.so.1")
            check(lib.cuInit(0),"cuInit")
            dev=I();check(lib.cuDeviceGet(ct.byref(dev),0),"cuDeviceGet")
            major,minor=I(),I()
            check(lib.cuDeviceComputeCapability(ct.byref(major),ct.byref(minor),dev),"cuDeviceComputeCapability")
            ptx=compile_ptx(compiler(self.stack),f"{major.value}{minor.value}",Path(__file__).with_name("raster_native.cu"))
            ctx=P();check(lib.cuDevicePrimaryCtxRetain(ct.byref(ctx),dev),"cuDevicePrimaryCtxRetain")
            self.stack.callback(lib.cuDevicePrimaryCtxRelease_v2,dev)
            check(lib.cuCtxPushCurrent_v2(ctx),"cuCtxPushCurrent")
            self.stack.callback(lib.cuCtxPopCurrent_v2,ct.byref(P()))
            module=P();check(lib.cuModuleLoadData(ct.byref(module),ptx),"cuModuleLoadData")
            self.stack.callback(lib.cuModuleUnload,module)
            self.kernels={}
            for name in ('warp','difference','measure','finish','histogram'):
                fn=P();check(lib.cuModuleGetFunction(ct.byref(fn),module,name.encode()),name);self.kernels[name]=fn
            self.alloc=bind(lib,"cuMemAlloc_v2",ct.POINTER(U64),Z)
            self.free=bind(lib,"cuMemFree_v2",U64)
            self.h2d=bind(lib,"cuMemcpyHtoD_v2",U64,P,Z)
            self.d2h=bind(lib,"cuMemcpyDtoH_v2",P,U64,Z)
            self.clear=bind(lib,"cuMemsetD32_v2",U64,ct.c_uint,Z)
            self.launch=bind(lib,"cuLaunchKernel",P,I,I,I,I,I,I,I,P,ct.POINTER(P),P)
        except BaseException:
            self.stack.close()
            raise
        return self

    def __exit__(self,*exc):
        for ptr in self.live:self.free(U64(ptr))
        self.live.clear()
        self.stack.close()

    def run(self,name,blocks,*args):
        vals=[a.ptr if isinstance(a,Buffer) else a for a in args]
        argv=(P*len(vals))(*(ct.cast(ct.byref(a),P) for a in vals))
        check(self.launch(self.kernels[name],blocks,1,1,256,1,1,0,None,argv,None),name)

    def array(self,a):
        a=np.ascontiguousarray(a)
        out=Buffer(self,a.shape,a.dtype)
        check(self.h2d(out.ptr,a.ctypes.data,a.nbytes),"cuMemcpyHtoD")
        return out

    def host(self,a):
        out=np.empty(a.shape,a.dtype)
        check(self.d2h(out.ctypes.data,a.ptr,out.nbytes),"cuMemcpyDtoH")
        return out

    def align(self,source,transform,grid,shape):
        if any((transform.b,transform.d,grid.b,grid.d)) or (transform.a,transform.e)!=(grid.a,grid.e):
            raise ValueError("Native alignment supports the archive's north-up grids of equal resolution")
        z=self.array(source)
        out=Buffer(self,shape,np.float32)
        origins=((grid.c-transform.c)/transform.a,(grid.f-transform.f)/transform.e)
        self.run("warp",(out.size+255)//256,z,out,I(source.shape[1]),I(source.shape[0]),I(shape[1]),I(shape[0]),
                 *(ct.c_double(v) for v in (*origins,grid.a/transform.a,grid.e/transform.e)))
        return out

    def subtract(self,a,b):
        out=Buffer(self,a.shape,np.float32)
        is_array=isinstance(b,Buffer)
        self.run("difference",(a.size+255)//256,a,b if is_array else U64(0),ct.c_float(0 if is_array else b),out,I(a.size))
        return out

    def median(self,z,mask,centre=None):
        counts=Buffer(self,(256,),np.uint32)
        def histogram(prefix,known,shift):
            check(self.clear(counts.ptr,0,256),"cuMemsetD32")
            self.run("histogram",256,z,mask,I(z.size),I(centre is not None),ct.c_float(centre or 0),
                     ct.c_uint(prefix),ct.c_uint(known),I(shift),counts)
            return np.cumsum(self.host(counts),dtype=np.int64)
        top=histogram(0,0,24)
        n=int(top[-1])
        if not n:raise ValueError("No finite stable terrain")
        # Resolve the two middle ranks together when they share a prefix.
        states=[(0,(n-1)//2),(0,n//2)]
        for shift in (24,16,8,0):
            cache={}
            for k,(prefix,rank) in enumerate(states):
                if prefix not in cache:
                    known=(0xffffffff << (shift+8)) & 0xffffffff
                    cache[prefix]=top if shift==24 else histogram(prefix,known,shift)
                c=cache[prefix];bucket=int(np.searchsorted(c,rank,side='right'))
                states[k]=(prefix | (bucket<<shift),rank-(int(c[bucket-1]) if bucket else 0))
        bits=[k^(0x80000000 if k&0x80000000 else 0xffffffff) for k,_ in states]
        return n,float(np.array(bits,dtype=np.uint32).view(np.float32).mean())

    def measure(self,z,mask):
        blocks=256
        chunks=Buffer(self,(blocks,3),np.float64);total=Buffer(self,(3,),np.float64)
        self.run("measure",blocks,z,mask,I(z.size),chunks)
        self.run("finish",1,chunks,I(blocks),total)
        cells,valid,metres=self.host(total)
        return Measurement(int(cells),int(valid),float(metres))
