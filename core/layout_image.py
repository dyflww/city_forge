import bpy
import bmesh
import json
import os
import numpy as np

MAX_SUBDIV_FACES = 2_000_000


def _read_image_rgb(path):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        try:
            img.colorspace_settings.name = 'sRGB'
        except Exception:
            pass
        width, height = img.size
        if width <= 0 or height <= 0:
            raise ValueError("参考图尺寸无效")
        buf = np.empty(width * height * 4, dtype=np.float32)
        try:
            img.pixels.foreach_get(buf)
        except Exception:
            buf[:] = np.asarray(img.pixels[:], dtype=np.float32)
        rgba = buf.reshape(height, width, 4)
        return rgba[:, :, :3].astype(np.float64)
    finally:
        bpy.data.images.remove(img)


def _sample_image(rgb, u, v):
    height, width = rgb.shape[:2]
    x = np.clip(u * (width - 1), 0, width - 1)
    # Image.pixels 第 0 行是图片底行；v=0 对应南（世界 -Y），所以行号随 v 递增。
    y = np.clip(v * (height - 1), 0, height - 1)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    x1 = np.minimum(x0 + 1, width - 1)
    y1 = np.minimum(y0 + 1, height - 1)
    fx = x - x0
    fy = y - y0
    top = rgb[y0, x0] * (1 - fx)[:, None] + rgb[y0, x1] * fx[:, None]
    bottom = rgb[y1, x0] * (1 - fx)[:, None] + rgb[y1, x1] * fx[:, None]
    return top * (1 - fy)[:, None] + bottom * fy[:, None]


def _terrain_for_layout(settings):
    from .conform import get_terrain_data
    try:
        data = get_terrain_data(settings)
    except Exception:
        return None, None
    terrain_obj = settings.terrain_object
    if terrain_obj is None or terrain_obj.name not in bpy.data.objects:
        terrain_obj = bpy.data.objects.get('CSS_Terrain')
    return data, terrain_obj


def _load_geo_meta(settings):
    """Return lat/lon anchor for the selected layout image, if any.

    Prefer the scene-stored meta (must match the current image path), then the
    `cf_meta` iTXt chunk embedded in the PNG so moving/relinking the file keeps
    geo alignment working.
    """
    if not settings.layout_image_path:
        return None
    current_path = os.path.normcase(os.path.abspath(bpy.path.abspath(settings.layout_image_path)))
    if settings.region_image_meta:
        try:
            candidate = json.loads(settings.region_image_meta)
            meta_path = os.path.normcase(os.path.abspath(
                bpy.path.abspath(str(candidate.get('path', '')))
            ))
            if meta_path == current_path and candidate.get('min_lon') is not None:
                return candidate
        except (ValueError, TypeError):
            pass
    from . import png_meta
    embedded = png_meta.read_png_json(bpy.path.abspath(settings.layout_image_path), 'cf_meta')
    if embedded is not None and embedded.get('min_lon') is not None:
        return embedded
    return None


def _world_xy_bounds(obj):
    from mathutils import Vector
    matrix = obj.matrix_world
    xs, ys = [], []
    for corner in obj.bound_box:
        point = matrix @ Vector(corner)
        xs.append(point.x)
        ys.append(point.y)
    if not xs:
        raise ValueError("对象没有可用边界")
    return min(xs), max(xs), min(ys), max(ys)


def layout_extent_warning(context, settings):
    """Return a warning when the layout mesh extends outside the terrain."""
    from .conform import find_layout_object
    target = find_layout_object(context, settings)
    if target is None or target.type != 'MESH':
        return ''
    terrain_obj = settings.terrain_object
    if terrain_obj is None or terrain_obj.name not in bpy.data.objects:
        terrain_obj = bpy.data.objects.get('CSS_Terrain')
    if terrain_obj is None:
        return ''
    try:
        lx0, lx1, ly0, ly1 = _world_xy_bounds(target)
        tx0, tx1, ty0, ty1 = _world_xy_bounds(terrain_obj)
    except Exception:
        return ''
    overflow = max(tx0 - lx0, lx1 - tx1, ty0 - ly0, ly1 - ty1, 0.0)
    tolerance = max(0.01, 0.001 * max(tx1 - tx0, ty1 - ty0))
    if overflow <= tolerance:
        return ''
    return f"布局超出地形范围约 {overflow:.1f} m，超出部分不会参与地形高度采样"


def _read_face_int_attribute(mesh, name):
    values = np.zeros(len(mesh.polygons), dtype=np.int32)
    attribute = mesh.attributes.get(name)
    if attribute is None or attribute.domain != 'FACE' or attribute.data_type != 'INT':
        return values
    try:
        attribute.data.foreach_get('value', values)
    except Exception:
        for index, item in enumerate(attribute.data):
            if index >= len(values):
                break
            values[index] = int(item.value)
    return values


def estimate_subdivide_faces(target, cuts):
    """Approximate the face count after subdividing every edge."""
    if target is None or target.type != 'MESH':
        return 0
    k = max(0, int(cuts)) + 1
    if k <= 1:
        return len(target.data.polygons)
    total = 0
    for polygon in target.data.polygons:
        corners = len(polygon.vertices)
        if corners in (3, 4):
            total += k * k
        else:
            total += 1
    return total


def subdivide_backup_info(target):
    """Return (backup_mesh, original_face_count) for the target, if any."""
    if target is None:
        return None, 0
    name = target.get('cf_subdiv_backup')
    mesh = bpy.data.meshes.get(name) if name else None
    if mesh is None:
        return None, 0
    return mesh, int(target.get('cf_subdiv_backup_faces', len(mesh.polygons)))


def subdivide_layout(context, settings):
    steps = subdivide_layout_steps(context, settings)
    try:
        while True:
            next(steps)
    except StopIteration as stop:
        return stop.value


def subdivide_layout_steps(context, settings):
    from .conform import find_layout_object
    target = find_layout_object(context, settings)
    if target is None or target.type != 'MESH':
        raise ValueError("请先在“布局对象”中选择要细分的网格")
    cuts = int(settings.layout_subdiv_cuts)
    if cuts <= 0:
        return 0
    estimated = estimate_subdivide_faces(target, cuts)
    if estimated > MAX_SUBDIV_FACES:
        raise ValueError(
            f"预计细分后约 {estimated:,} 个面，超过安全上限 {MAX_SUBDIV_FACES:,}。"
            "请降低细分次数或先减少布局面数。"
        )
    if target.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    yield (0.05, f"细分准备：备份 {target.name} 当前网格…")
    backup, _backup_faces = subdivide_backup_info(target)
    if backup is None:
        backup = target.data.copy()
        backup.name = f"CF_SubdivBackup_{target.name}"
        backup.use_fake_user = True
        target['cf_subdiv_backup'] = backup.name
        target['cf_subdiv_backup_faces'] = len(backup.polygons)
    old_mesh = target.data
    working = old_mesh.copy()
    working.name = old_mesh.name + "_Subdiv"
    target.data = working
    if old_mesh.users == 0:
        bpy.data.meshes.remove(old_mesh)
    bm = bmesh.new()
    bm.from_mesh(working)
    initial_faces = len(bm.faces)
    yield (0.15, f"细分网格：{initial_faces:,} 面（{cuts} 次）→ 约 {estimated:,} 面…")
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=cuts, use_grid_fill=True)
    yield (0.9, "写入细分网格…")
    bm.to_mesh(working)
    bm.free()
    working.update()
    settings.status = (
        f"细分完成：{initial_faces} → {len(working.polygons)} 个面；"
        "细分前的网格已自动备份，可在“参考图布局”面板还原。"
    )
    print(f"[CityForge] {settings.status}")
    return len(working.polygons) - initial_faces


def restore_layout_subdivision(context, settings):
    from .conform import find_layout_object
    target = find_layout_object(context, settings)
    if target is None or target.type != 'MESH':
        raise ValueError("未找到可还原的布局对象")
    backup, _faces = subdivide_backup_info(target)
    if backup is None:
        raise ValueError("没有可还原的细分备份")
    if target.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    current = target.data
    target.data = backup
    backup.use_fake_user = False
    if current != backup and current.users == 0:
        bpy.data.meshes.remove(current)
    for key in ('cf_subdiv_backup', 'cf_subdiv_backup_faces'):
        try:
            del target[key]
        except KeyError:
            pass
    settings.status = f"已还原细分前的布局网格：{target.name}（{len(backup.polygons)} 个面）"
    print(f"[CityForge] {settings.status}")
    return len(backup.polygons)


def _write_face_attribute(mesh, name, values):
    if name in mesh.attributes:
        attr = mesh.attributes[name]
        if attr.domain != 'FACE':
            mesh.attributes.remove(attr)
            attr = mesh.attributes.new(name=name, type='INT', domain='FACE')
    else:
        attr = mesh.attributes.new(name=name, type='INT', domain='FACE')
    values = np.asarray(values, dtype=np.int32)
    try:
        attr.data.foreach_set('value', values)
    except Exception:
        for index, value in enumerate(values):
            attr.data[index].value = int(value)


def apply_layout_image(context, settings):
    from .conform import find_layout_object
    from .plan_layout import apply_plan_scale_uv
    from .sampler import meters_per_degree_lat, meters_per_degree_lon
    target = find_layout_object(context, settings)
    if target is None or target.type != 'MESH':
        raise ValueError("请先选择布局网格对象")
    if not settings.layout_image_path:
        raise ValueError("请选择参考图")
    mesh = target.data
    if len(mesh.polygons) < 4:
        raise ValueError("布局网格面数过少，请先执行“细分布局网格”")
    rgb = _read_image_rgb(bpy.path.abspath(settings.layout_image_path))
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', coords)
    coords = coords.reshape(-1, 3)
    layout_matrix = np.array(target.matrix_world, dtype=np.float64)
    world_vertices = coords @ layout_matrix[:3, :3].T + layout_matrix[:3, 3]
    min_x, max_x = float(world_vertices[:, 0].min()), float(world_vertices[:, 0].max())
    min_y, max_y = float(world_vertices[:, 1].min()), float(world_vertices[:, 1].max())
    if max_x - min_x <= 0 or max_y - min_y <= 0:
        raise ValueError("布局网格在 XY 平面的尺寸为 0")

    centers = np.empty(len(mesh.polygons) * 3, dtype=np.float64)
    mesh.polygons.foreach_get('center', centers)
    centers = centers.reshape(-1, 3)
    world_centers = centers @ layout_matrix[:3, :3].T + layout_matrix[:3, 3]

    terrain_data, terrain_obj = _terrain_for_layout(settings)
    mapping = 'layout'
    valid = np.ones(len(mesh.polygons), dtype=bool)
    meta = None
    if terrain_obj is not None:
        mapping = 'terrain'
        meta = _load_geo_meta(settings)
        geo = getattr(terrain_data, 'geo', None) if terrain_data is not None else None
        if meta is not None and geo and terrain_obj is not None:
            terrain_matrix = np.array(terrain_obj.matrix_world, dtype=np.float64)
            inv_matrix = np.linalg.inv(terrain_matrix)
            local = world_centers @ inv_matrix[:3, :3].T + inv_matrix[:3, 3]
            geo_min_lon = geo.get('lon_min')
            geo_max_lon = geo.get('lon_max')
            geo_min_lat = geo.get('lat_min')
            geo_max_lat = geo.get('lat_max')
            width = float(getattr(terrain_data, 'width', 0.0) or 0.0)
            depth = float(getattr(terrain_data, 'depth', 0.0) or 0.0)
            if (None not in (geo_min_lon, geo_max_lon, geo_min_lat, geo_max_lat)
                    and width > 0 and depth > 0):
                fx = (local[:, 0] + width / 2.0) / width
                fy = (local[:, 1] + depth / 2.0) / depth
                lon = float(geo_min_lon) + fx * (float(geo_max_lon) - float(geo_min_lon))
                lat = float(geo_min_lat) + fy * (float(geo_max_lat) - float(geo_min_lat))
            else:
                base_lat = float(geo.get('lat', 0.0))
                base_lon = float(geo.get('lon', 0.0))
                lon = base_lon + local[:, 0] / meters_per_degree_lon(base_lat)
                lat = base_lat + local[:, 1] / meters_per_degree_lat()
            min_lon = float(meta['min_lon'])
            max_lon = float(meta['max_lon'])
            min_lat = float(meta['min_lat'])
            max_lat = float(meta['max_lat'])
            if max_lon > min_lon and max_lat > min_lat:
                u = (lon - min_lon) / (max_lon - min_lon)
                v = (lat - min_lat) / (max_lat - min_lat)
                valid = (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0)
                mapping = 'geo'
            else:
                meta = None
        if mapping != 'geo':
            # Non-georeferenced image: stretch it across the terrain extent.
            tx0, tx1, ty0, ty1 = _world_xy_bounds(terrain_obj)
            if tx1 - tx0 <= 0 or ty1 - ty0 <= 0:
                raise ValueError("地形对象在 XY 平面的尺寸为 0")
            u = (world_centers[:, 0] - tx0) / (tx1 - tx0)
            v = (world_centers[:, 1] - ty0) / (ty1 - ty0)
            valid = (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0)
    else:
        # No terrain yet: keep the historical layout-bbox mapping.
        u = (world_centers[:, 0] - min_x) / (max_x - min_x)
        v = (world_centers[:, 1] - min_y) / (max_y - min_y)
        valid = np.ones(len(mesh.polygons), dtype=bool)

    u, v = apply_plan_scale_uv(settings, u, v)
    valid &= (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0)
    colors = _sample_image(rgb, np.clip(u, 0.0, 1.0), np.clip(v, 0.0, 1.0))
    red, green, blue = colors[:, 0], colors[:, 1], colors[:, 2]
    luminance = np.clip(red * 0.2126 + green * 0.7152 + blue * 0.0722, 0.0, 1.0)
    green_mask = (
        settings.layout_park
        & (green > red * 1.08)
        & (green > blue * 1.02)
        & (green > 0.12)
    ) & valid
    # “亮处更高”（默认）直接用亮度；只有关闭该选项时才按“暗处更高”取反。
    if not settings.layout_invert_height:
        luminance = 1.0 - luminance
    floors = np.rint(
        settings.layout_height_min
        + (settings.layout_height_max - settings.layout_height_min) * luminance
    ).astype(np.int32)
    floors[green_mask] = 0
    modern = (~green_mask) & (luminance >= settings.layout_modern_threshold)

    skipped = int((~valid).sum())
    if skipped:
        floors = np.where(valid, floors, _read_face_int_attribute(mesh, 'Floor count'))
        custom_height = np.where(valid, floors, _read_face_int_attribute(mesh, 'Custom_Height'))
        park_values = np.where(valid, green_mask.astype(np.int32),
                              _read_face_int_attribute(mesh, 'assign Park'))
        modern_values = np.where(valid, modern.astype(np.int32),
                                 _read_face_int_attribute(mesh, 'modern building'))
    else:
        custom_height = floors
        park_values = green_mask.astype(np.int32)
        modern_values = modern.astype(np.int32)

    _write_face_attribute(mesh, 'Floor count', floors)
    _write_face_attribute(mesh, 'Custom_Height', custom_height)
    _write_face_attribute(mesh, 'assign Park', park_values)
    _write_face_attribute(mesh, 'Park', park_values)
    _write_face_attribute(mesh, 'modern building', modern_values)
    mesh.update()
    target['cf_layout_image'] = settings.layout_image_path
    mapping_label = {'geo': "按经纬度", 'terrain': "按地形范围", 'layout': "按布局范围"}[mapping]
    settings.status = (
        f"参考图布局已应用：{len(mesh.polygons)} 个面，"
        f"公园 {int(park_values.sum())}，现代楼 {int(modern_values.sum())}，"
        f"映射方式：{mapping_label}"
        + (f"，超出地形 {skipped} 面未修改" if skipped else "")
    )
    print(f"[CityForge] {settings.status}")
    return int(park_values.sum()), int(modern_values.sum())
