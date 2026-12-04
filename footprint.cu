#include "ring_classification.cuh"
using cugeo::geometry::cuda::device::classify_ring_binary64;
using cugeo::geometry::cuda::device::PointLocation;

struct Vertices {
    const double2 *xy;
    __device__ double2 operator()(uint64_t i) const { return xy[i]; }
};

extern "C" __global__ void footprint(
    const double2 *xy, const int *ring_starts, const int *part_starts,
    const int *tile_starts, unsigned char *out, int cols, int rows,
    int tile_width, double west, double north, double spacing) {
    int col = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (col >= cols || row >= rows) return;
    int across = (cols + tile_width - 1) / tile_width;
    int tile = (row / tile_width) * across + col / tile_width;
    double x = west + (col + 0.5) * spacing;
    double y = north - (row + 0.5) * spacing;
    bool covered = false;
    for (int part = tile_starts[tile]; part < tile_starts[tile+1] && !covered; ++part) {
        int shell = part_starts[part];
        for (int ring = shell; ring < part_starts[part+1]; ++ring) {
            int start = ring_starts[ring];
            auto loc = classify_ring_binary64(ring_starts[ring+1] - start, Vertices{xy+start}, x, y);
            if (loc == PointLocation::boundary) { covered = true; break; }
            if (ring == shell) {
                covered = loc == PointLocation::interior;
                if (!covered) break;
            } else if (loc == PointLocation::interior) { covered = false; break; }
        }
    }
    out[row*cols + col] = covered;
}
