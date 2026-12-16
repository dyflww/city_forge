import json
import math
import os
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bpy

from .terrain_sources import SRTM_LAT_MAX, SRTM_LAT_MIN

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
LEAFLET_DIR = os.path.join(WEB_DIR, 'leaflet')
MAX_BODY = 64 * 1024
MIME = {
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.png': 'image/png',
}
STATIC_FILES = {
    'leaflet.js', 'leaflet.css',
    'images/marker-icon.png', 'images/marker-icon-2x.png',
    'images/marker-shadow.png', 'images/layers.png', 'images/layers-2x.png',
}

_server = None
_thread = None
_initial_state = {}
_inbox = queue.Queue()


class _Envio:
    __slots__ = ('payload', 'done', 'error')

    def __init__(self, payload):
        self.payload = payload
        self.done = threading.Event()
        self.error = None


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_args):
        pass

    def _send(self, status, body, content_type='application/json; charset=utf-8'):
        payload = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            self._send_file(os.path.join(WEB_DIR, 'picker.html'), 'text/html; charset=utf-8')
            return
        if path.startswith('/tdt/'):
            self._send_tdt_tile(path)
            return
        if path == '/state':
            self._send(200, json.dumps(_initial_state))
            return
        if path.startswith('/leaflet/'):
            name = path[len('/leaflet/'):].replace('\\', '/')
            if name in STATIC_FILES:
                base, ext = os.path.splitext(name)
                self._send_file(os.path.join(LEAFLET_DIR, *name.split('/')), MIME.get(ext, 'application/octet-stream'))
                return
        self._send(404, json.dumps({'error': '未找到'}))

    def _send_tdt_tile(self, path):
        from .prefs import get_prefs

        parts = path.strip('/').split('/')
        try:
            if len(parts) != 5 or parts[0] != 'tdt' or not parts[4].endswith('.png'):
                raise ValueError('tile path')
            layer = parts[1]
            if layer not in {'vec', 'cva', 'img', 'cia'}:
                raise ValueError('tile layer')
            zoom, x, y = int(parts[2]), int(parts[3]), int(parts[4][:-4])
            if zoom < 0 or zoom > 18:
                raise ValueError('tile zoom')
            limit = 1 << zoom
            if not (0 <= x < limit and 0 <= y < limit):
                raise ValueError('tile coordinate')
        except (TypeError, ValueError):
            self._send(400, json.dumps({'error': 'invalid TianDiTu tile request'}))
            return

        prefs = get_prefs()
        key = prefs.tdt_key.strip() if prefs else ''
        if not key:
            self._send(400, json.dumps({'error': 'TianDiTu tk is not configured'}))
            return

        query = urllib.parse.urlencode({
            'SERVICE': 'WMTS',
            'REQUEST': 'GetTile',
            'VERSION': '1.0.0',
            'LAYER': layer,
            'STYLE': 'default',
            'TILEMATRIXSET': 'w',
            'FORMAT': 'tiles',
            'TILEMATRIX': zoom,
            'TILEROW': y,
            'TILECOL': x,
            'tk': key,
        })
        url = f'https://t{(x + y) % 8}.tianditu.gov.cn/{layer}_w/wmts?{query}'
        request = urllib.request.Request(url, headers={
            'User-Agent': 'CityForge/1.7.1',
            'Accept': 'image/*',
        })
        try:
            with urllib.request.urlopen(request, timeout=20.0) as response:
                body = response.read(2 * 1024 * 1024)
                content_type = response.headers.get_content_type() or 'image/png'
                self._send(200, body, content_type)
        except urllib.error.HTTPError as exc:
            body = exc.read(512 * 1024)
            content_type = exc.headers.get_content_type() or 'application/json'
            self._send(exc.code, body, content_type)
        except Exception as exc:
            print('[CityForge] TianDiTu tile proxy failed:', exc)
            self._send(502, json.dumps({'error': 'TianDiTu tile proxy failed'}))

    def _send_file(self, full_path, content_type):
        try:
            with open(full_path, 'rb') as handle:
                self._send(200, handle.read(), content_type)
        except OSError as exc:
            self._send(500, json.dumps({'error': str(exc)}))

    def do_POST(self):
        if self.path.split('?', 1)[0] != '/apply':
            self._send(404, json.dumps({'error': '未找到'}))
            return
        try:
            length = int(self.headers.get('Content-Length') or 0)
            if length <= 0 or length > MAX_BODY:
                raise ValueError('请求长度无效')
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
            if not isinstance(payload, dict):
                raise ValueError('请求格式无效')
        except Exception as exc:
            self._send(400, json.dumps({'error': str(exc)}))
            return
        envio = _Envio(payload)
        _inbox.put(envio)
        _ensure_timer()
        if not envio.done.wait(timeout=8.0):
            self._send(504, json.dumps({'error': 'Blender 未响应，请确认主窗口仍在运行'}))
            return
        if envio.error:
            self._send(500, json.dumps({'error': envio.error}))
            return
        self._send(200, json.dumps({'ok': True}))


def _ensure_timer():
    try:
        if not bpy.app.timers.is_registered(_apply_pending):
            bpy.app.timers.register(_apply_pending, first_interval=0.0, persistent=True)
    except Exception as exc:
        print('[CityForge] 地图选区定时器注册失败:', exc)


def _apply_pending():
    global _initial_state
    applied = False
    while True:
        try:
            envio = _inbox.get_nowait()
        except queue.Empty:
            break
        try:
            _apply_payload(envio.payload)
            applied = True
        except Exception as exc:
            envio.error = str(exc)
            print('[CityForge] 地图选区应用失败:', exc)
        finally:
            envio.done.set()
    if applied:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    if _server is not None:
        try:
            _initial_state = _snapshot(bpy.context.scene.cf_terrain)
        except Exception as exc:
            print('[CityForge] 地图选区状态刷新失败:', exc)
    return 0.25 if _server is not None else None


def _number(payload, key):
    value = float(payload[key])
    if not math.isfinite(value):
        raise ValueError(f'坐标无效：{key}')
    return value


def _polygon_points(payload):
    raw = payload.get('points')
    if not isinstance(raw, list) or len(raw) < 3:
        raise ValueError('轮廓顶点不足（至少 3 个）')
    points = []
    for item in raw[:2000]:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            raise ValueError('轮廓顶点格式无效')
        lat = float(item[0])
        lon = float(item[1])
        if not math.isfinite(lat) or not math.isfinite(lon) or abs(lat) > 89.0 or abs(lon) > 180.0:
            raise ValueError('轮廓顶点坐标无效')
        points.append((lat, lon))
    if len(points) < 3:
        raise ValueError('轮廓顶点不足（至少 3 个）')
    return points


def _apply_payload(payload):
    settings = bpy.context.scene.cf_terrain
    mode = payload.get('mode')
    polygon = None
    if mode == 'radius':
        lat = _number(payload, 'centerLat')
        lon = _number(payload, 'centerLon')
        radius_m = max(50.0, _number(payload, 'radiusKm') * 1000.0)
        span_x = span_y = 2.0 * radius_m
        half_lat = radius_m / 110540.0
        half_lon = radius_m / (111320.0 * max(0.05, math.cos(math.radians(lat))))
        bounds = (lat - half_lat, lat + half_lat, lon - half_lon, lon + half_lon)
    elif mode == 'polygon':
        polygon = _polygon_points(payload)
        lats = [point[0] for point in polygon]
        lons = [point[1] for point in polygon]
        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)
        if max_lat <= min_lat or max_lon <= min_lon:
            raise ValueError('轮廓范围无效')
        lat = (min_lat + max_lat) / 2.0
        lon = (min_lon + max_lon) / 2.0
        span_y = (max_lat - min_lat) * 110540.0
        span_x = (max_lon - min_lon) * 111320.0 * max(0.05, math.cos(math.radians(lat)))
        bounds = (min_lat, max_lat, min_lon, max_lon)
    else:
        min_lat = _number(payload, 'minLat')
        max_lat = _number(payload, 'maxLat')
        min_lon = _number(payload, 'minLon')
        max_lon = _number(payload, 'maxLon')
        if max_lat <= min_lat or max_lon <= min_lon:
            raise ValueError('选区范围无效')
        lat = (min_lat + max_lat) / 2.0
        lon = (min_lon + max_lon) / 2.0
        span_y = (max_lat - min_lat) * 110540.0
        span_x = (max_lon - min_lon) * 111320.0 * max(0.05, math.cos(math.radians(lat)))
        bounds = (min_lat, max_lat, min_lon, max_lon)
    if lat < SRTM_LAT_MIN or lat > SRTM_LAT_MAX:
        raise ValueError('SRTM 仅覆盖北纬 60° 至南纬 56°，请移动或缩小选区')
    settings.lat = lat
    settings.lon = lon
    settings.span_x = max(50.0, span_x)
    settings.span_y = max(50.0, span_y)
    settings.source = 'SRTM'
    settings.selection_polygon = (
        json.dumps([[round(point[0], 8), round(point[1], 8)] for point in polygon])
        if polygon else ''
    )
    label = f"轮廓（{len(polygon)} 个顶点）" if polygon else "矩形"
    settings.status = f"已从地图接收{label}选区：{span_x:.0f} × {span_y:.0f} m，点击“生成 / 替换地形”"
    if payload.get('imagery'):
        try:
            from . import region_image
            picker_key = str(payload.get('imageryProvider') or payload.get('provider') or '')
            provider_key = region_image.PICKER_TO_PROVIDER.get(picker_key, 'AMAP_IMG')
            info = region_image.start_job(
                settings, bounds, provider_key, polygon=polygon,
                max_tiles=settings.imagery_max_tiles,
                max_side=settings.imagery_max_side,
            )
            settings.status = (
                f"已接收{label}选区 {span_x:.0f} × {span_y:.0f} m，"
                f"区域影像下载中（{info['cols']}×{info['rows']} 瓦片），完成后自动填入参考图"
            )
        except Exception as exc:
            print('[CityForge] 区域影像启动失败:', exc)
            settings.status += "（区域影像启动失败）"


def _snapshot(settings):
    from .prefs import get_prefs
    prefs = get_prefs()
    return {
        'lat': float(settings.lat),
        'lon': float(settings.lon),
        'spanX': float(settings.span_x),
        'spanY': float(settings.span_y),
        'tdtKey': bool(prefs and prefs.tdt_key.strip()),
        'ovitalUrl': (prefs.ovital_tile_url.strip() if prefs else ''),
        'customUrl': (prefs.map_custom_tiles.strip() if prefs else ''),
        'importImagery': True,
    }


def start_server(context):
    global _server, _thread, _initial_state
    settings = context.scene.cf_terrain
    _initial_state = _snapshot(settings)
    if _server is None:
        _server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        _server.daemon_threads = True
        _thread = threading.Thread(
            target=_server.serve_forever, kwargs={'poll_interval': 0.2},
            name='cityforge-map-picker', daemon=True,
        )
        _thread.start()
    _ensure_timer()
    url = f"http://127.0.0.1:{_server.server_address[1]}/"
    settings.map_url = url
    try:
        webbrowser.open(url, new=1)
    except Exception as exc:
        print('[CityForge] 无法自动打开浏览器:', exc)
    return url


def stop_server():
    global _server, _thread
    if _server is not None:
        try:
            _server.shutdown()
            _server.server_close()
        except Exception:
            pass
    _server = None
    _thread = None
    try:
        if bpy.app.timers.is_registered(_apply_pending):
            bpy.app.timers.unregister(_apply_pending)
    except Exception:
        pass


def shutdown():
    stop_server()
