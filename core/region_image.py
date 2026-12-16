import json
import math
import os
import queue
import hashlib
import shutil
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote

import bpy
import numpy as np

TILE_SIZE = 256
MAX_TILES = 100
MAX_SIDE = 12
MIN_ZOOM = 8

PROVIDER_KEYS = ('AMAP_IMG', 'TDT_IMG', 'GOOGLE_IMG', 'OSM_IMG', 'OVITAL', 'CUSTOM_XYZ')

PICKER_TO_PROVIDER = {
    'amap_vec': 'AMAP_IMG',
    'amap_img': 'AMAP_IMG',
    'tdt_vec': 'TDT_IMG',
    'tdt_img': 'TDT_IMG',
    'google_img': 'GOOGLE_IMG',
    'osm': 'OSM_IMG',
    'ovital': 'OVITAL',
    'custom': 'CUSTOM_XYZ',
}

_A = 6378245.0
_EE = 0.00669342162296594323

_job = None
_job_lock = threading.Lock()


def _out_of_china(lat, lon):
    return lon < 72.004 or lon > 137.8347 or lat < 0.8293 or lat > 55.8271


def _t_lat(x, y):
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _t_lon(x, y):
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def wgs2gcj(lat, lon):
    if _out_of_china(lat, lon):
        return lat, lon
    d_lat = _t_lat(lon - 105.0, lat - 35.0)
    d_lon = _t_lon(lon - 105.0, lat - 35.0)
    rad = math.radians(lat)
    magic = 1.0 - _EE * math.sin(rad) ** 2
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((_A * (1.0 - _EE)) / (magic * sqrt_magic) * math.pi)
    d_lon = (d_lon * 180.0) / (_A / sqrt_magic * math.cos(rad) * math.pi)
    return lat + d_lat, lon + d_lon


def _tile_xy(lat, lon, zoom):
    count = 1 << zoom
    x = (lon + 180.0) / 360.0 * count
    lat = max(-85.05112878, min(85.05112878, lat))
    rad = math.radians(lat)
    y = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * count
    return x, y


def _tile_range(bounds, zoom):
    min_lat, max_lat, min_lon, max_lon = bounds
    count = 1 << zoom
    x0 = int(math.floor(_tile_xy(min_lat, min_lon, zoom)[0]))
    x1 = int(math.floor(_tile_xy(min_lat, max_lon, zoom)[0]))
    y0 = int(math.floor(_tile_xy(max_lat, min_lon, zoom)[1]))
    y1 = int(math.floor(_tile_xy(min_lat, min_lon, zoom)[1]))
    x0 = max(0, min(count - 1, x0))
    x1 = max(0, min(count - 1, x1))
    y0 = max(0, min(count - 1, y0))
    y1 = max(0, min(count - 1, y1))
    return x0, x1, y0, y1


def _choose_zoom(bounds, max_zoom, max_tiles=MAX_TILES, max_side=MAX_SIDE):
    zoom = max_zoom
    while zoom > MIN_ZOOM:
        x0, x1, y0, y1 = _tile_range(bounds, zoom)
        cols, rows = x1 - x0 + 1, y1 - y0 + 1
        if cols * rows <= max_tiles and max(cols, rows) <= max_side:
            break
        zoom -= 1
    return zoom


def _polygon_mask(width, height, polygon_px):
    intersections = [[] for _ in range(height)]
    count = len(polygon_px)
    for index in range(count):
        x1, y1 = polygon_px[index]
        x2, y2 = polygon_px[(index + 1) % count]
        if y1 == y2:
            continue
        y_min, y_max = min(y1, y2), max(y1, y2)
        row_start = max(0, int(math.floor(y_min + 0.5)))
        row_end = min(height - 1, int(math.ceil(y_max - 0.5)))
        if row_end < row_start:
            continue
        slope = (x2 - x1) / (y2 - y1)
        for row in range(row_start, row_end + 1):
            y = row + 0.5
            if y_min <= y < y_max:
                intersections[row].append(x1 + (y - y1) * slope)
    mask = np.zeros((height, width), dtype=bool)
    for row, xs in enumerate(intersections):
        if len(xs) < 2:
            continue
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            left = max(0, int(math.ceil(xs[k] - 0.5)))
            right = min(width - 1, int(math.floor(xs[k + 1] - 0.5)))
            if right >= left:
                mask[row, left:right + 1] = True
    return mask


def _normalize_template(url):
    return (
        (url or '')
        .replace('{$z}', '{z}').replace('{$x}', '{x}').replace('{$y}', '{y}').replace('{$s}', '{s}')
    )


def _validate_template(url):
    template = _normalize_template(url)
    if '{z}' not in template or '{x}' not in template or '{y}' not in template:
        raise ValueError('自定义 XYZ 瓦片模板必须包含 {z}、{x}、{y}')
    return template


def _provider_cache_key(spec):
    key = str(spec.get('key') or 'CUSTOM')
    if key == 'CUSTOM_XYZ':
        digest = hashlib.sha1(str(spec.get('template') or '').encode('utf-8')).hexdigest()[:12]
        key = 'custom_' + digest
    return "".join(ch for ch in key.lower() if ch.isalnum() or ch in '_-') or 'tiles'


def _provider_spec(settings, key):
    from .prefs import get_prefs
    prefs = get_prefs()
    key = (key or 'AMAP_IMG').upper()
    if key == 'TDT_IMG':
        tk = prefs.tdt_key.strip() if prefs else ''
        if not tk:
            key = 'AMAP_IMG'
        else:
            template = (
                'https://t{s}.tianditu.gov.cn/img_w/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0'
                '&LAYER=img&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles'
                '&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&tk=' + quote(tk)
            )
            return {'key': key, 'label': '天地图影像', 'template': template,
                    'subs': '01234567', 'gcj': False, 'max_zoom': 18}
    if key == 'GOOGLE_IMG':
        return {'key': key, 'label': '谷歌卫星',
                'template': 'https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
                'subs': '0123', 'gcj': False, 'max_zoom': 20}
    if key == 'OSM_IMG':
        return {'key': key, 'label': 'OpenStreetMap',
                'template': 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                'subs': '', 'gcj': False, 'max_zoom': 19}
    if key == 'OVITAL':
        fallback = 'http://127.0.0.1:9999/getomap_202_{z}_{x}_{y}_0_0.png'
        template = _normalize_template(prefs.ovital_tile_url.strip() if prefs else '') or fallback
        return {'key': key, 'label': '奥维卫星', 'template': template,
                'subs': '', 'gcj': True, 'max_zoom': 18}
    if key == 'CUSTOM_XYZ':
        template = _validate_template(prefs.map_custom_tiles.strip() if prefs else '')
        return {
            'key': key,
            'label': '自定义 XYZ',
            'template': template,
            'subs': '',
            'gcj': bool(prefs.map_custom_gcj) if prefs else False,
            'max_zoom': int(prefs.map_custom_max_zoom) if prefs else 19,
        }
    return {'key': 'AMAP_IMG', 'label': '高德卫星',
            'template': 'https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}',
            'subs': '1234', 'gcj': True, 'max_zoom': 18}


def _tile_url(template, subs, zoom, x, y):
    url = template.replace('{z}', str(zoom)).replace('{x}', str(x)).replace('{y}', str(y))
    if '{s}' in url:
        server = subs[(x + y) % len(subs)] if subs else '0'
        url = url.replace('{s}', server).replace('{subdomain}', server)
    return url


def _image_dir():
    try:
        base = bpy.utils.user_resource('DATAFILES', path='city_forge_imagery', create=True)
    except TypeError:
        base = bpy.utils.user_resource('DATAFILES', path='city_forge_imagery')
    os.makedirs(base, exist_ok=True)
    return base


def _cache_dir(spec):
    path = os.path.join(_image_dir(), 'cache', _provider_cache_key(spec))
    os.makedirs(path, exist_ok=True)
    return path


def _cache_path(cache_root, zoom, x, y):
    if not cache_root:
        return ''
    tile_dir = os.path.join(cache_root, str(zoom), str(x))
    os.makedirs(tile_dir, exist_ok=True)
    return os.path.join(tile_dir, f'{y}.bin')


def _detect_image_ext(data):
    if data.startswith(b'\x89PNG'):
        return '.png'
    if data.startswith(b'\xff\xd8'):
        return '.jpg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return '.gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    raise ValueError('瓦片格式无法识别')


def _read_cached(path):
    if not path or not os.path.exists(path) or os.path.getsize(path) <= 0:
        return None
    with open(path, 'rb') as handle:
        data = handle.read(2 * 1024 * 1024)
    try:
        _detect_image_ext(data)
        return data
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        return None


def _fetch(url, timeout=15.0, attempts=2):
    headers = {
        'User-Agent': (
            'CityForge/1.7.1'
            if 'tianditu.gov.cn' in url
            else 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CityForge/1.0'
        ),
        'Accept': 'image/*,*/*;q=0.8',
    }
    last = None
    for _index in range(max(1, attempts)):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(2 * 1024 * 1024)
                if data:
                    return data
                last = ValueError('空响应')
        except Exception as exc:
            last = exc
    raise last if last is not None else RuntimeError('下载失败')


def _write_tile(directory, zoom, x, y, data):
    ext = _detect_image_ext(data)
    path = os.path.join(directory, f'{zoom}_{x}_{y}{ext}')
    with open(path, 'wb') as handle:
        handle.write(data)
    return path


def _download_worker(job):
    try:
        spec = job['spec']
        executor = ThreadPoolExecutor(max_workers=int(job.get('workers') or 8))
        futures = {}
        try:
            for row, col in job['tiles']:
                if job['cancelled']:
                    break
                x = job['x0'] + col
                y = job['y0'] + row
                url = _tile_url(spec['template'], spec['subs'], job['zoom'], x, y)
                cache = _cache_path(job.get('cache_root'), job['zoom'], x, y) if job.get('use_cache') else ''
                cached = _read_cached(cache)
                if cached is not None:
                    path = _write_tile(job['temp_dir'], job['zoom'], x, y, cached)
                    job['queue'].put((row, col, path))
                    continue
                future = executor.submit(_fetch, url, job.get('timeout', 15.0), job.get('attempts', 2))
                futures[future] = (row, col, x, y, cache)
        except RuntimeError:
            pass
        try:
            for future in as_completed(futures):
                if job['cancelled']:
                    break
                row, col, x, y, cache = futures[future]
                try:
                    data = future.result()
                    if cache:
                        temp_cache = cache + '.tmp'
                        with open(temp_cache, 'wb') as handle:
                            handle.write(data)
                        os.replace(temp_cache, cache)
                    path = _write_tile(job['temp_dir'], job['zoom'], x, y, data)
                except Exception:
                    path = None
                job['queue'].put((row, col, path))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
    finally:
        job['download_done'].set()


def _tag_redraw():
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except Exception:
        pass


def _place_tile(job, row, col, path):
    if job['cancelled']:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        return
    if path is None:
        job['failed'] += 1
        job['failed_coords'].append((job['zoom'], job['y0'] + row, job['x0'] + col))
        job['progress'] += 1
        _update_status(job)
        return
    image = None
    try:
        image = bpy.data.images.load(path, check_existing=False)
        if image.size[0] != TILE_SIZE or image.size[1] != TILE_SIZE:
            image.scale(TILE_SIZE, TILE_SIZE)
        buf = np.empty(TILE_SIZE * TILE_SIZE * 4, dtype=np.float32)
        try:
            image.pixels.foreach_get(buf)
        except Exception:
            buf[:] = np.asarray(image.pixels[:], dtype=np.float32)
        tile = buf.reshape(TILE_SIZE, TILE_SIZE, 4)
        row0 = (job['rows'] - 1 - row) * TILE_SIZE
        job['buffer'][row0:row0 + TILE_SIZE, col * TILE_SIZE:(col + 1) * TILE_SIZE, :] = tile
    except Exception as exc:
        print('[CityForge] 区域影像瓦片拼接失败:', exc)
        job['failed'] += 1
        job['failed_coords'].append((job['zoom'], job['y0'] + row, job['x0'] + col))
    finally:
        if image is not None:
            bpy.data.images.remove(image)
        try:
            os.remove(path)
        except OSError:
            pass
        job['progress'] += 1
        _update_status(job)


def _progress_text(job):
    done = int(job.get('progress') or 0)
    total = int(job.get('total') or 0)
    failed = int(job.get('failed') or 0)
    return (
        f"正在下载区域影像：{done}/{total}（失败 {failed}，"
        f"{job.get('label')}，z{job.get('zoom')}）"
    )


def _update_status(job):
    settings = job.get('settings')
    if settings is not None:
        settings.status = _progress_text(job)
    _tag_redraw()


def _cleanup_job(job):
    if not job.get('keep_temp'):
        shutil.rmtree(job.get('temp_dir'), ignore_errors=True)


def _fill_failed_tiles(job):
    failed_set = {(z, y, x) for z, y, x in job.get('failed_coords', [])}
    if not failed_set:
        return
    for zoom, y, x in failed_set:
        if zoom != job['zoom']:
            continue
        row = y - job['y0']
        col = x - job['x0']
        if not (0 <= row < job['rows'] and 0 <= col < job['cols']):
            continue
        row0 = (job['rows'] - 1 - row) * TILE_SIZE
        col0 = col * TILE_SIZE
        job['buffer'][row0:row0 + TILE_SIZE, col0:col0 + TILE_SIZE, :] = (0.50, 0.50, 0.50, 1.0)


def _finalize_legacy(job):
    global _job
    settings = job['settings']
    if job['cancelled']:
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
        return
    if job['failed'] >= job['total'] or job['total'] == 0:
        settings.status = "区域影像下载失败：瓦片源不可用（检查网络、tk 或奥维服务）"
        print('[CityForge]', settings.status)
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
        _tag_redraw()
        return
    try:
        clipped = False
        if job['polygon_px']:
            mask = _polygon_mask(job['width'], job['height'], job['polygon_px'])
            if mask.any():
                job['buffer'][~mask[::-1]] = (0.18, 0.30, 0.16, 1.0)
                clipped = True
        image = bpy.data.images.new(job['name'], width=job['width'], height=job['height'], alpha=False)
        try:
            image.colorspace_settings.name = 'sRGB'
        except Exception:
            pass
        image.pixels.foreach_set(job['buffer'].ravel())
        image.filepath_raw = job['path']
        image.file_format = 'PNG'
        image.save()
        bpy.data.images.remove(image)
        settings.region_image_path = job['path']
        settings.layout_image_path = job['path']
        note = f"，{job['failed']} 张瓦片缺失已补灰" if job['failed'] else ''
        if clipped:
            note += "，已按轮廓裁剪"
        settings.status = (
            f"区域影像已导入：{job['width']}×{job['height']} px（{job['label']}）{note}，"
            f"已填入“参考图布局”的参考图"
        )
        print('[CityForge]', settings.status)
    except Exception as exc:
        settings.status = f"区域影像保存失败：{exc}"
        print('[CityForge]', settings.status)
    finally:
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
    _tag_redraw()


def _pump():
    return _pump_job()


def _pump_job():
    with _job_lock:
        job = _job
    if job is None:
        return None
    processed = 0
    while processed < 8:
        try:
            row, col, path = job['queue'].get_nowait()
        except queue.Empty:
            break
        _place_tile(job, row, col, path)
        processed += 1
    if job['cancelled']:
        _finalize(job)
        return None
    if job['download_done'].is_set() and job['queue'].empty():
        _finalize(job)
        return None
    return 0.05


def _failed_preview(job, limit=5):
    coords = job.get('failed_coords') or []
    if not coords:
        return ''
    text = '，失败瓦片：' + ' '.join(f'z{z}/x{x}/y{y}' for z, y, x in coords[:limit])
    if len(coords) > limit:
        text += f' 等{len(coords)}张'
    return text


def _store_last_job(job, finished=False):
    settings = job.get('settings')
    if settings is None:
        return
    payload = {
        'bounds': job.get('bounds'),
        'polygon': job.get('polygon_raw'),
        'provider_key': job.get('provider_key'),
        'zoom': job.get('zoom'),
        'max_tiles': job.get('max_tiles'),
        'max_side': job.get('max_side'),
        'failed_coords': job.get('failed_coords') or [],
        'finished': bool(finished),
    }
    job['last_job_json'] = json.dumps(payload, ensure_ascii=False)
    settings.last_region_job = job['last_job_json']


def _finalize_v2(job):
    global _job
    settings = job['settings']
    if job['cancelled']:
        settings.status = "区域影像下载已取消"
        settings.last_region_job = ''
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
        _tag_redraw()
        return
    _store_last_job(job, finished=True)
    if job['failed'] >= job['total'] or job['total'] == 0:
        settings.status = (
            "区域影像下载失败：瓦片源不可用（检查网络、tk、奥维服务或自定义模板）"
            + _failed_preview(job)
        )
        print('[CityForge]', settings.status)
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
        _tag_redraw()
        return
    try:
        _fill_failed_tiles(job)
        buffer = job['buffer']
        clipped = False
        if job['polygon_px']:
            mask = _polygon_mask(job['width'], job['height'], job['polygon_px'])
            if mask.any():
                buffer[~mask[::-1]] = (0.18, 0.30, 0.16, 1.0)
                clipped = True
        left, bottom, right, top = job.get('crop') or (0, 0, job['width'], job['height'])
        cropped = np.ascontiguousarray(buffer[bottom:top, left:right])
        out_height, out_width = cropped.shape[:2]
        if out_width <= 0 or out_height <= 0:
            raise ValueError('裁剪后的影像为空')
        job['out_width'] = out_width
        job['out_height'] = out_height
        image = bpy.data.images.new(job['name'], width=out_width, height=out_height, alpha=False)
        try:
            image.colorspace_settings.name = 'sRGB'
        except Exception:
            pass
        image.pixels.foreach_set(cropped.ravel())
        image.filepath_raw = job['path']
        image.file_format = 'PNG'
        image.save()
        bpy.data.images.remove(image)
        settings.region_image_path = job['path']
        settings.layout_image_path = job['path']
        bounds = job.get('bounds') or [0.0, 0.0, 0.0, 0.0]
        meta_json = json.dumps({
            'path': job['path'],
            'min_lat': float(bounds[0]),
            'max_lat': float(bounds[1]),
            'min_lon': float(bounds[2]),
            'max_lon': float(bounds[3]),
            'width': out_width,
            'height': out_height,
            'provider': job.get('provider_key'),
            'zoom': job.get('zoom'),
            'polygon': job.get('polygon_raw') or None,
        }, ensure_ascii=False)
        settings.region_image_meta = meta_json
        try:
            from . import png_meta
            png_meta.write_png_text(job['path'], 'cf_meta', meta_json)
        except Exception as exc:
            print('[CityForge] 区域影像地理信息写入 PNG 失败:', exc)
        note = f"，{job['failed']} 张瓦片缺失已补灰" if job['failed'] else ''
        if clipped:
            note += "，已按轮廓裁剪"
        note += f"，已裁剪到选区（{out_width}×{out_height} px）"
        note += _failed_preview(job)
        settings.status = (
            f"区域影像已导入：{out_width}×{out_height} px"
            f"（{job['label']}，z{job['zoom']}）{note}，已填入参考图布局"
        )
        print('[CityForge]', settings.status)
    except Exception as exc:
        settings.status = f"区域影像保存失败：{exc}"
        print('[CityForge]', settings.status)
    finally:
        _cleanup_job(job)
        with _job_lock:
            if _job is job:
                _job = None
    _tag_redraw()


_finalize = _finalize_v2


def _ensure_timer():
    try:
        if not bpy.app.timers.is_registered(_pump):
            bpy.app.timers.register(_pump, first_interval=0.05, persistent=False)
    except Exception as exc:
        print('[CityForge] 区域影像定时器注册失败:', exc)


def _cancel_active():
    global _job
    with _job_lock:
        job = _job
        if job is not None:
            job['cancelled'] = True
    return job


def cancel_active():
    job = _cancel_active()
    if job is not None:
        _ensure_timer()
    return job


def start_job(settings, bounds, provider_key=None, polygon=None,
              _template=None, _subs='', _gcj=None, _max_zoom=None, _zoom=None,
              max_tiles=None, max_side=None):
    """Start downloading imagery for a WGS84 bbox (min_lat, max_lat, min_lon, max_lon).

    ``polygon`` may hold WGS84 ``(lat, lon)`` vertices; pixels outside the outline
    are filled with a park-green tone so the reference layout ignores them.
    """
    global _job
    with _job_lock:
        active = _job
    if active is not None:
        if active.get('cancelled'):
            for _index in range(20):
                with _job_lock:
                    active = _job
                if active is None:
                    break
                _finalize_v2(active)
                time.sleep(0.02)
            with _job_lock:
                active = _job
        if active is not None:
            raise RuntimeError('区域影像正在下载，请先取消或等待完成')
    min_lat, max_lat, min_lon, max_lon = (float(v) for v in bounds)
    if max_lat <= min_lat or max_lon <= min_lon:
        raise ValueError('区域影像范围无效')
    if abs(min_lat) > 85.0 or abs(max_lat) > 85.0:
        raise ValueError('区域影像纬度超出 Web 墨卡托范围')
    key = (provider_key or getattr(settings, 'imagery_provider', '') or 'AMAP_IMG').upper()
    if key not in PROVIDER_KEYS:
        key = 'AMAP_IMG'
    spec = _provider_spec(settings, key)
    if _template:
        spec = dict(spec, template=_template, subs=_subs or '', gcj=bool(_gcj),
                    max_zoom=int(_max_zoom or spec['max_zoom']), label='测试瓦片')
    from .prefs import get_prefs
    prefs = get_prefs()
    max_tiles = int(max_tiles if max_tiles is not None else getattr(settings, 'imagery_max_tiles', MAX_TILES))
    max_side = int(max_side if max_side is not None else getattr(settings, 'imagery_max_side', MAX_SIDE))
    requested_zoom = int(_zoom if _zoom is not None else getattr(settings, 'imagery_requested_zoom', 0) or spec['max_zoom'])
    requested_zoom = max(MIN_ZOOM, min(int(spec['max_zoom']), requested_zoom))
    tile_bounds = bounds
    if spec['gcj']:
        gcj_min = wgs2gcj(min_lat, min_lon)
        gcj_max = wgs2gcj(max_lat, max_lon)
        tile_bounds = (gcj_min[0], gcj_max[0], gcj_min[1], gcj_max[1])
    zoom = _choose_zoom(tile_bounds, requested_zoom, max_tiles, max_side)
    x0, x1, y0, y1 = _tile_range(tile_bounds, zoom)
    cols, rows = x1 - x0 + 1, y1 - y0 + 1
    if cols * rows > max_tiles:
        raise ValueError(f'区域影像瓦片过多（{cols * rows}），请缩小选区或提高瓦片上限')
    full_width = cols * TILE_SIZE
    full_height = rows * TILE_SIZE
    # 下载按完整瓦片进行，最终按选区范围做像素级裁剪。
    tx_min = _tile_xy(tile_bounds[0], tile_bounds[2], zoom)[0]
    tx_max = _tile_xy(tile_bounds[0], tile_bounds[3], zoom)[0]
    ty_top = _tile_xy(tile_bounds[1], tile_bounds[2], zoom)[1]
    ty_bottom = _tile_xy(tile_bounds[0], tile_bounds[2], zoom)[1]
    crop_left = max(0, min(full_width - 1, int(math.floor((tx_min - x0) * TILE_SIZE))))
    crop_right = max(crop_left + 1, min(full_width, int(math.ceil((tx_max - x0) * TILE_SIZE))))
    # 瓦片 y 轴向南增长，而 Blender 像素缓冲从下往上存，因此裁剪行号要翻转。
    crop_bottom = max(
        0, min(full_height - 1, int(math.floor(full_height - (ty_bottom - y0) * TILE_SIZE)))
    )
    crop_top = max(crop_bottom + 1, min(
        full_height, int(math.ceil(full_height - (ty_top - y0) * TILE_SIZE))
    ))
    polygon_px = None
    if polygon:
        vertices = [(float(a), float(b)) for a, b in polygon][:500]
        if len(vertices) >= 3:
            pixels = []
            for lat, lon in vertices:
                if spec['gcj']:
                    lat, lon = wgs2gcj(lat, lon)
                tx, ty = _tile_xy(lat, lon, zoom)
                pixels.append(((tx - x0) * TILE_SIZE, (ty - y0) * TILE_SIZE))
            polygon_px = pixels
    _cancel_active()
    center_lat = (min_lat + max_lat) / 2.0
    center_lon = (min_lon + max_lon) / 2.0
    name = 'CityForge_Region_{:.4f}_{:.4f}_z{}'.format(center_lat, center_lon, zoom).replace('-', 'M')
    path = os.path.join(_image_dir(), name + '.png')
    temp_dir = tempfile.mkdtemp(prefix='cityforge_tiles_')
    job = {
        'settings': settings,
        'spec': spec,
        'label': spec['label'],
        'zoom': zoom,
        'x0': x0, 'y0': y0,
        'cols': cols, 'rows': rows,
        'tiles': [(row, col) for row in range(rows) for col in range(cols)],
        'total': cols * rows,
        'failed': 0,
        'progress': 0,
        'failed_coords': [],
        'queue': queue.Queue(),
        'download_done': threading.Event(),
        'cancelled': False,
        'name': name,
        'path': path,
        'width': full_width,
        'height': full_height,
        'crop': (crop_left, crop_bottom, crop_right, crop_top),
        'temp_dir': temp_dir,
        'buffer': None,
        'polygon_px': polygon_px,
        'bounds': bounds,
        'polygon_raw': polygon,
        'provider_key': key,
        'max_tiles': max_tiles,
        'max_side': max_side,
        'requested_zoom': requested_zoom,
        'use_cache': bool(prefs.map_tile_cache) if prefs else True,
        'cache_root': _cache_dir(spec),
        'workers': int(prefs.map_tile_workers) if prefs else 8,
        'timeout': float(prefs.map_tile_timeout) if prefs else 15.0,
        'attempts': int(prefs.map_tile_attempts) if prefs else 2,
        'last_job_json': '',
    }
    job['buffer'] = np.full((job['height'], job['width'], 4), 0.18, dtype=np.float32)
    job['buffer'][..., 3] = 1.0
    with _job_lock:
        _job = job
    settings.region_image_path = ''
    settings.region_image_meta = ''
    zoom_note = f"，请求 z{requested_zoom}" if requested_zoom != zoom else ''
    settings.status = (
        f"正在下载区域影像：0/{cols * rows}（{spec['label']}，z{zoom}，"
        f"{cols}×{rows} 张{zoom_note}）"
    )
    print('[CityForge]', settings.status)
    thread = threading.Thread(target=_download_worker, args=(job,),
                              name='cityforge-region-image', daemon=True)
    thread.start()
    _ensure_timer()
    return {'name': name, 'path': path, 'cols': cols, 'rows': rows, 'zoom': zoom,
            'width': crop_right - crop_left, 'height': crop_top - crop_bottom,
            'crop': (crop_left, crop_bottom, crop_right, crop_top),
            'label': spec['label'],
            'requested_zoom': requested_zoom}


def retry_failed_job(settings):
    try:
        payload = json.loads(settings.last_region_job or '{}')
    except ValueError:
        payload = {}
    if not payload.get('bounds'):
        raise ValueError('没有可重试的区域影像任务')
    failed = payload.get('failed_coords') or []
    if payload.get('finished') and not failed:
        raise ValueError('上次下载没有失败瓦片')
    info = start_job(
        settings,
        tuple(float(v) for v in payload['bounds']),
        payload.get('provider_key') or settings.imagery_provider,
        polygon=[tuple(float(v) for v in point) for point in (payload.get('polygon') or [])] or None,
        _zoom=int(payload.get('zoom') or 0),
        max_tiles=int(payload.get('max_tiles') or getattr(settings, 'imagery_max_tiles', MAX_TILES)),
        max_side=int(payload.get('max_side') or getattr(settings, 'imagery_max_side', MAX_SIDE)),
    )
    settings.status += '（重试模式：成功瓦片优先使用缓存）'
    return info


def active_job():
    with _job_lock:
        return _job


def shutdown():
    job = _cancel_active()
    if job is not None:
        _cleanup_job(job)
    try:
        if bpy.app.timers.is_registered(_pump):
            bpy.app.timers.unregister(_pump)
    except Exception:
        pass
