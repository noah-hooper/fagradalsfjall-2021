# Fagradalsfjall 2021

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

## Rebuild

Python, the packages in *requirements.txt*, and an NVIDIA driver with the CUDA runtime compiler (NVRTC) are required for the GPU build. cuGeo classifies grid cells against the dated lava outlines. Raster alignment, elevation differencing and volume sums run on the CPU.

Download the three version 1.2 archives into a local **downloads/** directory. Run these commands in PowerShell from the repository root. [Survey archives](https://doi.org/10.5281/zenodo.7866738)

```powershell
Expand-Archive .\downloads\outlines_pedersen_etal2022_v12.zip -DestinationPath .\data
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python reconstruct.py --dem-zip .\downloads\dems_pedersen_etal2022.zip --ortho-zip .\downloads\orthoimages_pedersen_etal2022.zip
```

The build writes the viewer and CSV to **output/**. Use `--backend cpu` for a GEOS-only build, or `--verify-cpu` to compare the GPU classifications against GEOS. [Reconstruction methods](docs/methods.md)

## References

Pedersen, G. B. M., et al. (2022). Volume, effusion rate, and lava transport during the 2021 Fagradalsfjall eruption: Results from near real-time photogrammetric monitoring. *Geophysical Research Letters*, **49**(13), e2021GL097125. [Paper](https://doi.org/10.1029/2021GL097125)

Pedersen, G. B. M., et al. (2022). *Digital elevation models, orthoimages and lava outlines of the 2021 Fagradalsfjall eruption: Results from near real-time photogrammetric monitoring* (v1.2). Zenodo. The viewer’s maps, photographs and elevation profiles are derived from these surveys. [Dataset](https://doi.org/10.5281/zenodo.7866738) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

The GPU footprint classifier uses the NVIDIA cuGeo Geometry device API. [Upstream project](https://github.com/NVIDIA/cugeo) · [Third-party notices](vendor/NOTICE)
