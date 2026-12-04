"""Launch the public cuGeo Geometry device classifier through the CUDA driver."""
import ctypes as ct
import ctypes.util
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path

import numpy as np
import shapely

HERE = Path(__file__).resolve().parent
UPSTREAM_BLOB = "6a5206ad51bf6711102d4ff5ef8869642806d392"
TILE_WIDTH = 64
P, I, Z, U64 = ct.c_void_p, ct.c_int, ct.c_size_t, ct.c_uint64
S = ct.c_char_p


def bind(lib, name, *arguments):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = arguments, I
    return fn


def check(status, operation):
    if status:
        raise RuntimeError(f"{operation} returned {status}")


def compiler(stack):
    selected = os.getenv("CUGEO_NVRTC")
    if os.name != "nt":
        return ct.CDLL(selected or ctypes.util.find_library("nvrtc") or "libnvrtc.so")
    candidates = [Path(selected)] if selected else []
    toolkit = os.getenv("CUDA_PATH")
    if toolkit:
        candidates.extend(sorted((Path(toolkit)/"bin").glob("nvrtc64_*.dll"), reverse=True))
        candidates.extend(sorted((Path(toolkit)/"bin"/"x64").glob("nvrtc64_*.dll"), reverse=True))
    matlab = Path(os.getenv("ProgramFiles", "C:/Program Files"))/"MATLAB"
    candidates.extend(sorted(matlab.glob("R*/bin/win64/nvrtc64_*.dll"), reverse=True))
    for file in candidates:
        if file.is_file() and ".alt." not in file.name:
            stack.enter_context(os.add_dll_directory(str(file.parent)))
            # NVRTC opens its builtins by basename on Windows. Preload its matching
            # companion from the same installation for embedded-toolkit layouts.
            companions = sorted(file.parent.glob("nvrtc-builtins64_*.dll"))
            if len(companions) == 1:
                builtins = ct.WinDLL(str(companions[0].resolve()))
                stack.callback(lambda keep=builtins: None)
            return ct.WinDLL(str(file.resolve()))
    raise RuntimeError("Set CUGEO_NVRTC to the full path of the NVIDIA NVRTC DLL.")


def compile_ptx(lib, arch, source=None):
    header = (HERE/"vendor"/"ring_classification.cuh").read_bytes().replace(b"\r\n", b"\n")
    identity = hashlib.sha1(b"blob " + str(len(header)).encode() + b"\0" + header).hexdigest()
    if identity != UPSTREAM_BLOB:
        raise ValueError("cuGeo ring classifier differs from the pinned upstream source")
    # NVRTC provides device vector types, math and rounding intrinsics internally.
    # Its in-memory include set supplies only the two scalar aliases this header uses.
    names = (S*3)(b"ring_classification.cuh", b"cuda_runtime.h", b"stdint.h")
    headers = (S*3)(header, b"#pragma once\n", b"#pragma once\ntypedef unsigned char uint8_t;\ntypedef unsigned long long uint64_t;\n")
    program = P()
    create = bind(lib, "nvrtcCreateProgram", ct.POINTER(P), S, S, I, ct.POINTER(S), ct.POINTER(S))
    source = source or HERE/"footprint.cu"
    check(create(ct.byref(program), source.read_bytes(), source.name.encode(), 3, headers, names), "nvrtcCreateProgram")
    try:
        options = (S*2)(b"--std=c++17", f"--gpu-architecture=compute_{arch}".encode())
        status = bind(lib,"nvrtcCompileProgram",P,I,ct.POINTER(S))(program,2,options)
        if status:
            size = Z()
            lib.nvrtcGetProgramLogSize(program,ct.byref(size))
            log = ct.create_string_buffer(size.value)
            lib.nvrtcGetProgramLog(program,log)
            raise RuntimeError(log.value.decode(errors="replace"))
        size = Z()
        check(lib.nvrtcGetPTXSize(program,ct.byref(size)), "nvrtcGetPTXSize")
        ptx = ct.create_string_buffer(size.value)
        check(lib.nvrtcGetPTX(program,ptx), "nvrtcGetPTX")
        return ptx
    finally:
        lib.nvrtcDestroyProgram(ct.byref(program))


def tiled_rings(polygon, shape, west, north, res):
    """Clip at cell edges for short per-thread loops. Cell centres never lie on cuts."""
    rows, cols = shape
    vertices, rings, parts, tiles = [], [0], [0], [0]
    for row in range(0,rows,TILE_WIDTH):
        for col in range(0,cols,TILE_WIDTH):
            x, y = west+col*res, north-row*res
            tile = shapely.box(x,y-TILE_WIDTH*res,x+TILE_WIDTH*res,y)
            for part in shapely.get_parts(shapely.intersection(polygon,tile)):
                if part.geom_type != "Polygon" or part.is_empty:
                    continue
                for ring in [part.exterior,*part.interiors]:
                    coords = np.asarray(ring.coords, dtype=np.float64)[:,:2]
                    vertices.append(coords)
                    rings.append(rings[-1]+len(coords))
                parts.append(len(rings)-1)
            tiles.append(len(parts)-1)
    return [np.ascontiguousarray(np.concatenate(vertices)), *(np.asarray(a,np.int32) for a in (rings,parts,tiles))]


def make_masks(polygons, shape, west, north, resolution):
    lib = ct.WinDLL("nvcuda.dll") if os.name == "nt" else ct.CDLL("libcuda.so.1")
    check(lib.cuInit(0),"cuInit")
    device = I()
    check(lib.cuDeviceGet(ct.byref(device),0),"cuDeviceGet")
    major, minor = I(), I()
    check(lib.cuDeviceComputeCapability(ct.byref(major),ct.byref(minor),device),"cuDeviceComputeCapability")
    masks = []
    with ExitStack() as stack:
        ptx = compile_ptx(compiler(stack), f"{major.value}{minor.value}")
        ctx = P()
        check(lib.cuDevicePrimaryCtxRetain(ct.byref(ctx),device),"cuDevicePrimaryCtxRetain")
        stack.callback(lib.cuDevicePrimaryCtxRelease_v2,device)
        check(lib.cuCtxPushCurrent_v2(ctx),"cuCtxPushCurrent")
        stack.callback(lib.cuCtxPopCurrent_v2,ct.byref(P()))
        module, kernel = P(), P()
        check(lib.cuModuleLoadData(ct.byref(module),ptx),"cuModuleLoadData")
        stack.callback(lib.cuModuleUnload,module)
        check(lib.cuModuleGetFunction(ct.byref(kernel),module,b"footprint"),"cuModuleGetFunction")
        alloc = bind(lib,"cuMemAlloc_v2",ct.POINTER(U64),Z)
        free = bind(lib,"cuMemFree_v2",U64)
        upload = bind(lib,"cuMemcpyHtoD_v2",U64,P,Z)
        download = bind(lib,"cuMemcpyDtoH_v2",P,U64,Z)
        launch = bind(lib,"cuLaunchKernel",P,I,I,I,I,I,I,I,P,ct.POINTER(P),P)
        rows, cols = shape
        for polygon in polygons:
            arrays = tiled_rings(polygon,shape,west,north,resolution)
            output = np.empty(shape, dtype=np.uint8)
            with ExitStack() as buffers:
                pointers = []
                for a in [*arrays,output]:
                    ptr = U64()
                    check(alloc(ct.byref(ptr),a.nbytes),"cuMemAlloc")
                    buffers.callback(free,ptr)
                    if a is not output:
                        check(upload(ptr,a.ctypes.data,a.nbytes),"cuMemcpyHtoD")
                    pointers.append(ptr)
                args = [*pointers,I(cols),I(rows),I(TILE_WIDTH),ct.c_double(west),ct.c_double(north),ct.c_double(resolution)]
                argv = (P*len(args))(*(ct.cast(ct.byref(a),P) for a in args))
                check(launch(kernel,(cols+15)//16,(rows+15)//16,1,16,16,1,0,None,argv,None),"cuLaunchKernel")
                check(lib.cuCtxSynchronize(),"cuCtxSynchronize")
                check(download(output.ctypes.data,pointers[-1],output.nbytes),"cuMemcpyDtoH")
            masks.append(output.astype(bool))
    return masks, "CUDA GPU"
