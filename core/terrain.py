import json

import bpy
import numpy as np

from .sampler import TerrainData
from .project import ROLE_TERRAIN, mark_object, update_stage

TERRAIN_COLLECTION = 'CSS_Terrain'
TERRAIN_OBJECT = 'CSS_Terrain'
TERRAIN_MATERIAL = 'CF_Terrain_Mat'


def _ensure_collection(name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    scene = bpy.context.scene
    if collection.name not in scene.collection.children:
        scene.collection.children.link(collection)
    return collection


def _remove_existing(name):
    obj = bpy.data.objects.get(name)
    if obj is not None and obj.get('cf_terrain'):
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def create_material():
    mat = bpy.data.materials.get(TERRAIN_MATERIAL)
    if mat is None:
        mat = bpy.data.materials.new(TERRAIN_MATERIAL)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    output.location = (620, 0)
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (320, 0)
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.location = (40, 40)
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.045, 0.105, 0.028, 1.0)
    ramp.color_ramp.elements[1].position = 0.42
    ramp.color_ramp.elements[1].color = (0.165, 0.285, 0.075, 1.0)
    element = ramp.color_ramp.elements.new(0.7)
    element.color = (0.30, 0.275, 0.205, 1.0)
    element = ramp.color_ramp.elements.new(1.0)
    element.color = (0.48, 0.47, 0.44, 1.0)
    try:
        vertex_color = nodes.new('ShaderNodeVertexColor')
        vertex_color.layer_name = 'CF_Slope'
    except Exception:
        vertex_color = nodes.new('ShaderNodeAttribute')
        vertex_color.attribute_name = 'CF_Slope'
    vertex_color.location = (-180, 40)
    links.new(vertex_color.outputs['Color'], ramp.inputs['Fac'])
    links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
    links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
    for name, value in (("Roughness", 0.92), ("Specular IOR Level", 0.2)):
        if name in bsdf.inputs:
            bsdf.inputs[name].default_value = value
    mat.diffuse_color = (0.16, 0.26, 0.09, 1.0)
    return mat


def _slope_colors(heights, dx, dy):
    dz_dy, dz_dx = np.gradient(heights, dy, dx)
    slope = np.sqrt(dz_dx * dz_dx + dz_dy * dz_dy)
    normalized = np.clip(slope / 1.2, 0.0, 1.0)
    colors = np.zeros(normalized.shape + (4,), dtype=np.float32)
    colors[:, :, 3] = 1.0
    low = np.array([0.10, 0.22, 0.055], dtype=np.float32)
    mid = np.array([0.42, 0.46, 0.20], dtype=np.float32)
    high = np.array([0.62, 0.60, 0.53], dtype=np.float32)
    t = normalized
    first = t < 0.5
    second = ~first
    colors[first, :3] = (low + (mid - low) * (t[first] * 2.0)[:, None]).astype(np.float32)
    colors[second, :3] = (mid + (high - mid) * ((t[second] - 0.5) * 2.0)[:, None]).astype(np.float32)
    return colors


def build_terrain_object(settings, data=None):
    if data is None:
        from .terrain_sources import build_terrain_data
        data = build_terrain_data(settings)
    from . import georef
    geo = georef.prepare_terrain_geo(data, settings)
    data.geo = geo
    resolution = int(min(max(settings.resolution, 8), 1024))
    xs, ys, heights = data.grid(resolution + 1, resolution + 1)
    nx, ny = heights.shape[1], heights.shape[0]
    grid_x, grid_y = np.meshgrid(xs, ys)
    vertices = np.column_stack((grid_x.ravel(), grid_y.ravel(), heights.ravel()))

    count_x, count_y = nx, ny
    indices = np.arange(count_x * count_y, dtype=np.int64).reshape(count_y, count_x)
    faces = np.stack(
        (
            indices[:-1, :-1].ravel(),
            indices[:-1, 1:].ravel(),
            indices[1:, 1:].ravel(),
            indices[1:, :-1].ravel(),
        ),
        axis=1,
    )

    _remove_existing(TERRAIN_OBJECT)
    mesh = bpy.data.meshes.new(TERRAIN_OBJECT)
    # 用 foreach_set 直接写入 numpy 缓冲，避免百万级顶点/面先转 Python list
    # （from_pydata(vertices.tolist(), faces.tolist()) 在大分辨率下会明显卡顿）
    mesh.vertices.add(vertices.shape[0])
    mesh.vertices.foreach_set('co', vertices.ravel())
    mesh.loops.add(faces.size)
    mesh.polygons.add(faces.shape[0])
    mesh.loops.foreach_set('vertex_index', faces.ravel())
    mesh.polygons.foreach_set('loop_start', np.arange(0, faces.size, faces.shape[1], dtype=np.int32))
    mesh.polygons.foreach_set('loop_total', np.full(faces.shape[0], faces.shape[1], dtype=np.int32))
    mesh.validate()
    mesh.update()

    colors = _slope_colors(heights, data.dx, data.dy).reshape(-1, 4)
    try:
        color_attr = mesh.color_attributes.new(name='CF_Slope', type='FLOAT_COLOR', domain='POINT')
        color_attr.data.foreach_set('color', colors.ravel())
        mesh.color_attributes.active_color = color_attr
        mesh.color_attributes.render_color_index = 0
    except Exception as exc:
        print("[CityForge] 地形坡度色写入失败:", exc)
    try:
        mesh.polygons.foreach_set('use_smooth', np.ones(len(mesh.polygons), dtype=bool))
    except Exception:
        pass
    mesh.materials.append(create_material())

    collection = _ensure_collection(TERRAIN_COLLECTION)
    obj = bpy.data.objects.new(TERRAIN_OBJECT, mesh)
    collection.objects.link(obj)
    obj['cf_terrain'] = True
    mark_object(obj, ROLE_TERRAIN, source_module='city_forge.terrain', stage='terrain')
    obj['cf_source'] = data.source
    obj['cf_info'] = data.info
    obj['cf_stats'] = json.dumps(data.stats(), ensure_ascii=False)
    geo = getattr(data, 'geo', None)
    if geo:
        obj['cf_geo'] = json.dumps(geo, ensure_ascii=False)
        obj['cf_crs'] = str(geo.get('crs', ''))
        settings.geo_info = (
            f"{geo.get('crs_name') or geo.get('crs', 'CRS')}，"
            f"中心 {float(geo.get('lat', 0.0)):.6f}, {float(geo.get('lon', 0.0)):.6f}"
        )
    else:
        settings.geo_info = "未配置地理配准"
    obj.hide_render = False
    obj.location = (0.0, 0.0, 0.0)

    settings.terrain_object = obj
    bounds = data.bounds()
    settings.last_source_info = data.info
    settings.status = f"已生成 {TERRAIN_OBJECT}：{data.info}"
    update_stage(
        settings,
        'terrain',
        source=data.source,
        info=data.info,
        width=float(bounds[1] - bounds[0]),
        depth=float(bounds[3] - bounds[2]),
    )
    if geo:
        update_stage(settings, 'georef', crs=str(geo.get('crs', '')), source=str(geo.get('source', '')))
    print(f"[CityForge] {settings.status}")
    return obj, data, bounds


def build_srtm_terrain_steps(settings):
    """Download missing SRTM tiles in a worker thread, then build the mesh."""
    import queue
    import threading

    from . import terrain_sources

    plan = terrain_sources.srtm_plan(settings)
    missing = list(plan.get('missing') or [])
    total = len(missing)
    cancel_event = threading.Event()
    if total:
        updates = queue.Queue()
        worker = threading.Thread(
            target=terrain_sources.download_srtm_missing,
            args=(plan, cancel_event, updates),
            daemon=True,
        )
        worker.start()
        done = 0
        fallback_started = False
        fallback_total = max(1, min(int(plan['res']), 16) ** 2)
        try:
            while worker.is_alive() or not updates.empty():
                while True:
                    try:
                        kind, count, _count_total, payload = updates.get_nowait()
                    except queue.Empty:
                        break
                    if kind == 'error':
                        raise RuntimeError(f"下载 SRTM 瓦片失败：{payload}")
                    if kind == 'api_start':
                        fallback_started = True
                        done = 0
                    if kind == 'api_progress':
                        done = count
                    if kind == 'progress':
                        done = count
                progress_total = fallback_total if fallback_started else max(1, total)
                label = (
                    f"在线高程备用源 {done}/{progress_total}…"
                    if fallback_started else f"下载 SRTM 瓦片 {done}/{progress_total}…"
                )
                yield (
                    0.05 + 0.85 * done / progress_total,
                    label,
                )
        except GeneratorExit:
            cancel_event.set()
            settings.status = "SRTM 地形生成已取消"
            print(f"[CityForge] {settings.status}")
            raise
    else:
        yield (0.05, f"SRTM 瓦片全部已缓存（{len(plan['tile_keys'])} 张），加载中…")
    yield (0.92, "加载 SRTM 数据并生成地形网格…")
    if plan.get('fallback_heights') is not None:
        data = terrain_sources._open_elevation_terrain(
            settings, plan, plan['fallback_heights'],
        )
    else:
        data = terrain_sources.load_srtm(settings)
    yield (0.97, "创建地形对象…")
    obj, data, bounds = build_terrain_object(settings, data=data)
    return obj


def remove_terrain(settings):
    obj = bpy.data.objects.get(TERRAIN_OBJECT)
    if obj is not None and obj.get('cf_terrain'):
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    settings.terrain_object = None
    settings.geo_info = "未配置地理配准"
    settings.status = "地形已移除"
