# Fagradalsfjall 2021 | v2

When did lava cover new ground, and when did it thicken within an existing flow? This offline viewer follows the 2021 Fagradalsfjall eruption in Iceland through 30 elevation surveys and 24 aerial mosaics. Scrub through the eruption, orbit the terrain, or draw cross-sections across a valley to follow its changing elevation.

![Aerial photograph of the lava field and surrounding valleys draped over the 3D terrain](docs/terrain.jpg)

*3 May 2021, 15:45 UTC. Aerial mosaic and elevations from Pedersen et al. (2022), with 2× vertical exaggeration.*

## Open the viewer

After cloning or downloading the repository, open **output/Fagradalsfjall.html** in a desktop browser. The file includes the surveys and runs offline. The interval measurements are in **output/survey_metrics.csv**.

| View | What it shows |
| --- | --- |
| Aerial photo | The 24 photographed flights, with optional highlighting of newly covered ground |
| Surface change | New ground in gold, thickening on earlier lava in red, and lowering in blue across 30 surveys |
| Photo + change | The same change colors inside the later lava outline and that flight’s photograph around it |

Select **Draw section** and drag between two points. The profiles update during playback. In **3D terrain**, drag to orbit, right-drag to pan, and scroll to zoom. **Fullscreen** puts the terrain beside the timeline and profiles.

## GPU reconstruction

Each survey covers a grid of 2,325 by 2,225 cells. NVIDIA cuGeo Geometry classifies every cell centre against each dated lava polygon, including its holes. All surveys already use ISN93 (EPSG:3057). Aligning their different pixel origins is enough to compare elevations at the same locations.

| Operation | Packaged Linux / WSL run | Native Windows alternative |
| --- | --- | --- |
| Lava footprint at 2 m resolution | NVIDIA cuGeo Geometry CUDA device API | Same |
| Alignment of 31 elevation grids | NVIDIA cuGeo Raster bilinear warp on CuPy arrays | Project CUDA resampling kernel |
| Vertical offsets, signed elevation differences and masked volume sums | CuPy on GPU | Project CUDA kernels |
| GeoTIFF decoding and aerial-photo preparation | Rasterio/GDAL with the original archive masks and average resampling | Same |
| Camera, playback and cross-sections | Browser JavaScript and WebGL | Same |

The packaged viewer was built in Ubuntu on WSL 2 with cuGeo Geometry, cuGeo Raster and CuPy. The viewer footer, survey CSV and [processing record](output/processing.json) identify the engines used for this release.

## Rebuild all dates

The project includes the geometry and acquisition times of all 30 published outlines. Download the DEM ZIP and, for the photographic layers, the orthoimage ZIP from the v1.2 dataset. Keep both compressed. Earth-surface measurements use the original 2 m grids. [Survey archives](https://doi.org/10.5281/zenodo.7866738)

**Linux or WSL 2.** For the official cuGeo Raster backend, put the extracted project beside the two archives and run the following from its root. The launcher prepares the environment and writes the viewer under **output-cugeo/**. [Ubuntu setup and prerequisites](docs/wsl.md)

```bash
bash run-wsl.sh ..
```

With an existing CUDA-enabled cuGeo Raster environment, run the builder directly.

```bash
python reconstruct.py --raster-engine cugeo --dem-zip ../dems_pedersen_etal2022.zip --ortho-zip ../orthoimages_pedersen_etal2022.zip --output output-cugeo
```

**Native Windows.** With an NVIDIA driver and NVRTC available, run the following from the extracted project. The compiler is discovered through CUDA_PATH or a compatible local MATLAB installation. CUGEO_NVRTC can select a specific NVRTC DLL.

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python reconstruct.py --raster-engine cuda-native --dem-zip ..\dems_pedersen_etal2022.zip --ortho-zip ..\orthoimages_pedersen_etal2022.zip --output output-windows
```

Omit --ortho-zip for a DEM-only build. The optional --verify-cpu switch checks every cuGeo geometry label with GEOS. For the original raster processing use --raster-engine reference. [Measurement and display methods](docs/methods.md)

## Validation

All 30 survey records in the packaged cuGeo Raster run matched the native Windows results in every field except the engine name. The volume estimates for all 24 photographic intervals also matched. In a separate Windows check against GDAL, all 76,744,843 valid aligned elevations and the coverage masks matched exactly. [Windows per-grid results](output/alignment-check.json) · [Release and reference comparisons](output/validation.json)

## References

Pedersen, G. B. M., et al. (2022). Volume, effusion rate, and lava transport during the 2021 Fagradalsfjall eruption: Results from near real-time photogrammetric monitoring. *Geophysical Research Letters*, **49**(13), e2021GL097125. [Paper](https://doi.org/10.1029/2021GL097125)

Pedersen, G. B. M., et al. (2022). *Digital elevation models, orthoimages and lava outlines of the 2021 Fagradalsfjall eruption: Results from near real-time photogrammetric monitoring* (v1.2). Zenodo. The viewer’s maps, photographs and elevation profiles are derived from these surveys. [Dataset](https://doi.org/10.5281/zenodo.7866738) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

The GPU footprint classifier uses the NVIDIA cuGeo Geometry device API. [Upstream project](https://github.com/NVIDIA/cugeo) · [Third-party notices](vendor/NOTICE)
