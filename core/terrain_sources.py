import gzip
import math
import os
import struct
import threading
import time
import urllib.request
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from .sampler import TerrainData, meters_per_degree_lat, meters_per_degree_lon, prepare_heights

SRTM_LAT_MIN = -56.0
SRTM_LAT_MAX = 60.0


def _geographic_geo(source, min_lon, min_lat, max_lon, max_lat):
    lon_center = (min_lon + max_lon) / 2.0
    lat_center = (min_lat + max_lat) / 2.0
    return {
        'source': source,
        'lat': lat_center,
        'lon': lon_center,
        'span_x': (max_lon - min_lon) * meters_per_degree_lon(lat_center),
        'span_y': (max_lat - min_lat) * meters_per_degree_lat(),
        'lat_min': min_lat,
        'lat_max': max_lat,
        'lon_min': min_lon,
        'lon_max': max_lon,
    }


def _read_image_luminance(path):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        try:
            img.colorspace_settings.name = 'Non-Color'
        except Exception:
            pass
        width, height = img.size
        if width <= 0 or height <= 0:
            raise ValueError("图片尺寸无效")
        buf = np.empty(width * height * 4, dtype=np.float32)
        try:
            img.pixels.foreach_get(buf)
        except Exception:
            buf[:] = np.asarray(img.pixels[:], dtype=np.float32)
        rgba = buf.reshape(height, width, 4)
        return (
            rgba[:, :, 0] * 0.2126 + rgba[:, :, 1] * 0.7152 + rgba[:, :, 2] * 0.0722
        ).astype(np.float64)
    finally:
        bpy.data.images.remove(img)


def load_heightmap(settings):
    if not settings.source_path:
        raise ValueError("请选择高度图文件")
    luminance = _read_image_luminance(bpy.path.abspath(settings.source_path))
    heights = prepare_heights(
        luminance,
        mode=settings.geotiff_z_mode,
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    info = f"高度图 {luminance.shape[1]}x{luminance.shape[0]}"
    return TerrainData(heights, settings.width, settings.depth, source='HEIGHTMAP', info=info)


_ASC_KEYS = {
    'ncols', 'nrows', 'xllcorner', 'yllcorner', 'xllcenter', 'yllcenter',
    'cellsize', 'nodata_value', 'dx', 'dy',
}


def _parse_asc(path):
    header = {}
    data_lines = []
    with open(path, 'r', errors='ignore') as handle:
        while True:
            line = handle.readline()
            if not line:
                break
            parts = line.strip().split()
            if not parts:
                continue
            key = parts[0].lower()
            if key in _ASC_KEYS and len(parts) >= 2:
                try:
                    header[key] = float(parts[1])
                    continue
                except ValueError:
                    pass
            data_lines.append(line)
            break
        data_lines.append(handle.read())
    text = ''.join(data_lines)
    ncols = int(header.get('ncols', 0))
    nrows = int(header.get('nrows', 0))
    if ncols <= 0 or nrows <= 0:
        raise ValueError("ASC 文件缺少 ncols / nrows 头信息")
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        values = np.fromstring(text, sep=' ')
    if values.size < ncols * nrows:
        values = np.asarray(text.split(), dtype=np.float64)
    if values.size < ncols * nrows:
        raise ValueError(f"ASC 数据量不足：需要 {ncols * nrows}，实际 {values.size}")
    data = values[:ncols * nrows].reshape(nrows, ncols)[::-1].astype(np.float64)
    nodata = header.get('nodata_value')
    if nodata is not None:
        data[np.isclose(data, nodata)] = np.nan
    if np.isnan(data).any():
        finite = data[np.isfinite(data)]
        data[np.isnan(data)] = float(finite.min()) if finite.size else 0.0
    cell = float(header.get('cellsize', header.get('dx', 1.0)))
    return data, ncols * cell, nrows * cell, header, cell


def load_asc(settings):
    if not settings.source_path:
        raise ValueError("请选择 ASC 文件")
    data, native_w, native_d, header, cell = _parse_asc(bpy.path.abspath(settings.source_path))
    width = settings.width if settings.use_custom_size else native_w
    depth = settings.depth if settings.use_custom_size else native_d
    heights = prepare_heights(
        data,
        mode='RAW',
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    info = f"ASC {data.shape[1]}x{data.shape[0]}，单元格 {cell:g} m"
    terrain_data = TerrainData(heights, width, depth, source='ASC', info=info)
    geo = _asc_geo(header, cell)
    if geo is not None:
        terrain_data.geo = geo
    return terrain_data


def _asc_geo(header, cell):
    ncols = int(header.get('ncols', 0))
    nrows = int(header.get('nrows', 0))
    if ncols <= 0 or nrows <= 0 or cell <= 0.0 or cell >= 0.01:
        return None
    if 'xllcorner' in header and 'yllcorner' in header:
        min_lon = float(header['xllcorner'])
        min_lat = float(header['yllcorner'])
    elif 'xllcenter' in header and 'yllcenter' in header:
        min_lon = float(header['xllcenter']) - cell * 0.5
        min_lat = float(header['yllcenter']) - cell * 0.5
    else:
        return None
    return _geographic_geo(
        'ASC', min_lon, min_lat,
        min_lon + ncols * cell, min_lat + nrows * cell,
    )


_TIFF_TYPE_SIZES = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4,
}


def read_tiff_tags(path):
    tags = {}
    try:
        with open(path, 'rb') as handle:
            head = handle.read(8)
            if head[:2] == b'II':
                endian = '<'
            elif head[:2] == b'MM':
                endian = '>'
            else:
                return tags
            magic = struct.unpack(endian + 'H', head[2:4])[0]
            if magic == 43:
                return tags
            offset = struct.unpack(endian + 'I', head[4:8])[0]
            if offset <= 0:
                return tags
            handle.seek(offset)
            count_raw = handle.read(2)
            if len(count_raw) < 2:
                return tags
            count = struct.unpack(endian + 'H', count_raw)[0]
            for _ in range(count):
                entry = handle.read(12)
                if len(entry) < 12:
                    break
                tag, typ, n = struct.unpack(endian + 'HHI', entry[:8])
                unit = _TIFF_TYPE_SIZES.get(typ, 0)
                size = unit * n
                if size <= 0:
                    continue
                raw = entry[8:12]
                if size <= 4:
                    payload = raw[:size]
                else:
                    value_offset = struct.unpack(endian + 'I', raw)[0]
                    current = handle.tell()
                    handle.seek(value_offset)
                    payload = handle.read(size)
                    handle.seek(current)
                if typ == 2:
                    value = payload.split(b'\0')[0].decode('ascii', 'ignore')
                elif typ == 3:
                    value = struct.unpack(endian + str(n) + 'H', payload[:2 * n])
                elif typ in (4, 13):
                    value = struct.unpack(endian + str(n) + 'I', payload[:4 * n])
                elif typ == 11:
                    value = struct.unpack(endian + str(n) + 'f', payload[:4 * n])
                elif typ == 12:
                    value = struct.unpack(endian + str(n) + 'd', payload[:8 * n])
                elif typ == 8:
                    value = struct.unpack(endian + str(n) + 'h', payload[:2 * n])
                elif typ == 9:
                    value = struct.unpack(endian + str(n) + 'i', payload[:4 * n])
                else:
                    value = payload
                tags[tag] = value
    except Exception as exc:
        print("[CityForge] TIFF 标签读取失败:", exc)
    return tags


def _geotiff_native_size(width_px, height_px, tags, settings):
    scale = tags.get(33550)
    tie = tags.get(33922)
    if not scale or len(scale) < 2:
        return settings.width, settings.depth, ""
    sx, sy = abs(float(scale[0])), abs(float(scale[1]))
    if sx <= 0 or sy <= 0:
        return settings.width, settings.depth, ""
    geographic = sx < 0.01 and sy < 0.01
    if geographic:
        lat = float(tie[4]) if tie and len(tie) >= 5 else 0.0
        width_m = width_px * sx * meters_per_degree_lon(lat)
        depth_m = height_px * sy * meters_per_degree_lat()
        info = f"地理坐标，约 {sx:.6f}° / 像素，中心纬度 {lat:.4f}"
    else:
        width_m = width_px * sx
        depth_m = height_px * sy
        info = f"投影坐标，像素 {sx:g} x {sy:g}"
    if settings.use_custom_size:
        return settings.width, settings.depth, info
    return width_m, depth_m, info


def load_geotiff(settings):
    if not settings.source_path:
        raise ValueError("请选择 GeoTIFF 文件")
    path = bpy.path.abspath(settings.source_path)
    values = _read_image_luminance(path)
    height_px, width_px = values.shape
    tags = read_tiff_tags(path)
    width, depth, geo_info = _geotiff_native_size(width_px, height_px, tags, settings)
    nodata = tags.get(42113)
    if isinstance(nodata, str) and nodata.strip():
        try:
            nodata_value = float(nodata.strip().split()[0])
            values[np.isclose(values, nodata_value)] = np.nan
        except Exception:
            pass
    if np.isnan(values).any():
        finite = values[np.isfinite(values)]
        values[np.isnan(values)] = float(finite.min()) if finite.size else 0.0
    heights = prepare_heights(
        values,
        mode=settings.geotiff_z_mode,
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    info = f"GeoTIFF {width_px}x{height_px}"
    if geo_info:
        info += "，" + geo_info
    terrain_data = TerrainData(heights, width, depth, source='GEOTIFF', info=info)
    geo = _geotiff_geo(tags, width_px, height_px)
    if geo is not None:
        terrain_data.geo = geo
    return terrain_data


def _geotiff_geo(tags, width_px, height_px):
    """Read WGS84 or WGS84/UTM GeoTIFF geolocation, including EPSG GeoKeys."""
    from .georef import geotiff_geo

    return geotiff_geo(tags, width_px, height_px)


def load_mesh(settings):
    obj = settings.mesh_object
    if obj is None or obj.type != 'MESH':
        raise ValueError("请选择用于采样地形的网格对象")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        if len(mesh.vertices) == 0:
            raise ValueError("源网格没有顶点")
        count = len(mesh.vertices)
        raw = np.empty(count * 3, dtype=np.float64)
        mesh.vertices.foreach_get('co', raw)
        local = raw.reshape(-1, 3)
        matrix = np.array(evaluated.matrix_world, dtype=np.float64)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        min_corner = world.min(axis=0)
        max_corner = world.max(axis=0)
        if settings.use_custom_size:
            width, depth = settings.width, settings.depth
            x_min, y_min = -width / 2.0, -depth / 2.0
        else:
            width = float(max_corner[0] - min_corner[0])
            depth = float(max_corner[1] - min_corner[1])
            x_min, y_min = float(min_corner[0]), float(min_corner[1])
        if width <= 0 or depth <= 0:
            raise ValueError("源网格在 XY 平面的尺寸为 0")
        polygons = [tuple(poly.vertices) for poly in mesh.polygons]
        bvh = BVHTree.FromPolygons(world.tolist(), polygons, all_triangles=False, epsilon=0.0)
    finally:
        evaluated.to_mesh_clear()
    sample_res = int(min(max(32, settings.resolution), 256))
    xs = np.linspace(x_min, x_min + width, sample_res)
    ys = np.linspace(y_min, y_min + depth, sample_res)
    heights = np.full((sample_res, sample_res), np.nan, dtype=np.float64)
    top = float(max_corner[2]) + max(10.0, depth * 0.1)
    direction = (0.0, 0.0, -1.0)
    for row, y in enumerate(ys):
        for col, x in enumerate(xs):
            hit, _normal, _index, _distance = bvh.ray_cast((float(x), float(y), top), direction)
            if hit is not None:
                heights[row, col] = float(hit[2])
    finite = heights[np.isfinite(heights)]
    if finite.size == 0:
        raise ValueError("射线没有命中源网格，请检查网格是否在 XY 平面之上")
    heights[np.isnan(heights)] = float(finite.min())
    heights = prepare_heights(
        heights,
        mode='RAW',
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    info = f"网格采样 {sample_res}x{sample_res}，尺寸 {width:.1f} x {depth:.1f} m"
    return TerrainData(heights, width, depth, source='MESH', info=info)


def _srtm_cache_dir(settings):
    from .prefs import get_prefs
    prefs = get_prefs()
    custom_dir = prefs.srtm_cache_dir if prefs else ''
    if custom_dir:
        path = bpy.path.abspath(custom_dir)
    else:
        try:
            path = bpy.utils.user_resource('DATAFILES', path='city_forge_dem', create=True)
        except TypeError:
            path = bpy.utils.user_resource('CACHE', path='city_forge_dem', create=True)
    os.makedirs(path, exist_ok=True)
    return path


def _srtm_tile_names(tile_lat, tile_lon):
    ns = 'N' if tile_lat >= 0 else 'S'
    ew = 'E' if tile_lon >= 0 else 'W'
    name = f"{ns}{abs(int(tile_lat)):02d}{ew}{abs(int(tile_lon)):03d}"
    folder = f"{ns}{abs(int(tile_lat)):02d}"
    return folder, name


def _srtm_download_if_missing(tile_lat, tile_lon, cache_dir, template='', timeout=12.0):
    """Download one SRTM tile; safe to call from a worker thread (no bpy use)."""
    folder, name = _srtm_tile_names(tile_lat, tile_lon)
    local_dir = os.path.join(cache_dir, folder)
    os.makedirs(local_dir, exist_ok=True)
    hgt_path = os.path.join(local_dir, name + '.hgt')
    if not os.path.exists(hgt_path):
        if '{name}' not in template:
            template = 'https://s3.amazonaws.com/elevation-tiles-prod/skadi/{folder}/{name}.hgt.gz'
        url = template.replace('{folder}', folder).replace('{name}', name)
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'CityForge/1.0'})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = gzip.decompress(response.read())
        except Exception as exc:
            raise RuntimeError(
                f"下载 SRTM 瓦片 {name} 失败：{exc}\n"
                f"可在偏好设置中更换下载源，或手动下载 {url} 并解压到 {hgt_path} 后重试。"
            )
        temp_path = hgt_path + f'.{os.getpid()}.{threading.get_ident()}.tmp'
        with open(temp_path, 'wb') as handle:
            handle.write(payload)
        os.replace(temp_path, hgt_path)
    return hgt_path


def _srtm_read_tile(tile_lat, tile_lon, cache_dir):
    folder, name = _srtm_tile_names(tile_lat, tile_lon)
    hgt_path = os.path.join(cache_dir, folder, name + '.hgt')
    with open(hgt_path, 'rb') as handle:
        payload = handle.read()
    if len(payload) < 2:
        raise RuntimeError(f"SRTM 瓦片 {name} 内容为空")
    side = int(round(math.sqrt(len(payload) / 2.0)))
    data = np.frombuffer(payload, dtype='>i2')
    if data.size != side * side:
        raise RuntimeError(f"SRTM 瓦片 {name} 尺寸异常：{len(payload)} 字节")
    data = data.reshape(side, side).astype(np.float64)
    data[data <= -32000] = np.nan
    return data


def _srtm_tile(tile_lat, tile_lon, cache_dir):
    from .prefs import get_prefs
    prefs = get_prefs()
    template = prefs.srtm_mirror if prefs and prefs.srtm_mirror else ''
    _srtm_download_if_missing(tile_lat, tile_lon, cache_dir, template)
    return _srtm_read_tile(tile_lat, tile_lon, cache_dir)


def _srtm_layout(settings):
    lat0 = float(settings.lat)
    lon0 = float(settings.lon)
    if lat0 < SRTM_LAT_MIN or lat0 > SRTM_LAT_MAX:
        raise ValueError("SRTM 覆盖范围为北纬 60° 至南纬 56°")
    span_x = float(settings.span_x)
    span_y = float(settings.span_y)
    res = int(min(max(16, settings.resolution), 512))
    lat_span_deg = span_y / meters_per_degree_lat()
    lon_span_deg = span_x / meters_per_degree_lon(lat0)
    lat_min, lat_max = lat0 - lat_span_deg / 2.0, lat0 + lat_span_deg / 2.0
    lon_min, lon_max = lon0 - lon_span_deg / 2.0, lon0 + lon_span_deg / 2.0
    tile_lat_min, tile_lat_max = math.floor(lat_min), math.floor(lat_max)
    tile_lon_min, tile_lon_max = math.floor(lon_min), math.floor(lon_max)
    keys = [
        (tile_lat, tile_lon)
        for tile_lat in range(tile_lat_min, tile_lat_max + 1)
        for tile_lon in range(tile_lon_min, tile_lon_max + 1)
    ]
    if any(tile_lat < int(SRTM_LAT_MIN) or tile_lat > int(SRTM_LAT_MAX) - 1 for tile_lat, _lon in keys):
        raise ValueError("选区超出 SRTM 覆盖范围（北纬 60° 至南纬 56°），请移动中心或缩小跨度")
    return {
        'lat0': lat0, 'lon0': lon0, 'span_x': span_x, 'span_y': span_y, 'res': res,
        'lat_min': lat_min, 'lat_max': lat_max, 'lon_min': lon_min, 'lon_max': lon_max,
        'tile_keys': keys,
    }


def srtm_plan(settings):
    """Return tile plan plus a thread-safe snapshot of download preferences."""
    layout = _srtm_layout(settings)
    cache_dir = _srtm_cache_dir(settings)
    from .prefs import get_prefs
    prefs = get_prefs()
    template = prefs.srtm_mirror if prefs and prefs.srtm_mirror else ''
    elevation_api_url = prefs.elevation_api_url.strip() if prefs else ''
    missing = []
    for tile_lat, tile_lon in layout['tile_keys']:
        folder, name = _srtm_tile_names(tile_lat, tile_lon)
        if not os.path.exists(os.path.join(cache_dir, folder, name + '.hgt')):
            missing.append((tile_lat, tile_lon))
    plan = dict(layout)
    plan.update({
        'cache_dir': cache_dir,
        'template': template,
        'elevation_api_url': elevation_api_url,
        'missing': missing,
    })
    return plan


def _open_meteo_grid(plan, updates=None, timeout=20.0):
    import json

    endpoint = plan.get('elevation_api_url', '').strip()
    endpoint = endpoint or 'https://api.open-meteo.com/v1/elevation'
    sample_res = min(int(plan['res']), 16)
    latitudes = np.linspace(plan['lat_min'], plan['lat_max'], sample_res)
    longitudes = np.linspace(plan['lon_min'], plan['lon_max'], sample_res)
    grid_lon, grid_lat = np.meshgrid(longitudes, latitudes)
    coordinates = list(zip(grid_lat.ravel(), grid_lon.ravel()))
    values = np.empty(len(coordinates), dtype=np.float64)
    chunk_size = 16
    chunks = [coordinates[i:i + chunk_size] for i in range(0, len(coordinates), chunk_size)]

    def fetch_chunk(chunk):
        params = urlencode({
            'latitude': ','.join(f'{lat:.7f}' for lat, _lon in chunk),
            'longitude': ','.join(f'{lon:.7f}' for _lat, lon in chunk),
        })
        request = urllib.request.Request(endpoint + '?' + params, headers={'User-Agent': 'CityForge/1.0'})
        last_error = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    result = json.loads(response.read().decode('utf-8'))
                samples = result.get('elevation') if isinstance(result, dict) else None
                if not isinstance(samples, list) or len(samples) != len(chunk):
                    raise RuntimeError('Open-Meteo returned an invalid sample count')
                samples = np.asarray(samples, dtype=np.float64)
                if not np.isfinite(samples).all():
                    raise RuntimeError('Open-Meteo returned non-finite elevations')
                return samples
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(attempt + 1)
        raise RuntimeError(f"Open-Meteo elevation request failed: {last_error}") from last_error

    completed = 0
    for index, chunk in zip(range(0, len(coordinates), chunk_size), chunks):
        values[index:index + len(chunk)] = fetch_chunk(chunk)
        completed += len(chunk)
        if updates is not None:
            updates.put(('api_progress', completed, len(coordinates), None))
        if completed < len(coordinates):
            time.sleep(1.0)

    coarse = values.reshape((sample_res, sample_res))
    target_res = int(plan['res'])
    if target_res == sample_res:
        return coarse
    source_axis = np.linspace(0.0, 1.0, sample_res)
    target_axis = np.linspace(0.0, 1.0, target_res)
    rows = np.stack([np.interp(target_axis, source_axis, row) for row in coarse])
    return np.stack([
        np.interp(target_axis, source_axis, rows[:, col])
        for col in range(target_res)
    ], axis=1)


def _open_elevation_terrain(settings, plan, heights):
    lat0, lon0 = plan['lat0'], plan['lon0']
    span_x, span_y = plan['span_x'], plan['span_y']
    heights = prepare_heights(
        heights,
        mode='RAW',
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    data = TerrainData(
        heights, span_x, span_y, source='Open-Meteo',
        info=f"Open-Meteo 高程备用源，中心 {lat0:.4f}, {lon0:.4f}",
    )
    data.geo = {
        'source': 'Open-Meteo',
        'lat': lat0,
        'lon': lon0,
        'span_x': span_x,
        'span_y': span_y,
        'lat_min': plan['lat_min'],
        'lat_max': plan['lat_max'],
        'lon_min': plan['lon_min'],
        'lon_max': plan['lon_max'],
    }
    return data


def download_srtm_missing(plan, cancel_event, updates):
    """Worker-thread entry: download missing SRTM tiles and post queue updates."""
    missing = list(plan.get('missing') or [])
    total = len(missing)
    if not missing:
        return
    executor = ThreadPoolExecutor(max_workers=4)
    futures = {
        executor.submit(
            _srtm_download_if_missing, tile_lat, tile_lon,
            plan['cache_dir'], plan.get('template', ''),
        ): (tile_lat, tile_lon)
        for tile_lat, tile_lon in missing
    }
    done = 0
    download_error = None
    try:
        for future in as_completed(futures):
            if cancel_event.is_set():
                for pending in futures:
                    pending.cancel()
                break
            try:
                future.result()
            except Exception as exc:
                download_error = exc
                for pending in futures:
                    pending.cancel()
                break
            done += 1
            updates.put(('progress', done, total, None))
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    if download_error is not None and not cancel_event.is_set():
        updates.put(('api_start', 0, 0, download_error))
        try:
            plan['fallback_heights'] = _open_meteo_grid(plan, updates=updates)
        except Exception as exc:
            updates.put((
                'error', done, total,
                RuntimeError(f"SRTM 下载失败：{download_error}\n备用高程源也失败：{exc}"),
            ))


def load_srtm(settings):
    plan = srtm_plan(settings)
    lat0 = plan['lat0']
    lon0 = plan['lon0']
    span_x = plan['span_x']
    span_y = plan['span_y']
    res = plan['res']
    lat_min, lat_max = plan['lat_min'], plan['lat_max']
    lon_min, lon_max = plan['lon_min'], plan['lon_max']
    cache_dir = plan['cache_dir']
    tiles = {}
    try:
        for tile_lat, tile_lon in plan['tile_keys']:
            _srtm_download_if_missing(
                tile_lat, tile_lon, cache_dir, plan.get('template', ''),
            )
            tiles[(tile_lat, tile_lon)] = _srtm_read_tile(tile_lat, tile_lon, cache_dir)
    except Exception as exc:
        print(f"[CityForge] SRTM 不可用，改用 Open-Elevation：{exc}")
        return _open_elevation_terrain(settings, plan, _open_meteo_grid(plan))
    xs = np.linspace(-span_x / 2.0, span_x / 2.0, res)
    ys = np.linspace(-span_y / 2.0, span_y / 2.0, res)
    grid_x, grid_y = np.meshgrid(xs, ys)
    lon_grid = lon0 + grid_x / meters_per_degree_lon(lat0)
    lat_grid = lat0 + grid_y / meters_per_degree_lat()
    heights = np.zeros_like(grid_x, dtype=np.float64)
    covered = np.zeros_like(grid_x, dtype=bool)
    for (tile_lat, tile_lon), data in tiles.items():
        side = data.shape[0]
        mask = (
            (lat_grid >= tile_lat) & (lat_grid <= tile_lat + 1)
            & (lon_grid >= tile_lon) & (lon_grid <= tile_lon + 1)
        )
        if not mask.any():
            continue
        col = np.clip((lon_grid[mask] - tile_lon) * (side - 1), 0, side - 1)
        row = np.clip((tile_lat + 1 - lat_grid[mask]) * (side - 1), 0, side - 1)
        c0 = np.floor(col).astype(np.int64)
        r0 = np.floor(row).astype(np.int64)
        c1 = np.minimum(c0 + 1, side - 1)
        r1 = np.minimum(r0 + 1, side - 1)
        fc = col - c0
        fr = row - r0
        h00 = data[r0, c0]
        h10 = data[r0, c1]
        h01 = data[r1, c0]
        h11 = data[r1, c1]
        top = h00 * (1 - fc) + h10 * fc
        bottom = h01 * (1 - fc) + h11 * fc
        sampled = top * (1 - fr) + bottom * fr
        heights[mask] = np.nan_to_num(sampled, nan=0.0)
        covered |= mask
    if not covered.all():
        finite = heights[covered]
        heights[~covered] = float(finite.min()) if finite.size else 0.0
    heights = prepare_heights(
        heights,
        mode='RAW',
        max_elevation=settings.max_elevation,
        z_scale=settings.z_scale,
        base_height=settings.base_height,
        zero_base=settings.zero_base,
        invert=settings.invert,
        smooth=settings.smooth,
    )
    tile_names = ', '.join(sorted(name for folder, name in (_srtm_tile_names(a, b) for a, b in tiles)))
    info = f"SRTM 瓦片 {tile_names}，中心 {lat0:.4f}, {lon0:.4f}"
    data = TerrainData(heights, span_x, span_y, source='SRTM', info=info)
    data.geo = {
        'source': 'SRTM',
        'lat': lat0,
        'lon': lon0,
        'span_x': span_x,
        'span_y': span_y,
        'lat_min': lat_min,
        'lat_max': lat_max,
        'lon_min': lon_min,
        'lon_max': lon_max,
    }
    return data


def build_terrain_data(settings):
    if settings.source == 'HEIGHTMAP':
        return load_heightmap(settings)
    if settings.source == 'ASC':
        return load_asc(settings)
    if settings.source == 'GEOTIFF':
        return load_geotiff(settings)
    if settings.source == 'MESH':
        return load_mesh(settings)
    if settings.source == 'SRTM':
        return load_srtm(settings)
    raise ValueError(f"未知地形来源：{settings.source}")
