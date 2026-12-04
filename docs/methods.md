# Reconstruction methods

- The common 2 m grid uses ISN93, EPSG:3057. Raster elevations are metres above the reference ellipsoid. Bilinear resampling aligns the subpixel differences in the original grid origins. Tile boundaries for the spatial query lie between cell centres.
- Each date’s DEM is adjusted by the median difference from pre-eruption terrain on valid cells more than 30 m outside the combined outlines through the date of that survey. The attached CSV records each offset.
- **Gold** marks the later footprint outside the earlier outline. Volume on this ground is the sum of the later elevation minus pre-eruption elevation, multiplied by 4 m² per valid cell.
- **Red** shows net rise in the common footprint, calculated between consecutive surveyed surfaces. Blue shows lowering. Gray indicates changes smaller than the display threshold. The threshold is the absolute median plus 1.96 times the normalized median absolute deviation of the off-flow differences. It is an empirical display rule. All signed differences enter the volume calculation.
- Earlier-only slivers are reported separately in the CSV. Unmeasured values remain missing. These bulk-surface measurements alone cannot distinguish stacked flows from inflation.
- The Geldingadalir profile runs west to east along northing 380201 m from easting 338651 m to 339851 m. It samples the same 2 m grid at 4 m intervals. Custom lines sample the 10 m display grid at the nearest cell, with elevations stored to 0.1 m. Cross-sections retain gaps. The map images are downsampled for display. Measurements use the full-resolution data.

## Display

The 3D mesh samples the terrain at approximately 30 m spacing and uses 2× vertical exaggeration. Off-flow terrain uses the pre-eruption DEM. Inside the outline, a spatial median and checks against nearby surveys reduce isolated elevation spikes in the display. The volume sums use the 2 m surfaces.

Aerial previews use off-flow ground visible in overlapping flights to balance tones. The 26 June flight anchors the color adjustment. Shaded relief fills gaps in camera coverage. The surface-change layer compares neighboring DEM surveys. Layers with photography compare neighboring flights.

## Survey provenance

The CSV includes three monitoring estimates with the reconstruction. The April estimate exceeds our DEM sum. The reason is unresolved. [April report](https://volcano.si.edu/showreport.cfm?gvpvar=GVP.WVAR20210421-371032) · [June and September table](https://volcano.si.edu/volcano.cfm?vn=371032&vtab=Eruptions)

The authors identify the archive coordinates as ISN93. The April 28 outline lacks a CRS tag. Its raw coordinates overlap more than 95% of the smaller outline area on either side, a condition the reconstruction verifies. Early surveys had floating reference frames. Removing a median vertical offset leaves uncertainty in their horizontal alignment. Phase boundaries follow Pedersen et al. (2022). On 5 April the 10:10 and 14:16 UTC flights bracket the new fissure opening around noon. [5 April monitoring report](https://volcano.si.edu/showreport.cfm?wvar=GVP.WVAR20210331-371032)
