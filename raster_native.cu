// Explicit Windows alternative to the cuGeo Raster Linux build.
// Cell centres, double-precision weights, Float32 elevations, NaN for no observation.
extern "C" __global__ void warp(const float* src, float* dst, int sw, int sh, int w, int h,
                               double originX, double originY, double dx, double dy) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= w*h) return;
    double px = originX + (i%w + 0.5)*dx, py = originY + (i/w + 0.5)*dy;
    dst[i] = nanf("");
    if (px < 0 || py < 0 || px >= sw || py >= sh || !isfinite(src[int(py)*sw+int(px)])) return;
    double x = px-0.5, y = py-0.5;
    int x0 = int(floor(x)), y0 = int(floor(y));
    double fx=x-x0, fy=y-y0, sum=0, weights=0;
    for (int row=0;row<2;row++) for (int col=0;col<2;col++) {
        int sx=x0+col, sy=y0+row;
        if (sx<0 || sy<0 || sx>=sw || sy>=sh) continue;
        float z=src[sy*sw+sx];
        if (!isfinite(z)) continue;
        double weight=(col?fx:1-fx)*(row?fy:1-fy);
        sum+=weight*z; weights+=weight;
    }
    if (weights>0) dst[i]=float(sum/weights);
}

extern "C" __global__ void difference(const float* a, const float* b, float offset, float* out, int n) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if (i<n) out[i]=a[i]-(b?b[i]:offset);
}

// Each launch reduces one category (new, shared or total). Counts are exact;
// Float64 accumulation preserves small negative changes in the signed volume.
__device__ void reduce3(double count,double valid,double sum,double* out) {
    __shared__ double rows[3][256];
    int t=threadIdx.x;
    rows[0][t]=count;rows[1][t]=valid;rows[2][t]=sum;
    __syncthreads();
    for(int stride=128;stride;stride/=2) {
        if(t<stride) for(int k=0;k<3;k++)rows[k][t]+=rows[k][t+stride];
        __syncthreads();
    }
    if(t==0)for(int k=0;k<3;k++)out[3*blockIdx.x+k]=rows[k][0];
}
extern "C" __global__ void measure(const float* z,const unsigned char* mask,int n,double* chunks) {
    double count=0,valid=0,sum=0;
    for(int i=blockIdx.x*blockDim.x+threadIdx.x;i<n;i+=gridDim.x*blockDim.x) {
        if(!mask[i]) continue;
        count++;
        if(isfinite(z[i])) {valid++;sum+=double(z[i]);}
    }
    reduce3(count,valid,sum,chunks);
}
extern "C" __global__ void finish(const double* chunks,int blocks,double* total) {
    double count=0,valid=0,sum=0;
    for(int i=threadIdx.x;i<blocks;i+=blockDim.x){
        count+=chunks[3*i];valid+=chunks[3*i+1];sum+=chunks[3*i+2];
    }
    reduce3(count,valid,sum,total);
}

// Four bytewise histograms select an exact Float32 order statistic. Only
// the 256 counters cross back to the host for each rank-selection step.
extern "C" __global__ void histogram(const float* z,const unsigned char* mask,int n,
                 int deviation,float centre,unsigned int prefix,unsigned int known,int shift,unsigned int* counts) {
    __shared__ unsigned int bins[256];
    int t=threadIdx.x;bins[t]=0;__syncthreads();
    for(int i=blockIdx.x*blockDim.x+t;i<n;i+=gridDim.x*blockDim.x) {
        float value=z[i];
        if(!mask[i]||!isfinite(value))continue;
        if(deviation)value=fabsf(value-centre);
        unsigned int bits=__float_as_uint(value);
        unsigned int key=bits^((bits>>31)?0xffffffffU:0x80000000U);
        if((key&known)==prefix)atomicAdd(bins+((key>>shift)&255U),1U);
    }
    __syncthreads();
    if(bins[t])atomicAdd(counts+t,bins[t]);
}
