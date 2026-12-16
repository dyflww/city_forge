"""参考图足迹规划：把参考图矢量化，生成随图变化的建筑体量、道路与沿街设施。

从 CityLayoutStudio 的严格布局能力整合而来，适配 CityForge 的地形、烘焙与
材质分类链路：生成对象带 ``cf_plan_layout`` 标记，可直接进入“③ 烘焙跟随”，
其建筑/道路/设施材质名命中 ``conform._material_category`` 的内置规则。
"""

import json
import math
import os
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np
from .project import ROLE_BUILDING, ROLE_LAYOUT, ROLE_PROP, ROLE_ROAD, mark_object, update_stage

PLAN_COLLECTION = 'CSS_Plan'
PLAN_BUILDINGS = 'CF_Plan_Buildings'
PLAN_ROADS = 'CF_Plan_Roads'
PLAN_MARKINGS = 'CF_Plan_Road_Markings'
PLAN_LIGHTS = 'CF_Plan_StreetLights'
PLAN_TREES = 'CF_Plan_StreetTrees'
ROUTE_PREFIX = 'CF_Plan_Route_'
PLAN_TAG = 'cf_plan_layout'
ROUTE_TAG = 'cf_plan_route'

FOUNDATION_DEPTH = 1.5
ROAD_LIFT = 0.02
CURB_HEIGHT = 0.15
MAX_FURNITURE = 4000
MAX_PROCESS_DIM = 384
MAX_IMAGE_PIXELS = 4096 * 4096


# ---------------------------------------------------------------- 材质 / 集合

def _ensure_material(name, rgba, roughness=0.7, metallic=0.0):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    rgba = tuple(rgba)
    if len(rgba) == 3:
        rgba = rgba + (1.0,)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Base Color'].default_value = rgba
    if 'Roughness' in bsdf.inputs:
        bsdf.inputs['Roughness'].default_value = roughness
    if 'Metallic' in bsdf.inputs:
        bsdf.inputs['Metallic'].default_value = metallic
    material.node_tree.links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
    material.diffuse_color = rgba
    return material


def _emissive_material(name, rgba, strength=3.0):
    material = _ensure_material(name, rgba, 0.4)
    rgba = tuple(rgba)
    if len(rgba) == 3:
        rgba = rgba + (1.0,)
    shader = material.node_tree.nodes.get('Principled BSDF')
    if shader is not None:
        if 'Emission Color' in shader.inputs:
            shader.inputs['Emission Color'].default_value = rgba
        if 'Emission Strength' in shader.inputs:
            shader.inputs['Emission Strength'].default_value = strength
    return material


def _owned_collection(scene):
    collection = bpy.data.collections.get(PLAN_COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(PLAN_COLLECTION)
        scene.collection.children.link(collection)
    return collection


def _build_mesh_object(name, verts, faces, mats, materials, collection):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.validate()
    mesh.update()
    for material in materials:
        mesh.materials.append(material)
    if mats:
        mesh.polygons.foreach_set('material_index', np.asarray(mats, dtype=np.int32))
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj[PLAN_TAG] = True
    mark_object(obj, ROLE_LAYOUT, source_module='city_forge.plan_layout', stage='layout')
    return obj


def clear_plan_layout(scene_or_context):
    """删除全部由足迹规划生成的对象（含其网格/曲线数据）。"""
    scene = getattr(scene_or_context, 'scene', scene_or_context)
    del scene
    for obj in list(bpy.data.objects):
        if not obj.get(PLAN_TAG):
            continue
        kind = obj.type
        data = obj.data if kind in {'MESH', 'CURVE'} else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            if kind == 'MESH':
                bpy.data.meshes.remove(data)
            elif kind == 'CURVE':
                bpy.data.curves.remove(data)
    collection = bpy.data.collections.get(PLAN_COLLECTION)
    if collection is not None and not collection.objects and not collection.children:
        bpy.data.collections.remove(collection)


# ---------------------------------------------------------------- 图像读取 / 分类

def _read_rgb(path):
    from .layout_image import _read_image_rgb
    if not path or not os.path.isfile(path):
        raise ValueError(f"参考图不存在：{path or '未选择'}")
    try:
        return _read_image_rgb(path)
    except Exception as exc:
        raise ValueError(f"参考图读取失败：{exc}") from exc


def _decimate(size, limit):
    if size <= limit:
        return np.arange(size)
    return np.unique(np.linspace(0, size - 1, limit).astype(np.int64))


def _majority(mask):
    if not mask.any():
        return mask
    acc = np.zeros(mask.shape, dtype=np.int16)
    padded = np.pad(mask.astype(np.int16), 1)
    h, w = mask.shape
    for dy in range(3):
        for dx in range(3):
            acc += padded[dy:dy + h, dx:dx + w]
    return acc >= 5


def _classify_plan_arrays(rgb, width, height, settings):
    from . import segmentation

    return segmentation.classify(rgb, width, height, settings, context=bpy.context)


# ---------------------------------------------------------------- 掩膜 → 足迹 / 路线

def label_components(mask):
    height, width = mask.shape
    labels = np.zeros((height, width), dtype=np.int32)
    components = []
    coords = np.argwhere(mask)
    for start_y, start_x in coords:
        if labels[start_y, start_x] != 0:
            continue
        label = len(components) + 1
        stack = [(int(start_y), int(start_x))]
        labels[start_y, start_x] = label
        pixels_y = []
        pixels_x = []
        while stack:
            cy, cx = stack.pop()
            pixels_y.append(cy)
            pixels_x.append(cx)
            for ny in (cy - 1, cy, cy + 1):
                if ny < 0 or ny >= height:
                    continue
                for nx in (cx - 1, cx, cx + 1):
                    if nx < 0 or nx >= width or (ny == cy and nx == cx):
                        continue
                    if mask[ny, nx] and labels[ny, nx] == 0:
                        labels[ny, nx] = label
                        stack.append((ny, nx))
        components.append({
            'label': label,
            'ys': np.asarray(pixels_y, dtype=np.int64),
            'xs': np.asarray(pixels_x, dtype=np.int64),
        })
    return components


def _trace_contour(mask, ys, xs):
    pixels = set(zip(ys.tolist(), xs.tolist()))
    edges = {}
    for y, x in pixels:
        if (y - 1, x) not in pixels:
            edges[(x, y)] = (x + 1, y)
        if (y, x + 1) not in pixels:
            edges[(x + 1, y)] = (x + 1, y + 1)
        if (y + 1, x) not in pixels:
            edges[(x + 1, y + 1)] = (x, y + 1)
        if (y, x - 1) not in pixels:
            edges[(x, y + 1)] = (x, y)
    if not edges:
        return []
    visited = set()
    best = []
    for start in list(edges.keys()):
        if start in visited:
            continue
        loop = [start]
        visited.add(start)
        current = edges[start]
        while current != start:
            if current in visited or current not in edges:
                loop = []
                break
            visited.add(current)
            loop.append(current)
            current = edges[current]
        if len(loop) > len(best):
            best = loop
    return best


def _rdp(points, tolerance):
    if len(points) < 3:
        return points
    keep = np.zeros(len(points), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        if last <= first + 1:
            continue
        segment = points[last] - points[first]
        length = math.hypot(segment[0], segment[1])
        if length < 1e-9:
            distances = np.hypot(
                points[first + 1:last, 0] - points[first, 0],
                points[first + 1:last, 1] - points[first, 1],
            )
        else:
            rel = points[first + 1:last] - points[first]
            distances = np.abs(
                rel[:, 0] * segment[1] - rel[:, 1] * segment[0]
            ) / length
        index = int(np.argmax(distances))
        if distances[index] > tolerance:
            split = first + 1 + index
            keep[split] = True
            stack.append((first, split))
            stack.append((split, last))
    return points[keep]


def _signed_area(points):
    x = points[:, 0]
    y = points[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _world_points(pixel_points, bounds, width, height):
    xmin, xmax, ymin, ymax = bounds
    points = np.asarray(pixel_points, dtype=np.float64)
    world = np.empty_like(points)
    world[:, 0] = xmin + (points[:, 0] + 0.5) / width * (xmax - xmin)
    world[:, 1] = ymin + (points[:, 1] + 0.5) / height * (ymax - ymin)
    return world


def _thin(mask, max_iter=48):
    skeleton = mask.astype(np.uint8)
    for _ in range(max_iter):
        changed = False
        for step in (0, 1):
            padded = np.pad(skeleton, 1)
            p2 = padded[0:-2, 1:-1]
            p3 = padded[0:-2, 2:]
            p4 = padded[1:-1, 2:]
            p5 = padded[2:, 2:]
            p6 = padded[2:, 1:-1]
            p7 = padded[2:, 0:-2]
            p8 = padded[1:-1, 0:-2]
            p9 = padded[0:-2, 0:-2]
            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            sequence = [p2, p3, p4, p5, p6, p7, p8, p9, p2]
            transitions = np.zeros(skeleton.shape, dtype=np.uint8)
            for index in range(8):
                transitions += (
                    (sequence[index] == 0) & (sequence[index + 1] == 1)
                ).astype(np.uint8)
            condition = (
                (skeleton == 1)
                & (neighbors >= 2)
                & (neighbors <= 6)
                & (transitions == 1)
            )
            if step == 0:
                condition &= (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
            else:
                condition &= (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            if condition.any():
                skeleton[condition] = 0
                changed = True
        if not changed:
            break
    return skeleton.astype(bool)


def _trace_skeleton(skeleton):
    height, width = skeleton.shape
    padded = np.pad(skeleton.astype(np.uint8), 1)
    neighbor_count = np.zeros(skeleton.shape, dtype=np.uint8)
    for dy in range(3):
        for dx in range(3):
            if dy == 1 and dx == 1:
                continue
            neighbor_count += padded[dy:dy + height, dx:dx + width]
    neighbor_count[~skeleton] = 0
    offsets = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]

    def neighbors(x, y):
        found = []
        for dx, dy in offsets:
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height and skeleton[ny, nx]:
                found.append((nx, ny))
        return found

    breakpoints = {
        (int(x), int(y))
        for y, x in np.argwhere(skeleton & (neighbor_count != 2))
    }
    visited_edges = set()
    lines = []

    def walk(start, first):
        line = [start, first]
        visited_edges.add(frozenset((start, first)))
        previous, current = start, first
        while current not in breakpoints:
            candidates = [
                item for item in neighbors(*current)
                if item != previous and frozenset((current, item)) not in visited_edges
            ]
            if not candidates:
                break
            nxt = candidates[0]
            visited_edges.add(frozenset((current, nxt)))
            line.append(nxt)
            previous, current = current, nxt
        return line

    for start in breakpoints:
        for first in neighbors(*start):
            if frozenset((start, first)) in visited_edges:
                continue
            lines.append(walk(start, first))
    remaining = [(int(x), int(y)) for y, x in np.argwhere(skeleton)]
    for pixel in remaining:
        available = [
            item for item in neighbors(*pixel)
            if frozenset((pixel, item)) not in visited_edges
        ]
        if not available:
            continue
        lines.append(walk(pixel, available[0]))
    return [line for line in lines if len(line) >= 3]


def chain_routes(lines, join_tolerance):
    routes = []
    ordered = sorted(lines, key=len, reverse=True)
    for line in ordered:
        line = [np.asarray(line, dtype=np.float64)]
        best = None
        for index, route in enumerate(routes):
            head = route[0][0]
            tail = route[-1][-1]
            for route_end, attach_point in (('head', head), ('tail', tail)):
                for line_end, point in (('head', line[0][0]), ('tail', line[0][-1])):
                    distance = float(np.hypot(*(attach_point - point)))
                    if distance <= join_tolerance:
                        if best is None or distance < best[0]:
                            best = (distance, index, route_end, line_end)
        if best is None:
            routes.append(list(line))
            continue
        _, index, route_end, line_end = best
        segment = line[0]
        if line_end == 'head':
            segment = segment[::-1]
        if route_end == 'head':
            routes[index].insert(0, segment)
        else:
            routes[index].append(segment)
    merged = []
    for route in routes:
        merged.append(np.concatenate(route))
    return merged


def _route_length(points):
    if len(points) < 2:
        return 0.0
    deltas = np.diff(points, axis=0)
    return float(np.sum(np.hypot(deltas[:, 0], deltas[:, 1])))


def _component_polygon(mask, component, bounds, grid_dims, simplify_tol):
    contour = _trace_contour(mask, component['ys'], component['xs'])
    if len(contour) < 4:
        return None
    pixel_points = np.asarray(contour, dtype=np.float64)
    pixel_points = _rdp(pixel_points, simplify_tol)
    if len(pixel_points) < 3:
        return None
    world = _world_points(pixel_points, bounds, grid_dims[0], grid_dims[1])
    if abs(_signed_area(world)) < 4.0:
        return None
    return world


def _inside_bounds(point, bounds, pad=0.5):
    return (
        bounds[0] - pad <= point[0] <= bounds[1] + pad
        and bounds[2] - pad <= point[1] <= bounds[3] + pad
    )


def _clip_polyline(points, bounds, pad=0.5):
    """裁剪折线到地形范围，返回仍含至少 2 个点的子段列表。"""
    segments = []
    current = []
    for point in points:
        if _inside_bounds(point, bounds, pad):
            current.append(point)
        else:
            if len(current) >= 2:
                segments.append(np.asarray(current, dtype=np.float64))
            current = []
    if len(current) >= 2:
        segments.append(np.asarray(current, dtype=np.float64))
    return segments


# ---------------------------------------------------------------- 场景映射 / 采样

def plan_scale_factor(settings):
    try:
        factor = float(getattr(settings, 'plan_scale_factor', 1.0))
    except (TypeError, ValueError):
        return 1.0
    return factor if math.isfinite(factor) and factor > 0.0 else 1.0


def scale_plan_bounds(bounds, factor):
    xmin, xmax, ymin, ymax = (float(value) for value in bounds)
    factor = float(factor)
    center_x = (xmin + xmax) * 0.5
    center_y = (ymin + ymax) * 0.5
    half_x = (xmax - xmin) * 0.5 * factor
    half_y = (ymax - ymin) * 0.5 * factor
    return (
        center_x - half_x, center_x + half_x,
        center_y - half_y, center_y + half_y,
    )


def apply_plan_scale_uv(settings, u, v):
    factor = plan_scale_factor(settings)
    if abs(factor - 1.0) <= 1e-9:
        return u, v
    return 0.5 + (np.asarray(u) - 0.5) / factor, 0.5 + (np.asarray(v) - 0.5) / factor


def _terrain_sampler(settings):
    from .conform import get_terrain_data
    try:
        data = get_terrain_data(settings)
    except Exception:
        return None, None

    def sample(points):
        points = np.asarray(points, dtype=np.float64)
        if points.size == 0:
            return np.zeros(0, dtype=np.float64)
        return data.sample(points[:, 0], points[:, 1])

    return sample, data


def _terrain_object(settings):
    from .terrain import TERRAIN_OBJECT
    obj = settings.terrain_object
    if obj is None or obj.name not in bpy.data.objects:
        obj = bpy.data.objects.get(TERRAIN_OBJECT)
    return obj


def _geo_world_bounds(meta, terrain_data, terrain_obj):
    """把带地理范围的参考图经纬度范围换算为场景世界 XY 包围盒。"""
    geo = getattr(terrain_data, 'geo', None) if terrain_data is not None else None
    if not geo or terrain_obj is None:
        return None
    try:
        min_lon = float(meta['min_lon'])
        max_lon = float(meta['max_lon'])
        min_lat = float(meta['min_lat'])
        max_lat = float(meta['max_lat'])
    except (KeyError, TypeError, ValueError):
        return None
    if max_lon <= min_lon or max_lat <= min_lat:
        return None
    from mathutils import Vector
    from .sampler import meters_per_degree_lat, meters_per_degree_lon
    geo_min_lon = geo.get('lon_min')
    geo_max_lon = geo.get('lon_max')
    geo_min_lat = geo.get('lat_min')
    geo_max_lat = geo.get('lat_max')
    width = float(getattr(terrain_data, 'width', 0.0) or 0.0)
    depth = float(getattr(terrain_data, 'depth', 0.0) or 0.0)
    matrix = terrain_obj.matrix_world

    def to_world(lon, lat):
        if (None not in (geo_min_lon, geo_max_lon, geo_min_lat, geo_max_lat)
                and width > 0 and depth > 0):
            fx = (lon - float(geo_min_lon)) / (float(geo_max_lon) - float(geo_min_lon))
            fy = (lat - float(geo_min_lat)) / (float(geo_max_lat) - float(geo_min_lat))
            lx = fx * width - width / 2.0
            ly = fy * depth - depth / 2.0
        else:
            base_lat = float(geo.get('lat', 0.0))
            base_lon = float(geo.get('lon', 0.0))
            lx = (lon - base_lon) * meters_per_degree_lon(base_lat)
            ly = (lat - base_lat) * meters_per_degree_lat()
        point = matrix @ Vector((lx, ly, 0.0))
        return point.x, point.y

    corners = [
        to_world(min_lon, min_lat), to_world(max_lon, min_lat),
        to_world(max_lon, max_lat), to_world(min_lon, max_lat),
    ]
    xs = [item[0] for item in corners]
    ys = [item[1] for item in corners]
    return min(xs), max(xs), min(ys), max(ys)


def plan_bounds(context, settings, terrain_obj=None, terrain_data=None):
    """返回 (映射包围盒, 裁剪包围盒或 None)。

    - 参考图带地理范围且地形有地理锚点时：按经纬度对齐到地形；
    - 否则有地形：铺满地形范围；
    - 否则有布局对象：铺满布局对象范围；
    - 都没有：使用地形尺寸设置居中。

    图纸比例会围绕映射中心缩放XY范围，不改变地形和已有对象。若缩放后的
    映射超出来源地形或布局边界，裁剪仍使用原始边界，避免城市生成到边界外。
    """
    from .layout_image import _load_geo_meta, _world_xy_bounds
    factor = plan_scale_factor(settings)

    def finish(bounds, clip_bounds=None, scaled_clip=None):
        if abs(factor - 1.0) <= 1e-9:
            return bounds, clip_bounds
        return scale_plan_bounds(bounds, factor), clip_bounds or scaled_clip

    terrain_bounds = None
    if terrain_obj is not None:
        try:
            terrain_bounds = _world_xy_bounds(terrain_obj)
        except Exception:
            terrain_bounds = None
    meta = _load_geo_meta(settings)
    if meta is not None and terrain_data is not None and terrain_obj is not None:
        geo_bounds = _geo_world_bounds(meta, terrain_data, terrain_obj)
        if geo_bounds is not None:
            return finish(geo_bounds, terrain_bounds, terrain_bounds)
    if terrain_bounds is not None:
        return finish(terrain_bounds, None, terrain_bounds)
    from .conform import find_layout_object
    try:
        target = find_layout_object(context, settings)
    except Exception:
        target = None
    if target is not None and target.type == 'MESH':
        try:
            target_bounds = _world_xy_bounds(target)
        except Exception:
            target_bounds = None
        if target_bounds is not None:
            return finish(target_bounds, None, target_bounds)
    half_w = max(float(settings.width), 1.0) * 0.5
    half_d = max(float(settings.depth), 1.0) * 0.5
    return finish((-half_w, half_w, -half_d, half_d))


# ---------------------------------------------------------------- 体量挤出

def _tier_plan(style, rng, inset, max_tiers, ground, height):
    """返回 [(每级内缩厚度, 该级顶部z), ...]，首级厚度为 0。"""
    top = ground + height
    if style == 'MIXED':
        pick = float(rng.random())
        style = 'SETBACK' if pick < 0.40 else ('PODIUM' if pick < 0.80 else 'SIMPLE')
    if style not in {'SETBACK', 'PODIUM'}:
        return [(0.0, top)]
    inset_scale = 0.7 + 0.6 * float(rng.random())
    if style == 'PODIUM':
        podium_top = ground + height * (0.18 + 0.12 * float(rng.random()))
        return [(inset_scale * inset, podium_top), (0.0, top)]
    tiers = 2 if max_tiers < 3 else (3 if float(rng.random()) < 0.55 else min(max_tiers, 4))
    weights = rng.uniform(0.8, 1.2, tiers)
    weights /= weights.sum()
    plan = []
    accumulated = 0.0
    for index in range(tiers):
        accumulated += float(weights[index])
        thickness = inset_scale * inset if index < tiers - 1 else 0.0
        upper = top if index == tiers - 1 else ground + height * accumulated
        plan.append((thickness, upper))
    return plan


def _extrude_tiers(bm, points, bottom, plan):
    poly_verts = [bm.verts.new((float(x), float(y), bottom)) for x, y in points]
    current = bm.faces.new(poly_verts)
    current.material_index = 1
    current_z = bottom
    for thickness, tier_top in plan:
        ret = bmesh.ops.extrude_face_region(bm, geom=[current])
        new_verts = [g for g in ret['geom'] if isinstance(g, bmesh.types.BMVert)]
        new_faces = [g for g in ret['geom'] if isinstance(g, bmesh.types.BMFace)]
        bmesh.ops.translate(bm, vec=(0.0, 0.0, tier_top - current_z), verts=new_verts)
        current_z = tier_top
        kept = set(new_verts)
        cap = next(f for f in new_faces if all(v in kept for v in f.verts))
        for face_item in new_faces:
            face_item.material_index = 0
        cap.material_index = 1
        current = cap
        if thickness <= 0.05:
            continue
        coords = np.asarray([(v.co.x, v.co.y) for v in cap.verts])
        center = coords.mean(axis=0)
        radius = float(np.linalg.norm(coords - center, axis=1).mean())
        usable = min(thickness, radius * 0.35)
        if usable < 0.05:
            continue
        res = bmesh.ops.inset_region(
            bm, faces=[cap], thickness=usable, depth=0.0, use_even_offset=True
        )
        for face_item in res['faces']:
            face_item.material_index = 1


def build_buildings(scene, settings, buildings):
    wall_material = _ensure_material('CF_Building_Wall', (0.63, 0.60, 0.54), 0.8)
    roof_material = _ensure_material('CF_Building_Roof', (0.34, 0.36, 0.40), 0.7)
    rng = np.random.default_rng(int(settings.plan_seed) + 431)
    style = settings.plan_massing_style
    inset = float(settings.plan_massing_inset)
    max_tiers = int(settings.plan_massing_tiers)
    bm = bmesh.new()
    placed = 0
    records = []
    for item in buildings:
        points = np.asarray(item['poly'], dtype=np.float64)
        if len(points) < 3:
            continue
        if _signed_area(points) < 0:
            points = points[::-1]
        ground = float(item.get('ground_z', 0.0))
        height = max(float(item['height']), 0.5)
        plan = _tier_plan(style, rng, inset, max_tiers, ground, height)
        _extrude_tiers(bm, points, ground - FOUNDATION_DEPTH, plan)
        records.append({
            'min_x': round(float(points[:, 0].min()), 3),
            'max_x': round(float(points[:, 0].max()), 3),
            'min_y': round(float(points[:, 1].min()), 3),
            'max_y': round(float(points[:, 1].max()), 3),
            'ground_z': round(ground, 3),
            'height': round(height, 3),
            'poly': [
                [round(float(x), 3), round(float(y), 3)]
                for x, y in points
            ],
        })
        placed += 1
    if placed == 0:
        bm.free()
        return None, 0
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    mesh = bpy.data.meshes.new(PLAN_BUILDINGS)
    bm.to_mesh(mesh)
    bm.free()
    mesh.validate()
    mesh.materials.append(wall_material)
    mesh.materials.append(roof_material)
    mesh.update()
    collection = _owned_collection(scene)
    obj = bpy.data.objects.new(PLAN_BUILDINGS, mesh)
    collection.objects.link(obj)
    obj[PLAN_TAG] = True
    obj['cf_plan_kind'] = 'buildings'
    mark_object(obj, ROLE_BUILDING, source_module='city_forge.plan_layout', stage='layout')
    obj['cf_plan_building_count'] = placed
    obj['cf_plan_building_records'] = json.dumps(records, ensure_ascii=False)
    return obj, placed


# ---------------------------------------------------------------- 路线 / 道路 / 设施

def create_route_curves(scene, routes, sampler=None):
    collection = _owned_collection(scene)
    created = []
    for index, route in enumerate(routes):
        points = np.asarray(route, dtype=np.float64)
        if len(points) < 2:
            continue
        if sampler is not None:
            heights = sampler(points) + 0.06
        else:
            heights = np.full(len(points), 0.06)
        name = f"{ROUTE_PREFIX}{index:02d}"
        curve = bpy.data.curves.new(name, 'CURVE')
        curve.dimensions = '3D'
        curve.use_path = True
        spline = curve.splines.new('POLY')
        spline.points.add(len(points) - 1)
        for point, (x, y), z in zip(spline.points, points, heights):
            point.co = (float(x), float(y), float(z), 1.0)
        obj = bpy.data.objects.new(name, curve)
        collection.objects.link(obj)
        obj[PLAN_TAG] = True
        obj[ROUTE_TAG] = True
        mark_object(obj, ROLE_ROAD, source_module='city_forge.plan_layout', stage='layout')
        obj['cf_plan_kind'] = 'route'
        obj['cf_plan_route_length'] = _route_length(points)
        obj.hide_render = True
        obj.display_type = 'WIRE'
        created.append(obj)
    return created


def _clean_polyline(points, min_step=0.35):
    points = np.asarray(points, dtype=np.float64)
    if len(points) < 2:
        return points
    keep = np.ones(len(points), dtype=bool)
    keep[1:] = np.linalg.norm(np.diff(points, axis=0), axis=1) > min_step
    return points[keep]


def _edges(points, offset):
    count = len(points)
    tangent = np.zeros_like(points)
    tangent[1:-1] = points[2:] - points[:-2]
    tangent[0] = points[1] - points[0]
    tangent[-1] = points[-1] - points[-2]
    lengths = np.linalg.norm(tangent, axis=1)
    lengths[lengths < 1e-9] = 1.0
    tangent /= lengths[:, None]
    normal = np.column_stack((tangent[:, 1], -tangent[:, 0]))
    scale = np.ones(count)
    if count >= 3:
        dots = (normal[:-2] * normal[2:]).sum(axis=1)
        scale[1:-1] = 1.0 / np.clip(dots, 0.4, 1.0)
    return points + normal * (offset * scale)[:, None]


def _append_strip(verts, faces, mats, mat_index, edge_a, edge_b, z_a, z_b):
    count = len(edge_a)
    base = len(verts)
    verts.extend((float(x), float(y), float(z)) for (x, y), z in zip(edge_a, z_a))
    verts.extend((float(x), float(y), float(z)) for (x, y), z in zip(edge_b, z_b))
    for index in range(count - 1):
        faces.append((
            base + index, base + count + index,
            base + count + index + 1, base + index + 1,
        ))
        mats.append(mat_index)


def build_road_surfaces(scene, polylines, sampler, settings):
    road_material = _ensure_material('CF_Road_Asphalt', (0.12, 0.13, 0.15), 0.9)
    sidewalk_material = _ensure_material('CF_Sidewalk', (0.56, 0.54, 0.50), 0.9)
    half = max(float(settings.plan_road_width), 0.5) * 0.5
    sidewalk = max(float(settings.plan_sidewalk_width), 0.0)
    verts = []
    faces = []
    mats = []
    level_used = 0
    cleaned = []
    for points in polylines:
        points = _clean_polyline(points)
        if len(points) < 2:
            continue
        cleaned.append(points)
        ground = (
            sampler(points) if sampler is not None
            else np.zeros(len(points), dtype=np.float64)
        )
        lift = ROAD_LIFT + level_used * 0.0006
        level_used += 1
        z_road = ground + lift
        right = _edges(points, half)
        left = _edges(points, -half)
        _append_strip(verts, faces, mats, 0, left, right, z_road, z_road)
        if sidewalk < 0.05:
            continue
        right_out = _edges(points, half + sidewalk)
        left_out = _edges(points, -(half + sidewalk))
        z_walk = ground + CURB_HEIGHT + lift
        _append_strip(verts, faces, mats, 1, left_out, left, z_walk, z_walk)
        _append_strip(verts, faces, mats, 1, left, left, z_walk, z_road)
        _append_strip(verts, faces, mats, 1, right, right_out, z_walk, z_walk)
        _append_strip(verts, faces, mats, 1, right, right, z_road, z_walk)
    if not faces:
        return None
    collection = _owned_collection(scene)
    obj = _build_mesh_object(
        PLAN_ROADS, verts, faces, mats,
        [road_material, sidewalk_material], collection,
    )
    obj['cf_plan_kind'] = 'roads'
    obj['cf_plan_road_count'] = level_used
    if settings.plan_road_markings:
        _build_center_markings(scene, cleaned, sampler, collection)
    return obj


def _build_center_markings(scene, polylines, sampler, collection):
    verts = []
    faces = []
    for source in polylines:
        points = _clean_polyline(source)
        if len(points) < 2:
            continue
        segments = np.diff(points, axis=0)
        lengths = np.linalg.norm(segments, axis=1)
        total = float(lengths.sum())
        if total < 8.0:
            continue
        cumulative = np.concatenate(([0.0], np.cumsum(lengths)))
        distance = 4.0
        while distance + 4.0 < total:
            end = min(distance + 3.0, total)
            i0 = min(int(np.searchsorted(cumulative, distance, side='right') - 1), len(segments) - 1)
            i1 = min(int(np.searchsorted(cumulative, end, side='right') - 1), len(segments) - 1)
            t0 = (distance - cumulative[i0]) / max(lengths[i0], 1e-9)
            t1 = (end - cumulative[i1]) / max(lengths[i1], 1e-9)
            p0 = points[i0] + segments[i0] * t0
            p1 = points[i1] + segments[i1] * t1
            delta = p1 - p0
            length = float(np.linalg.norm(delta))
            if length > 0.1:
                tangent = delta / length
                normal = np.array([-tangent[1], tangent[0]]) * 0.12
                corners = (p0 - normal, p0 + normal, p1 + normal, p1 - normal)
                base = len(verts)
                verts.extend((float(x), float(y), ROAD_LIFT + 0.012) for x, y in corners)
                faces.append((base, base + 1, base + 2, base + 3))
            distance += 6.0
    if not faces:
        return None
    if sampler is not None:
        xy = np.asarray([(x, y) for x, y, _ in verts], dtype=np.float64)
        heights = sampler(xy) + ROAD_LIFT + 0.012
        verts = [(x, y, float(z)) for (x, y, _), z in zip(verts, heights)]
    material = _ensure_material('CF_Road_Marking', (0.94, 0.91, 0.68), 0.7)
    obj = _build_mesh_object(
        PLAN_MARKINGS, verts, faces, [0] * len(faces), [material], collection,
    )
    obj['cf_plan_kind'] = 'markings'
    return obj


def _decimated(points, step=2.0):
    if len(points) < 3:
        return points
    cumulative = np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))
    if cumulative[-1] < step:
        return points
    samples = np.arange(0.0, cumulative[-1], step)
    indexes = np.clip(np.searchsorted(cumulative, samples), 1, len(points) - 1)
    return points[indexes]


def _walk_route(points, spacing, rng, jitter=0.0):
    seg = np.diff(points, axis=0)
    lengths = np.linalg.norm(seg, axis=1)
    total = float(lengths.sum())
    if total < spacing:
        return []
    cumulative = np.cumsum(lengths)
    spots = []
    distance = spacing * 0.5
    if jitter:
        distance += (float(rng.random()) - 0.5) * jitter
    while distance < total:
        index = min(int(np.searchsorted(cumulative, distance)), len(seg) - 1)
        before = cumulative[index] - lengths[index]
        ratio = (distance - before) / max(lengths[index], 1e-9)
        point = points[index] + seg[index] * ratio
        tangent = seg[index] / max(lengths[index], 1e-9)
        spots.append((float(point[0]), float(point[1]),
                      float(tangent[0]), float(tangent[1])))
        step = spacing + (
            (float(rng.random()) - 0.5) * jitter if jitter else 0.0
        )
        distance += step
    return spots


def _clear_of_others(x, y, others, threshold):
    limit = threshold * threshold
    for cloud in others:
        delta_x = cloud[:, 0] - x
        delta_y = cloud[:, 1] - y
        if float(np.min(delta_x * delta_x + delta_y * delta_y)) < limit:
            return False
    return True


def _cylinder(verts, faces, mats, mat, z0, z1, radius, sides=6):
    base = len(verts)
    for z in (z0, z1):
        for index in range(sides):
            angle = 2.0 * math.pi * index / sides
            verts.append((radius * math.cos(angle), radius * math.sin(angle), z))
    for index in range(sides):
        nxt = (index + 1) % sides
        faces.append((base + index, base + nxt, base + sides + nxt, base + sides + index))
        mats.append(mat)
    center = len(verts)
    verts.append((0.0, 0.0, z1))
    for index in range(sides):
        nxt = (index + 1) % sides
        faces.append((base + sides + index, base + sides + nxt, center))
        mats.append(mat)


def _cone(verts, faces, mats, mat, radius, z_base, z_apex, sides=8):
    base = len(verts)
    for index in range(sides):
        angle = 2.0 * math.pi * index / sides
        verts.append((radius * math.cos(angle), radius * math.sin(angle), z_base))
    apex = len(verts)
    verts.append((0.0, 0.0, z_apex))
    for index in range(sides):
        nxt = (index + 1) % sides
        faces.append((base + index, base + nxt, apex))
        mats.append(mat)
    hub = len(verts)
    verts.append((0.0, 0.0, z_base))
    for index in range(sides):
        nxt = (index + 1) % sides
        faces.append((base + nxt, base + index, hub))
        mats.append(mat)


def _proto_light():
    verts = []
    faces = []
    mats = []
    _cylinder(verts, faces, mats, 0, 0.0, 4.8, 0.08, sides=6)
    box_base = len(verts)
    for z in (4.66, 4.8):
        for x, y in ((0.02, -0.05), (1.05, -0.05), (1.05, 0.05), (0.02, 0.05)):
            verts.append((x, y, z))
    for face in (
        (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
    ):
        faces.append(tuple(box_base + index for index in face))
        mats.append(0)
    head = len(verts)
    for z in (4.52, 4.66):
        for x, y in ((0.82, -0.10), (1.15, -0.10), (1.15, 0.10), (0.82, 0.10)):
            verts.append((x, y, z))
    for face in (
        (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
    ):
        faces.append(tuple(head + index for index in face))
        mats.append(1)
    return verts, faces, mats


def _proto_tree():
    verts = []
    faces = []
    mats = []
    _cylinder(verts, faces, mats, 0, 0.0, 2.1, 0.13, sides=6)
    _cone(verts, faces, mats, 1, 1.45, 1.85, 4.3)
    _cone(verts, faces, mats, 1, 1.0, 3.1, 5.3)
    return verts, faces, mats


def _emit(verts, faces, mats, proto, x, y, z, yaw=0.0, scale=1.0):
    proto_verts, proto_faces, proto_mats = proto
    base = len(verts)
    cos_y = math.cos(yaw)
    sin_y = math.sin(yaw)
    for px, py, pz in proto_verts:
        px *= scale
        py *= scale
        pz *= scale
        verts.append((
            x + px * cos_y - py * sin_y,
            y + px * sin_y + py * cos_y,
            z + pz,
        ))
    for face in proto_faces:
        faces.append(tuple(base + index for index in face))
    mats.extend(proto_mats)


def build_street_furniture(scene, polylines, sampler, settings):
    sidewalk = max(float(settings.plan_sidewalk_width), 0.0)
    if sidewalk < 0.3:
        return 0, 0
    rng = np.random.default_rng(int(settings.plan_seed) + 977)
    half = max(float(settings.plan_road_width), 0.5) * 0.5
    offset = half + sidewalk * 0.55
    threshold = half + sidewalk + 1.0
    cleaned = [_clean_polyline(points) for points in polylines]
    clouds = [
        _decimated(points) if len(points) >= 3 else points for points in cleaned
    ]
    light_step = max(float(settings.plan_streetlight_spacing), 4.0)
    tree_step = max(float(settings.plan_streettree_spacing), 2.0)
    light_spots = []
    tree_spots = []
    for index, points in enumerate(cleaned):
        if len(points) < 2:
            continue
        others = [
            clouds[j] for j in range(len(clouds)) if j != index and len(clouds[j])
        ]
        side = 1.0
        for x, y, tx, ty in _walk_route(points, light_step, rng, light_step * 0.2):
            px = x + ty * offset * side
            py = y - tx * offset * side
            if _clear_of_others(px, py, others, threshold):
                yaw = math.atan2(-ty * side, -tx * side)
                light_spots.append((px, py, yaw))
            side = -side
            if len(light_spots) >= MAX_FURNITURE:
                break
        for side in (-1.0, 1.0):
            for x, y, tx, ty in _walk_route(points, tree_step, rng, tree_step * 0.5):
                px = x + ty * offset * side
                py = y - tx * offset * side
                if not _clear_of_others(px, py, others, threshold):
                    continue
                if any(
                    (px - lx) ** 2 + (py - ly) ** 2 < 9.0
                    for lx, ly, _ in light_spots
                ):
                    continue
                tree_spots.append((px, py, 0.85 + float(rng.random()) * 0.4))
                if len(tree_spots) >= MAX_FURNITURE:
                    break
    collection = _owned_collection(scene)
    if light_spots:
        ground = (
            sampler(np.asarray([(x, y) for x, y, _ in light_spots]))
            if sampler is not None
            else np.zeros(len(light_spots))
        )
        verts = []
        faces = []
        mats = []
        proto = _proto_light()
        for (x, y, yaw), z in zip(light_spots, ground):
            _emit(verts, faces, mats, proto, x, y, float(z) + CURB_HEIGHT, yaw)
        pole_material = _ensure_material('CF_Street_Lamp', (0.15, 0.16, 0.18), 0.5)
        head_material = _emissive_material('CF_Lamp_Head', (1.0, 0.85, 0.5, 1.0))
        obj = _build_mesh_object(
            PLAN_LIGHTS, verts, faces, mats,
            [pole_material, head_material], collection,
        )
        obj['cf_plan_kind'] = 'furniture'
        mark_object(obj, ROLE_PROP, source_module='city_forge.plan_layout', stage='layout')
    if tree_spots:
        ground = (
            sampler(np.asarray([(x, y) for x, y, _ in tree_spots]))
            if sampler is not None
            else np.zeros(len(tree_spots))
        )
        verts = []
        faces = []
        mats = []
        proto = _proto_tree()
        for (x, y, scale), z in zip(tree_spots, ground):
            _emit(verts, faces, mats, proto, x, y, float(z) + CURB_HEIGHT,
                  float(rng.random()) * 6.28318, scale)
        trunk_material = _ensure_material('CF_Tree_Trunk', (0.24, 0.16, 0.10), 0.9)
        leaf_material = _ensure_material('CF_Tree_Leaves', (0.16, 0.34, 0.14), 0.9)
        obj = _build_mesh_object(
            PLAN_TREES, verts, faces, mats,
            [trunk_material, leaf_material], collection,
        )
        obj['cf_plan_kind'] = 'furniture'
        mark_object(obj, ROLE_PROP, source_module='city_forge.plan_layout', stage='layout')
        obj['cf_plan_kind'] = 'furniture'
        mark_object(obj, ROLE_PROP, source_module='city_forge.plan_layout', stage='layout')
    return len(light_spots), len(tree_spots)


def build_plan_objects(scene, settings, buildings, routes, sampler):
    """清空旧足迹对象并写入建筑、路线、路面与沿街设施。"""
    clear_plan_layout(scene)
    _building_obj, placed = build_buildings(scene, settings, buildings)
    lights = trees = 0
    road_obj = None
    graph_result = None
    routes = list(routes or [])
    if routes:
        create_route_curves(scene, routes, sampler)
        if getattr(settings, 'road_graph_enabled', True):
            from . import road_graph
            graph_result = road_graph.record_road_graph(scene, settings, routes, sampler)
        if settings.plan_build_roads:
            road_obj = build_road_surfaces(scene, routes, sampler, settings)
            if settings.plan_street_furniture:
                lights, trees = build_street_furniture(
                    scene, routes, sampler, settings
                )
    return {
        'buildings': placed,
        'routes': len(routes),
        'lights': lights,
        'trees': trees,
        'roads': road_obj is not None,
        'road_graph': graph_result['stats'] if graph_result else None,
    }


# ---------------------------------------------------------------- 参考图主流程

def _mask_percent(mask):
    return float(mask.mean()) * 100.0 if mask.size else 0.0


def build_plan_steps(context, settings):
    path = bpy.path.abspath(settings.layout_image_path) if settings.layout_image_path else ''
    if not path:
        raise ValueError("请先在“参考图布局”选择参考图")
    if not os.path.isfile(path):
        raise ValueError(f"参考图不存在：{path}")
    yield (0.02, "读取参考图…")
    rgb = _read_rgb(path)
    height_px, width_px = rgb.shape[:2]
    if width_px <= 0 or height_px <= 0:
        raise ValueError("参考图尺寸无效")
    if width_px * height_px > MAX_IMAGE_PIXELS:
        raise ValueError("参考图分辨率过大（超过 4096×4096）")
    if settings.plan_height_max < settings.plan_height_min:
        raise ValueError("最高楼高不能小于最低楼高")
    yield (0.06, "分类参考图（建筑 / 道路 / 公园 / 水体）…")
    data = _classify_plan_arrays(rgb, width_px, height_px, settings)
    height, width = data['building'].shape
    if data['building'].sum() > width * height * 0.85:
        raise ValueError(
            "图纸分类后几乎全部像素都被当作建筑。请调整“图纸类型”或阈值参数"
            "（可先点“自适应阈值”）"
        )
    sampler, terrain_data = _terrain_sampler(settings)
    terrain_obj = _terrain_object(settings) if terrain_data is not None else None
    bounds, clip_bounds = plan_bounds(context, settings, terrain_obj, terrain_data)
    xmin, xmax, ymin, ymax = bounds
    world_w = xmax - xmin
    world_h = ymax - ymin
    if world_w <= 0 or world_h <= 0:
        raise ValueError("参考图映射范围无效")
    pixel_w = world_w / width
    pixel_h = world_h / height

    yield (0.12, "分析建筑掩膜…")
    components = label_components(data['building'])
    terrain = data['brightness']
    buildings = []
    skipped_outside = 0
    minimum_area = float(settings.plan_min_area) / max(pixel_w * pixel_h, 1e-9)
    simplify_pixels = float(settings.plan_simplify) / max(pixel_w, pixel_h)
    low = float(settings.plan_height_min)
    high = float(settings.plan_height_max)
    midpoint = (low + high) * 0.5
    brightness_higher = bool(settings.layout_invert_height)
    total_components = max(1, len(components))
    for index, component in enumerate(components):
        if index % 16 == 0:
            yield (
                0.12 + 0.44 * index / total_components,
                f"提取建筑足迹 {len(buildings)} 栋…",
            )
        if len(component['ys']) < minimum_area:
            continue
        polygon = _component_polygon(
            data['building'], component, bounds, (width, height), simplify_pixels
        )
        if polygon is None:
            continue
        if clip_bounds is not None:
            center = (float(polygon[:, 0].mean()), float(polygon[:, 1].mean()))
            if not _inside_bounds(center, clip_bounds, 0.5):
                skipped_outside += 1
                continue
        brightness = float(terrain[component['ys'], component['xs']].mean())
        delta = brightness - 0.5
        if not brightness_higher:
            delta = -delta
        mapped = midpoint + delta * (high - low) * float(settings.plan_height_mapping)
        building_height = min(max(mapped, low), high)
        ground = float(sampler(polygon).min()) if sampler is not None else 0.0
        buildings.append({
            'poly': polygon,
            'height': building_height,
            'ground_z': ground,
        })

    routes = []
    if settings.plan_style == 'COLOR' and data['road'].any():
        yield (0.58, "提取道路骨架…")
        skeleton = _thin(data['road'])
        lines = _trace_skeleton(skeleton)
        world_lines = []
        for line in lines:
            pixel_points = np.asarray(line, dtype=np.float64)
            if len(pixel_points) < 3:
                continue
            pixel_points = _rdp(pixel_points, max(simplify_pixels * 0.9, 0.8))
            if len(pixel_points) < 2:
                continue
            world_line = _world_points(pixel_points, bounds, width, height)
            if clip_bounds is not None:
                world_lines.extend(_clip_polyline(world_line, clip_bounds, 0.5))
            else:
                world_lines.append(world_line)
        join_tol = max(world_w, world_h) * 0.012
        chained = chain_routes(world_lines, join_tol)
        chained = [route for route in chained if _route_length(route) > 6.0]
        chained.sort(key=_route_length, reverse=True)
        routes = chained[:60]

    yield (0.70, f"生成体量与道路：建筑 {len(buildings)} 栋，路线 {len(routes)} 条…")
    scene = context.scene
    result = build_plan_objects(scene, settings, buildings, routes, sampler)
    result['skipped_outside'] = skipped_outside
    info = (
        f"足迹规划：建筑 {result['buildings']} 栋，路线 {result['routes']} 条"
        + (f"，路灯 {result['lights']} 盏" if result['lights'] else '')
        + (f"，行道树 {result['trees']} 棵" if result['trees'] else '')
        + (f"，交叉口 {result['road_graph']['intersections']} 个"
           if result.get('road_graph') else '')
        + f"；识别占比 建筑 {_mask_percent(data['building']):.1f}% /"
        f" 公园 {_mask_percent(data['park']):.1f}% /"
        f" 水体 {_mask_percent(data['water']):.1f}% /"
        f" 道路 {_mask_percent(data['road']):.1f}%"
        + (f"；超出地形跳过 {skipped_outside} 栋" if skipped_outside else '')
    )
    settings.plan_info = info
    settings.status = f"参考图足迹规划完成：{info}；可继续“③ 烘焙跟随”"
    update_stage(
        scene,
        'layout',
        source='reference_image',
        buildings=int(result['buildings']),
        routes=int(result['routes']),
        lights=int(result['lights']),
        trees=int(result['trees']),
        intersections=int(result['road_graph']['intersections'])
        if result.get('road_graph') else 0,
    )
    print(f"[CityForge] {settings.status}")
    yield (0.98, "写入场景对象完成")
    return result


def build_plan_layout(context, settings):
    """同步执行入口（脚本 / 测试）；界面通过 tasks.start 调用 steps。"""
    steps = build_plan_steps(context, settings)
    try:
        while True:
            next(steps)
    except StopIteration as stop:
        return stop.value


# ---------------------------------------------------------------- 自适应阈值（Otsu）

def _otsu(values):
    values = values[(values >= 0.0) & (values <= 1.0)]
    if values.size == 0:
        return 0.5
    hist, edges = np.histogram(values, bins=128, range=(0.0, 1.0))
    total = float(hist.sum())
    if total <= 0:
        return 0.5
    prob = hist / total
    omega = np.cumsum(prob)
    centers = (edges[:-1] + edges[1:]) * 0.5
    mu = np.cumsum(prob * centers)
    mu_total = float(mu[-1])
    denom = np.clip(omega * (1.0 - omega), 1e-12, None)
    sigma = (mu_total * omega - mu) ** 2 / denom
    return float(centers[int(np.argmax(sigma))])


def auto_threshold(settings):
    path = bpy.path.abspath(settings.layout_image_path) if settings.layout_image_path else ''
    if not path or not os.path.isfile(path):
        raise ValueError("请先在“参考图布局”选择参考图")
    rgb = _read_rgb(path)
    height_px, width_px = rgb.shape[:2]
    rows = _decimate(height_px, MAX_PROCESS_DIM)
    cols = _decimate(width_px, MAX_PROCESS_DIM)
    rgb = rgb[np.ix_(rows, cols)]
    brightness = (
        0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    )
    value = _otsu(brightness.reshape(-1))
    if settings.plan_style == 'COLOR':
        settings.plan_bg_threshold = float(min(max(value, 0.5), 0.98))
        return 'plan_bg_threshold', settings.plan_bg_threshold
    settings.plan_fg_dark_threshold = float(min(max(value, 0.1), 0.9))
    return 'plan_fg_dark_threshold', settings.plan_fg_dark_threshold


# ---------------------------------------------------------------- Concept Studio OSM 桥接

def ensure_concept_studio_osm():
    if not hasattr(bpy.context.scene, 'concept_studio_osm'):
        try:
            import addon_utils
            addon_utils.enable('concept_studio_osm', default_set=False, persistent=True)
        except Exception as exc:
            raise RuntimeError(f"未找到 Concept Studio OSM 插件：{exc}") from exc
    if not hasattr(bpy.context.scene, 'concept_studio_osm'):
        raise RuntimeError("请先在 Blender 插件设置中启用 Concept Studio OSM")
    return bpy.context.scene.concept_studio_osm


def sync_osm_selection(settings, osm):
    """把 CityForge 当前地图选区（轮廓或矩形）写入 Concept Studio OSM。"""
    points = []
    if settings.selection_polygon:
        try:
            raw = json.loads(settings.selection_polygon)
            points = [
                (float(item[0]), float(item[1]))
                for item in raw
                if isinstance(item, (list, tuple)) and len(item) >= 2
            ]
        except (ValueError, TypeError):
            points = []
    if len(points) < 3:
        lat = float(settings.lat)
        lon = float(settings.lon)
        half_lat = max(float(settings.span_y), 50.0) * 0.5 / 110540.0
        half_lon = (
            max(float(settings.span_x), 50.0) * 0.5
            / (111320.0 * max(0.05, math.cos(math.radians(lat))))
        )
        points = [
            (lat - half_lat, lon - half_lon),
            (lat - half_lat, lon + half_lon),
            (lat + half_lat, lon + half_lon),
            (lat + half_lat, lon - half_lon),
        ]
    try:
        osm.area_mode = 'PATH'
    except Exception:
        pass
    try:
        osm.paths.clear()
    except Exception:
        while len(osm.paths):
            osm.paths.remove(0)
    path = osm.paths.add()
    for lat, lon in points:
        point = path.points.add()
        point.lat = float(lat)
        point.lon = float(lon)
    try:
        osm.active_path_index = 0
    except Exception:
        pass
    if not any((
        osm.osm_buildings, osm.osm_water, osm.osm_green,
        osm.osm_roads, osm.osm_rail, osm.osm_trees,
    )):
        osm.osm_buildings = True
        osm.osm_roads = True
    return len(points)
