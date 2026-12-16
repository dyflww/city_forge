"""CRS, GeoTIFF and manual georeferencing helpers for CityForge."""

import json
import math
import re

import bpy

from .sampler import meters_per_degree_lat, meters_per_degree_lon

WGS84_EPSG = 4326
SUPPORTED_CRS = 'EPSG:4326, EPSG:32601-32660, EPSG:32701-32760'


def parse_epsg(value):
    text = str(value or '').strip().upper()
    if text in {'', 'AUTO', 'WGS84', 'WGS-84', 'EPSG:WGS84'}:
        return WGS84_EPSG
    match = re.search(r'(?:EPSG:)?(\d{4,6})', text)
    if not match:
        raise ValueError(f'无法识别坐标系：{value!r}')
    return int(match.group(1))


def crs_name(epsg):
    epsg = int(epsg)
    if epsg == WGS84_EPSG:
        return 'WGS 84'
    if 32601 <= epsg <= 32660:
        return f'WGS 84 / UTM zone {epsg - 32600}N'
    if 32701 <= epsg <= 32760:
        return f'WGS 84 / UTM zone {epsg - 32700}S'
    return f'EPSG:{epsg}'


def _utm_zone_hemisphere(epsg):
    epsg = int(epsg)
    if 32601 <= epsg <= 32660:
        return epsg - 32600, 'N'
    if 32701 <= epsg <= 32760:
        return epsg - 32700, 'S'
    raise ValueError(f'仅支持 WGS84 UTM EPSG:326xx / 327xx，当前为 EPSG:{epsg}')


def zone_for_lon(lon):
    lon = float(lon)
    return max(1, min(60, int((lon + 180.0) // 6.0) + 1))


def epsg_for_latlon(lat, lon):
    lat = float(lat)
    lon = float(lon)
    zone = zone_for_lon(lon)
    if lat >= 0.0:
        return 32600 + zone
    return 32700 + zone


def latlon_to_utm(lat, lon, epsg=None):
    """Convert WGS84 latitude/longitude to UTM easting/northing."""
    lat = float(lat)
    lon = float(lon)
    if lat < -80.0 or lat > 84.0:
        raise ValueError('UTM 适用范围为纬度 -80° 至 84°')
    zone, hemisphere = _utm_zone_hemisphere(epsg or epsg_for_latlon(lat, lon))
    lon0 = math.radians((zone - 1) * 6.0 - 180.0 + 3.0)
    lat_rad = math.radians(lat)
    e2 = 0.0066943799901413165
    ep2 = e2 / (1.0 - e2)
    n = 6378137.0 / math.sqrt(1.0 - e2 * math.sin(lat_rad) ** 2)
    t = math.tan(lat_rad) ** 2
    c = ep2 * math.cos(lat_rad) ** 2
    a = math.cos(lat_rad) * (math.radians(lon) - lon0)
    m = 6378137.0 * (
        (1.0 - e2 / 4.0 - 3.0 * e2 ** 2 / 64.0 - 5.0 * e2 ** 3 / 256.0) * lat_rad
        - (3.0 * e2 / 8.0 + 3.0 * e2 ** 2 / 32.0 + 45.0 * e2 ** 3 / 1024.0)
        * math.sin(2.0 * lat_rad)
        + (15.0 * e2 ** 2 / 256.0 + 45.0 * e2 ** 3 / 1024.0)
        * math.sin(4.0 * lat_rad)
        - (35.0 * e2 ** 3 / 3072.0) * math.sin(6.0 * lat_rad)
    )
    easting = 0.9996 * n * (
        a + (1.0 - t + c) * a ** 3 / 6.0
        + (5.0 - 18.0 * t + t ** 2 + 72.0 * c - 58.0 * ep2) * a ** 5 / 120.0
    ) + 500000.0
    northing = 0.9996 * (
        m + n * math.tan(lat_rad) * (
            a ** 2 / 2.0
            + (5.0 - t + 9.0 * c + 4.0 * c ** 2) * a ** 4 / 24.0
            + (61.0 - 58.0 * t + t ** 2 + 600.0 * c - 330.0 * ep2) * a ** 6 / 720.0
        )
    )
    if hemisphere == 'S':
        northing += 10000000.0
    return float(easting), float(northing), int(zone), hemisphere


def utm_to_latlon(easting, northing, epsg):
    """Convert UTM easting/northing to WGS84 latitude/longitude."""
    zone, hemisphere = _utm_zone_hemisphere(epsg)
    easting = float(easting)
    northing = float(northing)
    if hemisphere == 'S':
        northing -= 10000000.0
    e2 = 0.0066943799901413165
    ep2 = e2 / (1.0 - e2)
    x = easting - 500000.0
    y = northing
    k0 = 0.9996
    m = y / k0
    mu = m / (6378137.0 * (
        1.0 - e2 / 4.0 - 3.0 * e2 ** 2 / 64.0 - 5.0 * e2 ** 3 / 256.0
    ))
    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))
    phi1 = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * e1 ** 3 / 32.0) * math.sin(2.0 * mu)
        + (21.0 * e1 ** 2 / 16.0 - 55.0 * e1 ** 4 / 32.0) * math.sin(4.0 * mu)
        + (151.0 * e1 ** 3 / 96.0) * math.sin(6.0 * mu)
        + (1097.0 * e1 ** 4 / 512.0) * math.sin(8.0 * mu)
    )
    sin_phi = math.sin(phi1)
    cos_phi = math.cos(phi1)
    n1 = 6378137.0 / math.sqrt(1.0 - e2 * sin_phi ** 2)
    r1 = 6378137.0 * (1.0 - e2) / (1.0 - e2 * sin_phi ** 2) ** 1.5
    t1 = math.tan(phi1) ** 2
    c1 = ep2 * cos_phi ** 2
    d = x / (n1 * k0)
    lat = phi1 - (
        n1 * math.tan(phi1) / r1
    ) * (
        d ** 2 / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 ** 2 - 9.0 * ep2) * d ** 4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 ** 2 - 252.0 * ep2 - 3.0 * c1 ** 2)
        * d ** 6 / 720.0
    )
    lon0 = math.radians((zone - 1) * 6.0 - 180.0 + 3.0)
    lon = lon0 + (
        d
        - (1.0 + 2.0 * t1 + c1) * d ** 3 / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 ** 2 + 8.0 * ep2 + 24.0 * t1 ** 2)
        * d ** 5 / 120.0
    ) / max(cos_phi, 1e-12)
    return math.degrees(lat), math.degrees(lon)


def _geo_key_entries(tags):
    values = tags.get(34735)
    if not values or len(values) < 4:
        return {}
    count = min(int(values[3]), (len(values) - 4) // 4)
    entries = {}
    for index in range(count):
        start = 4 + index * 4
        key_id, location, value_count, value = values[start:start + 4]
        if location == 0 and value_count == 1:
            entries[int(key_id)] = int(value)
    return entries


def geotiff_geo(tags, width_px, height_px):
    """Build WGS84 metadata from geographic or WGS84 UTM GeoTIFF tags."""
    scale = tags.get(33550)
    tie = tags.get(33922)
    if not scale or len(scale) < 2 or not tie or len(tie) < 6:
        return None
    sx, sy = abs(float(scale[0])), abs(float(scale[1]))
    if sx <= 0.0 or sy <= 0.0:
        return None
    col, row = float(tie[0]), float(tie[1])
    tie_x, tie_y = float(tie[3]), float(tie[4])
    min_x = tie_x + col * sx
    max_x = min_x + int(width_px) * sx
    max_y = tie_y - row * sy
    min_y = max_y - int(height_px) * sy
    entries = _geo_key_entries(tags)
    epsg = entries.get(3072) or entries.get(2048)
    geographic = sx < 0.01 and sy < 0.01
    if epsg in (None, 0) and geographic:
        epsg = WGS84_EPSG
    if epsg == WGS84_EPSG or geographic:
        latlon = (min_x, min_y, max_x, max_y)
        projected = None
        epsg = WGS84_EPSG
    else:
        try:
            _utm_zone_hemisphere(epsg)
        except ValueError:
            return {
                'source': 'GEOTIFF',
                'crs': f'EPSG:{epsg}',
                'epsg': int(epsg),
                'projected_bounds': {
                    'min_x': min_x, 'min_y': min_y, 'max_x': max_x, 'max_y': max_y,
                },
                'warning': f'EPSG:{epsg} 已读取，但当前仅支持 4326 与 WGS84 UTM 自动换算',
            }
        projected = (min_x, min_y, max_x, max_y)
        corners = (
            utm_to_latlon(min_x, min_y, epsg),
            utm_to_latlon(max_x, min_y, epsg),
            utm_to_latlon(max_x, max_y, epsg),
            utm_to_latlon(min_x, max_y, epsg),
        )
        min_lon = min(point[1] for point in corners)
        max_lon = max(point[1] for point in corners)
        min_lat = min(point[0] for point in corners)
        max_lat = max(point[0] for point in corners)
        latlon = (min_lon, min_lat, max_lon, max_lat)
    min_lon, min_lat, max_lon, max_lat = latlon
    lat_center = (min_lat + max_lat) * 0.5
    lon_center = (min_lon + max_lon) * 0.5
    geo = {
        'source': 'GEOTIFF',
        'crs': f'EPSG:{epsg}',
        'epsg': int(epsg),
        'lat': lat_center,
        'lon': lon_center,
        'lat_min': min_lat,
        'lat_max': max_lat,
        'lon_min': min_lon,
        'lon_max': max_lon,
        'span_x': (max_lon - min_lon) * meters_per_degree_lon(lat_center),
        'span_y': (max_lat - min_lat) * meters_per_degree_lat(),
    }
    if projected is not None:
        geo['projected_bounds'] = {
            'min_x': projected[0], 'min_y': projected[1],
            'max_x': projected[2], 'max_y': projected[3],
        }
    return geo


def manual_geo(width, depth, lat, lon, epsg, center_x=0.0, center_y=0.0):
    epsg = parse_epsg(epsg)
    lat = float(lat)
    lon = float(lon)
    width = max(float(width), 1.0)
    depth = max(float(depth), 1.0)
    projected = None
    if epsg == WGS84_EPSG:
        lat_center = lat
        lon_center = lon
        lat_span = depth / meters_per_degree_lat()
        lon_span = width / meters_per_degree_lon(lat_center)
    else:
        center_e, center_n, zone, hemisphere = latlon_to_utm(lat, lon, epsg)
        center_e += float(center_x)
        center_n += float(center_y)
        min_e, max_e = center_e - width / 2.0, center_e + width / 2.0
        min_n, max_n = center_n - depth / 2.0, center_n + depth / 2.0
        corners = (
            utm_to_latlon(min_e, min_n, epsg),
            utm_to_latlon(max_e, min_n, epsg),
            utm_to_latlon(max_e, max_n, epsg),
            utm_to_latlon(min_e, max_n, epsg),
        )
        lat_center = sum(point[0] for point in corners) / 4.0
        lon_center = sum(point[1] for point in corners) / 4.0
        min_lat = min(point[0] for point in corners)
        max_lat = max(point[0] for point in corners)
        min_lon = min(point[1] for point in corners)
        max_lon = max(point[1] for point in corners)
        projected = {
            'min_x': min_e, 'min_y': min_n, 'max_x': max_e, 'max_y': max_n,
        }
    if epsg == WGS84_EPSG:
        min_lat = lat_center - depth / 2.0 / meters_per_degree_lat()
        max_lat = lat_center + depth / 2.0 / meters_per_degree_lat()
        min_lon = lon_center - width / 2.0 / meters_per_degree_lon(lat_center)
        max_lon = lon_center + width / 2.0 / meters_per_degree_lon(lat_center)
    geo = {
        'source': 'MANUAL_ANCHOR',
        'crs': f'EPSG:{epsg}',
        'epsg': epsg,
        'crs_name': crs_name(epsg),
        'lat': lat_center,
        'lon': lon_center,
        'lat_min': min_lat,
        'lat_max': max_lat,
        'lon_min': min_lon,
        'lon_max': max_lon,
        'span_x': width,
        'span_y': depth,
        'scene_anchor': {'x': float(center_x), 'y': float(center_y)},
    }
    if projected is not None:
        geo['projected_bounds'] = projected
    return geo


def prepare_terrain_geo(data, settings):
    if getattr(settings, 'geo_anchor_enabled', False):
        return manual_geo(
            data.width, data.depth,
            getattr(settings, 'geo_anchor_lat', 0.0),
            getattr(settings, 'geo_anchor_lon', 0.0),
            getattr(settings, 'geo_crs', 'EPSG:4326'),
            getattr(settings, 'geo_anchor_x', 0.0),
            getattr(settings, 'geo_anchor_y', 0.0),
        )
    geo = getattr(data, 'geo', None)
    return geo if isinstance(geo, dict) else None


def apply_manual_anchor(scene, settings):
    from .conform import get_terrain_data
    from .project import update_stage

    obj = getattr(settings, 'terrain_object', None) or bpy.data.objects.get('CSS_Terrain')
    if obj is None:
        raise ValueError('尚未生成地形')
    data = get_terrain_data(settings)
    geo = manual_geo(
        data.width, data.depth,
        settings.geo_anchor_lat, settings.geo_anchor_lon,
        settings.geo_crs, settings.geo_anchor_x, settings.geo_anchor_y,
    )
    obj['cf_geo'] = json.dumps(geo, ensure_ascii=False, sort_keys=True)
    obj['cf_crs'] = geo['crs']
    settings.geo_info = (
        f"手工锚点：{geo['crs_name']}，中心 {geo['lat']:.6f}, {geo['lon']:.6f}"
    )
    settings.status = 'GIS 配准已写入地形对象'
    update_stage(scene, 'georef', crs=geo['crs'], source='manual_anchor')
    print(f'[CityForge] {settings.status}')
    return geo


def clear_georef(scene, settings):
    obj = getattr(settings, 'terrain_object', None) or bpy.data.objects.get('CSS_Terrain')
    if obj is not None:
        for key in ('cf_geo', 'cf_crs'):
            if key in obj:
                del obj[key]
    settings.geo_info = '未配置地理配准'
    settings.status = '已清除地形地理配准'
    print(f'[CityForge] {settings.status}')
