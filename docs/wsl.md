# Build with cuGeo Raster in Ubuntu on WSL 2

Ubuntu can use the NVIDIA driver already installed on Windows. In Ubuntu, check the GPU and compiler separately. The first command reports the GPU name. The second reports the Linux CUDA toolkit version. [NVIDIA CUDA on WSL guide](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

```bash
/usr/lib/wsl/lib/nvidia-smi --query-gpu=name --format=csv,noheader
/usr/local/cuda/bin/nvcc --version
```

### One-time setup

The launcher targets CUDA 13 on x86-64 Linux. It builds the pinned NVIDIA cuGeo Raster and cuGeo Proj source in a user-owned cache. The build requires Python 3.11+, a CUDA 13 toolkit including NVRTC, a C/C++ compiler, PROJ 9.4+ with its database, libtiff, and Rust with Cargo. NVIDIA specifies Rust 1.85.1 for this source revision. [NVIDIA build requirements](https://github.com/NVIDIA/cugeo/blob/d0a34a048af674127f75e24915722771f4b40e98/cugeo-raster/README.md#requirements-and-installation)

On Ubuntu 24.04 the base development packages can be installed with

```bash
sudo apt update
sudo apt install build-essential cmake ninja-build pkg-config git python3-venv python3-dev libproj-dev proj-data libtiff-dev curl
```

If the CUDA toolkit is missing, follow NVIDIA's network-repository instructions for **Linux → x86_64 → Ubuntu → 24.04** and install the **toolkit-only** package for CUDA 13 supported by your Windows driver. The driver version shown by `nvidia-smi` and the toolkit version shown by `nvcc` are separate. A toolkit installed outside `/usr/local/cuda` can be selected with `export CUDA_HOME=/usr/local/cuda-13.2` using its actual directory. [NVIDIA toolkit downloads](https://developer.nvidia.com/cuda-downloads) · [WSL installation instructions](https://docs.nvidia.com/cuda/wsl-user-guide/index.html#installing-the-cuda-toolkit-packages)

If Cargo is missing, install rustup for Linux and select its documented toolchain.

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs -o /tmp/fagradalsfjall-rustup.sh
sh /tmp/fagradalsfjall-rustup.sh -y --profile minimal --default-toolchain 1.85.1
. "$HOME/.cargo/env"
```

### Run the reconstruction

Extract the project into the folder containing the DEM and orthoimage ZIPs. In Ubuntu, open the extracted project directory and run

```bash
bash run-wsl.sh ..
```

An absolute path to the two archives also works. The first run downloads and builds the Python packages in Linux. Open **output-cugeo/Fagradalsfjall.html** in Windows. **output-cugeo/processing.json** records the engines that actually ran.

If an earlier launcher reports `cannot find -lcuda`, GCC needs the directory containing the link-time `libcuda.so`. The current launcher looks in `/usr/lib/wsl/lib` and then the selected CUDA toolkit's stub directories. It checks the link before compiling cuGeo. All of these settings apply only during the build.

For an independent numerical check, run `bash run-wsl.sh .. --check`. This compares every surface, the thicknesses and changes on earlier lava against GDAL/NumPy, and the footprint membership against GEOS before building the viewer. To reuse an existing environment with cuGeo Raster, CuPy, NVRTC and the project's Python dependencies installed, set `CUGEO_PYTHON` to the absolute path of that environment's Python executable.

The bundled viewer in `output/` was generated with cuGeo Raster and CuPy on Ubuntu under WSL 2. The launcher writes local rebuilds to `output-cugeo/`.
