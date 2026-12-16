"""Replaceable semantic-segmentation backends for reference-image layouts."""

import os

import bpy
import numpy as np

MAX_PROCESS_DIM = 384
MASK_CLASSES = ('building', 'road', 'park', 'water')
MASK_FILENAMES = {
    'building': ('building.png', 'buildings.png', 'building_mask.png'),
    'road': ('road.png', 'roads.png', 'road_mask.png'),
    'park': ('park.png', 'green.png', 'park_mask.png'),
    'water': ('water.png', 'water_mask.png'),
}

BACKENDS = {}


def register_backend(name, function):
    key = str(name).strip().upper()
    if not key or not callable(function):
        raise ValueError('语义分割后端名称或回调无效')
    BACKENDS[key] = function
    return function


def _decimate(size, limit):
    if size <= limit:
        return np.arange(size)
    return np.unique(np.linspace(0, size - 1, limit).astype(np.int64))


def _majority(mask):
    if not mask.any():
        return mask
    acc = np.zeros(mask.shape, dtype=np.int16)
    padded = np.pad(mask.astype(np.int16), 1)
    height, width = mask.shape
    for dy in range(3):
        for dx in range(3):
            acc += padded[dy:dy + height, dx:dx + width]
    return acc >= 5


def _threshold_backend(rgb, rows, cols, settings, _context=None):
    projected = rgb[np.ix_(rows, cols)]
    r = projected[..., 0]
    g = projected[..., 1]
    b = projected[..., 2]
    brightness = 0.2126 * r + 0.7152 * g + 0.0722 * b
    saturation = projected.max(axis=-1) - projected.min(axis=-1)
    if settings.plan_style == 'FIGURE':
        building = (brightness < settings.plan_fg_dark_threshold) & (saturation < 0.65)
        park = np.zeros_like(building)
        water = np.zeros_like(building)
        road = np.zeros_like(building)
    else:
        background = (brightness > settings.plan_bg_threshold) & (saturation < 0.13)
        park = (g > r * 1.06) & (g > b * 0.94) & (g > 0.12)
        water = (b > r * 1.15) & (b > g * 1.05) & (b > 0.16) & ~park
        road = (
            (saturation < 0.13)
            & (brightness > 0.18)
            & (brightness < 0.68)
            & ~background
            & ~park
            & ~water
        )
        building = ~(background | park | water | road)
    building = _majority(building)
    road = _majority(road)
    return {
        'building': building,
        'road': road,
        'park': park,
        'water': water,
        'brightness': brightness,
        'rows': rows,
        'cols': cols,
        'backend': 'THRESHOLD',
        'backend_info': 'RGB 阈值 / Otsu 校正',
    }


register_backend('THRESHOLD', _threshold_backend)


def _read_mask(path):
    image = bpy.data.images.load(path, check_existing=False)
    try:
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ValueError('掩膜尺寸无效')
        raw = np.empty(width * height * 4, dtype=np.float32)
        try:
            image.pixels.foreach_get(raw)
        except Exception:
            raw[:] = np.asarray(image.pixels[:], dtype=np.float32)
        rgba = raw.reshape(height, width, 4)
        luminance = (
            0.2126 * rgba[..., 0] + 0.7152 * rgba[..., 1] + 0.0722 * rgba[..., 2]
        )
        active = (rgba[..., 3] > 0.05) & (luminance > 0.18)
        return active
    finally:
        bpy.data.images.remove(image)


def _mask_path(directory, class_name):
    for filename in MASK_FILENAMES[class_name]:
        path = os.path.join(directory, filename)
        if os.path.isfile(path):
            return path
    return ''


def _sample_mask(mask, rows, cols):
    height, width = mask.shape
    row_index = np.clip(
        np.rint(np.asarray(rows, dtype=np.float64) * max(height - 1, 1)
                / max(len(rows) - 1, 1)).astype(np.int64),
        0, height - 1,
    )
    col_index = np.clip(
        np.rint(np.asarray(cols, dtype=np.float64) * max(width - 1, 1)
                / max(len(cols) - 1, 1)).astype(np.int64),
        0, width - 1,
    )
    return mask[np.ix_(row_index, col_index)]


def _mask_files_backend(rgb, rows, cols, settings, _context=None):
    directory = bpy.path.abspath(settings.segmentation_mask_dir or '')
    if not directory or not os.path.isdir(directory):
        raise ValueError('外部语义掩膜目录不存在')
    masks = {}
    missing = []
    for class_name in MASK_CLASSES:
        path = _mask_path(directory, class_name)
        if not path:
            missing.append('/'.join(MASK_FILENAMES[class_name]))
            masks[class_name] = np.zeros((len(rows), len(cols)), dtype=bool)
            continue
        masks[class_name] = _sample_mask(_read_mask(path), rows, cols)
    if not masks['building'].any():
        raise ValueError('外部 building 掩膜为空或缺失')
    projected = rgb[np.ix_(rows, cols)]
    brightness = (
        0.2126 * projected[..., 0]
        + 0.7152 * projected[..., 1]
        + 0.0722 * projected[..., 2]
    )
    masks['brightness'] = brightness
    masks['rows'] = rows
    masks['cols'] = cols
    masks['backend'] = 'MASK_FILES'
    masks['backend_info'] = (
        f'外部掩膜：{os.path.basename(directory)}'
        + (f'；缺少 {len(missing)} 类' if missing else '')
    )
    masks['missing_masks'] = missing
    return masks


register_backend('MASK_FILES', _mask_files_backend)


def classify(rgb, width, height, settings, context=None):
    backend_name = str(getattr(settings, 'segmentation_backend', 'THRESHOLD') or 'THRESHOLD').upper()
    backend = BACKENDS.get(backend_name)
    if backend is None:
        raise ValueError(f'未知语义分割后端：{backend_name}')
    rows = _decimate(int(height), MAX_PROCESS_DIM)
    cols = _decimate(int(width), MAX_PROCESS_DIM)
    return backend(np.asarray(rgb, dtype=np.float64), rows, cols, settings, context)


def backend_items():
    labels = {
        'THRESHOLD': 'RGB 阈值 / Otsu（内置）',
        'MASK_FILES': '外部语义掩膜 PNG/JPG/TIFF',
    }
    return [(name, labels.get(name, name), '') for name in sorted(BACKENDS)]
