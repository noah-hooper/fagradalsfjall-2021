#!/usr/bin/env bash
# Run from the unpacked v2 project. The argument is the survey archive directory.
set -euo pipefail
project=$(cd "$(dirname "$0")" && pwd)
archive_dir=${1:-"$project/downloads"}
if (( $# > 2 )) || [[ -n "${2:-}" && "$2" != "--check" ]]; then
    echo "Usage: bash run-wsl.sh [archive-directory] [--check]" >&2
    exit 2
fi
dem="$archive_dir/dems_pedersen_etal2022.zip"
ortho="$archive_dir/orthoimages_pedersen_etal2022.zip"
for file in "$dem" "$ortho"; do
    [[ -r "$file" ]] || { echo "Could not read $file" >&2; exit 1; }
done
revision=d0a34a048af674127f75e24915722771f4b40e98
cache="${XDG_CACHE_HOME:-$HOME/.cache}/fagradalsfjall/$revision"
python=${CUGEO_PYTHON:-"$cache/venv/bin/python"}
if [[ -z "${CUGEO_PYTHON:-}" ]]; then
    export PATH="$HOME/.cargo/bin:${CUDA_HOME:-/usr/local/cuda}/bin:$PATH"
    for cmd in git python3 nvcc cargo cc pkg-config; do
        command -v "$cmd" >/dev/null || { echo "Missing $cmd. See docs/wsl.md for the build prerequisites." >&2; exit 1; }
    done
    pkg-config --atleast-version=9.4 proj || { echo "Install PROJ 9.4+ and its development files." >&2; exit 1; }
    if ! nvcc --version | grep -q 'release 13\.'; then
        echo "This build targets the CUDA 13 toolkit. Set CUDA_HOME to its installation directory." >&2
        exit 1
    fi
    mkdir -p "$cache"
    [[ -x "$python" ]] || python3 -m venv "$cache/venv"
    export PATH="$cache/venv/bin:$PATH"
    if ! "$python" -c 'from cugeo.raster import Affine; import cupy' 2>/dev/null; then
        src="$cache/cugeo"
        if [[ ! -e "$src/.git" ]]; then
            git init --quiet "$src"
        fi
        if ! git -C "$src" cat-file -e "$revision^{commit}" 2>/dev/null; then
            git -C "$src" fetch --depth=1 https://github.com/NVIDIA/cugeo.git "$revision"
        fi
        git -C "$src" checkout --quiet --detach "$revision"
        "$python" -m pip install uv 'setuptools>=77' wheel 'numpy>=2' 'affine>=3.0.1,<3.1'
        export CUDACXX="$(command -v nvcc)"
        export CUDA_HOME="${CUDA_HOME:-$(dirname "$(dirname "$(readlink -f "$CUDACXX")")")}"
        # GCC needs an unversioned libcuda.so to resolve cuGeo's -lcuda.
        # Prefer the WSL driver. A toolkit stub is suitable for linking only.
        for driver_dir in /usr/lib/wsl/lib "$CUDA_HOME/lib64/stubs" "$CUDA_HOME/targets/x86_64-linux/lib/stubs"; do
            if [[ -r "$driver_dir/libcuda.so" ]]; then
                export LIBRARY_PATH="$driver_dir${LIBRARY_PATH:+:$LIBRARY_PATH}"
                break
            fi
        done
        if ! printf '%s\n' 'extern int cuInit(unsigned); int main(void) { return cuInit(0); }' |
                cc -x c - -o /dev/null -lcuda; then
            echo "Could not link libcuda.so. Set LIBRARY_PATH to its directory and retry." >&2
            exit 1
        fi
        CUGEO_PROJ_BUILD_CUDA=1 CUGEO_PROJ_CUDA_MAJOR=13 \
            uv pip install --python "$python" --no-build-isolation "$src/cugeo-proj[cu13]"
        uv pip install --python "$python" 'cuda-python>=13,<14'
        ( cd "$src/cugeo-raster" && CUGEO_RASTER_BUILD_CUDA=1 uv run ../tools/proj_install.py install "$python" . )
    fi
    "$python" -m pip install -r "$project/requirements.txt"
fi
if [[ -z "${CUGEO_NVRTC:-}" ]]; then
    for lib in "${CUDA_HOME:-/usr/local/cuda}"/lib64/libnvrtc.so*; do
        if [[ -f "$lib" ]]; then export CUGEO_NVRTC="$lib"; break; fi
    done
fi
export PYTHONUNBUFFERED=1
if [[ "${2:-}" == "--check" ]]; then
    printf 'Checking all dated surfaces and lava margins on the GPU.\n'
    "$python" "$project/validate_rasters.py" --dem-zip "$dem" --raster-engine cugeo \
        --report "$project/output-cugeo/alignment-check.json"
fi
printf 'Building the offline viewer with cuGeo Geometry, cuGeo Raster and CuPy.\n'
"$python" "$project/reconstruct.py" --raster-engine cugeo --dem-zip "$dem" --ortho-zip "$ortho" \
    --output "$project/output-cugeo"
printf 'Viewer: %s/output-cugeo/Fagradalsfjall.html\n' "$project"
