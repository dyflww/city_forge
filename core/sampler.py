import math

import numpy as np


def smooth_heights(heights, iterations):
    arr = np.asarray(heights, dtype=np.float64)
    for _ in range(max(0, int(iterations))):
        padded = np.pad(arr, 1, mode='edge')
        arr = (
            padded[:-2, 1:-1] + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]
            + padded[1:-1, 1:-1] * 2.0
        ) / 6.0
    return arr


def prepare_heights(values, mode='AUTO', max_elevation=100.0, z_scale=1.0, base_height=0.0,
                    zero_base=True, invert=False, smooth=0):
    arr = np.asarray(values, dtype=np.float64)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.size == 0:
        return arr
    lo = float(arr.min())
    hi = float(arr.max())
    if mode == 'NORMALIZED' or (mode == 'AUTO' and hi <= 2.0 and hi > lo):
        arr = (arr - lo) / (hi - lo) if hi > lo else np.zeros_like(arr)
        arr = arr * float(max_elevation)
    arr = arr * float(z_scale)
    if zero_base:
        arr = arr - float(arr.min())
    arr = arr + float(base_height)
    if invert:
        arr = float(arr.max()) + float(arr.min()) - arr
    return smooth_heights(arr, smooth)


class TerrainData:
    def __init__(self, heights, width, depth, source='', info=''):
        self.heights = np.asarray(heights, dtype=np.float64)
        self.ny, self.nx = self.heights.shape
        self.width = float(width)
        self.depth = float(depth)
        self.x0 = -self.width / 2.0
        self.y0 = -self.depth / 2.0
        self.dx = self.width / max(self.nx - 1, 1)
        self.dy = self.depth / max(self.ny - 1, 1)
        self.source = source
        self.info = info

    def bounds(self):
        return self.x0, self.x0 + self.width, self.y0, self.y0 + self.depth

    def sample(self, x, y):
        xs = np.asarray(x, dtype=np.float64)
        ys = np.asarray(y, dtype=np.float64)
        gx = np.clip((xs - self.x0) / self.dx, 0.0, self.nx - 1)
        gy = np.clip((ys - self.y0) / self.dy, 0.0, self.ny - 1)
        i0 = np.floor(gx).astype(np.int64)
        j0 = np.floor(gy).astype(np.int64)
        i1 = np.minimum(i0 + 1, self.nx - 1)
        j1 = np.minimum(j0 + 1, self.ny - 1)
        fx = gx - i0
        fy = gy - j0
        h00 = self.heights[j0, i0]
        h10 = self.heights[j0, i1]
        h01 = self.heights[j1, i0]
        h11 = self.heights[j1, i1]
        top = h00 * (1.0 - fx) + h10 * fx
        bottom = h01 * (1.0 - fx) + h11 * fx
        return top * (1.0 - fy) + bottom * fy

    def grid(self, nx, ny=None):
        ny = nx if ny is None else ny
        xs = np.linspace(self.x0, self.x0 + self.width, int(nx))
        ys = np.linspace(self.y0, self.y0 + self.depth, int(ny))
        gx, gy = np.meshgrid(xs, ys)
        return xs, ys, self.sample(gx, gy)

    def median_bbox(self, xmin, xmax, ymin, ymax, samples=12):
        xs = np.linspace(min(xmin, xmax), max(xmin, xmax), samples)
        ys = np.linspace(min(ymin, ymax), max(ymin, ymax), samples)
        gx, gy = np.meshgrid(xs, ys)
        return float(np.median(self.sample(gx, gy)))

    def min_bbox(self, xmin, xmax, ymin, ymax, samples=12):
        xs = np.linspace(min(xmin, xmax), max(xmin, xmax), samples)
        ys = np.linspace(min(ymin, ymax), max(ymin, ymax), samples)
        gx, gy = np.meshgrid(xs, ys)
        return float(np.min(self.sample(gx, gy)))

    def max_bbox(self, xmin, xmax, ymin, ymax, samples=12):
        xs = np.linspace(min(xmin, xmax), max(xmin, xmax), samples)
        ys = np.linspace(min(ymin, ymax), max(ymin, ymax), samples)
        gx, gy = np.meshgrid(xs, ys)
        return float(np.max(self.sample(gx, gy)))

    def stats(self):
        return {
            'min': float(self.heights.min()),
            'max': float(self.heights.max()),
            'width': self.width,
            'depth': self.depth,
            'nx': self.nx,
            'ny': self.ny,
        }


def meters_per_degree_lat():
    return 110540.0


def meters_per_degree_lon(lat):
    return 111320.0 * max(0.05, math.cos(math.radians(lat)))
