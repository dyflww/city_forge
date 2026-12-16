import json
import math
import os
import re
import traceback

import bmesh
import bpy
import numpy as np

from .sampler import TerrainData
from .terrain import TERRAIN_OBJECT
from .project import ROLE_BAKED, ROLE_FOUNDATION, mark_object, update_stage

BAKE_COLLECTION = 'CSS_City_Baked'
BAKE_OBJECT = 'CSS_City_Baked'
FOUNDATION_OBJECT = 'CSS_Foundations'
FOUNDATION_MATERIAL = 'CF_Foundation_Mat'
REALIZE_GROUP = 'CF_Bake_Realize'
BAKE_SPLIT_NAMES = {
    'building': 'CSS_City_Buildings_Baked',
    'road': 'CSS_City_Roads_Baked',
    'prop': 'CSS_City_Props_Baked',
    'other': 'CSS_City_Other_Baked',
}

_CATEGORY_PATTERNS = (
    ('veg', re.compile(
        r'(bark|branch|leaf|leaves|\btrees?\b|tree_|\bplants?\b|foliage|bush|hedge|shrub|flower|palm|conifer|pine|am113_'
        r'|树|植被|植物|绿|草丛|草木|花草|叶|花|灌|棕|松|柏|竹|藤|苔|森林|园艺|flower)',
        re.I)),
    ('prop', re.compile(
        r'(car|vehicle|truck|\bbus(?:es)?\b|bench|lamp|light|sign|bollard|hydrant|trash|mailbox|traffic|seat|bike|bicycle|motorcycle|planter|fence|railing|aircon|air con|ac unit|dish'
        r'|车|路灯|灯|椅|路牌|标牌|标志|标识|消防栓|垃圾桶|垃圾|邮筒|信箱|自行车|单车|摩托|围栏|护栏|栏杆|空调|天线|卫星锅|设施|道具)',
        re.I)),
    ('building', re.compile(
        r'(building|facade|wall|roof|window|glass|door|floor|ceiling|room|interior|stair|balcon|elevator|column|beam'
        r'|建筑|楼|墙|屋顶|房顶|窗|玻璃|门|地板|楼板|天花|室内|楼梯|阳台|砖|电梯|立柱|梁|大厦|楼房|住宅)',
        re.I)),
    ('ground', re.compile(
        r'(streets?(?=[_\s.]|$)|lanes?(?=[_\s.]|$)|side\s*walks?(?=[_\s.]|$)|curbs?(?=[_\s.]|$)|roads?(?=[_\s.]|$)|pavement|asphalt|crosswalk|marking|plaza|parking|\bground\b|terrain|grass|lawn|base material|soil|dirt|gravel|manhole|drain|gutter|tram'
        r'|道路|街道|街|路|车道|马路|公路|人行道|人行道|路缘|路牙|广场|停车|车位|地面|地形|地表|草地|草坪|土壤|泥|碎石|井盖|排水|沟|轨道|斑马线|路面|铺装)',
        re.I)),
)

# 运行时可由自定义关键词扩充；None 表示使用纯内置规则
_CATEGORY_EXTRA = None


def configure_categories(settings=None):
    """根据场景设置编译材质分类规则。烘焙/分布开始时调用一次。"""
    global _CATEGORY_EXTRA
    extra = {}
    if settings is not None and getattr(settings, 'use_custom_categories', False):
        raw_map = {
            'veg': getattr(settings, 'cat_keywords_veg', ''),
            'prop': getattr(settings, 'cat_keywords_prop', ''),
            'building': getattr(settings, 'cat_keywords_building', ''),
            'ground': getattr(settings, 'cat_keywords_ground', ''),
        }
        for category, raw in raw_map.items():
            words = [w.strip() for w in re.split(r'[,，;；、\s]+', raw or '') if w.strip()]
            if words:
                extra[category] = re.compile('(' + '|'.join(re.escape(w) for w in words) + ')', re.I)
    _CATEGORY_EXTRA = extra or None


def _material_category(name):
    if not name:
        return 'unknown'
    for category, pattern in _CATEGORY_PATTERNS:
        if pattern.search(name):
            return category
    if _CATEGORY_EXTRA:
        for category, pattern in _CATEGORY_EXTRA.items():
            if pattern.search(name):
                return category
    return 'unknown'


def _has_citygen_generator(obj):
    for modifier in obj.modifiers:
        if modifier.type == 'NODES':
            group = getattr(modifier, 'node_group', None)
            if group is not None and 'City_Generator' in group.name:
                return True
            if 'City_Generator' in modifier.name:
                return True
    return False


def _terrain_data_from_terrain_object(obj):
    mesh = obj.data
    count = len(mesh.vertices)
    if count == 0:
        raise ValueError("地形对象没有顶点")
    raw = np.empty(count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', raw)
    local = raw.reshape(-1, 3)
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    world = local @ matrix[:3, :3].T + matrix[:3, 3]
    side = int(round(math.sqrt(count)))
    if obj.get('cf_terrain') and side * side == count:
        heights = world[:, 2].reshape(side, side)
        stats = {}
        try:
            stats = json.loads(obj.get('cf_stats', '{}'))
        except Exception:
            pass
        width = float(stats.get('width') or (world[:, 0].max() - world[:, 0].min()))
        depth = float(stats.get('depth') or (world[:, 1].max() - world[:, 1].min()))
        data = TerrainData(heights, width, depth, source='OBJECT', info=obj.get('cf_info', ''))
        raw_geo = obj.get('cf_geo')
        if raw_geo:
            try:
                data.geo = json.loads(raw_geo)
            except (ValueError, TypeError):
                pass
        return data
    return _terrain_data_from_mesh(obj)


def _terrain_data_from_mesh(obj, resolution=256):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        count = len(mesh.vertices)
        if count == 0:
            raise ValueError("地形对象没有顶点")
        raw = np.empty(count * 3, dtype=np.float64)
        mesh.vertices.foreach_get('co', raw)
        local = raw.reshape(-1, 3)
        matrix = np.array(evaluated.matrix_world, dtype=np.float64)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        min_corner = world.min(axis=0)
        max_corner = world.max(axis=0)
        width = float(max_corner[0] - min_corner[0])
        depth = float(max_corner[1] - min_corner[1])
        if width <= 0 or depth <= 0:
            raise ValueError("地形对象在 XY 平面的尺寸为 0")
        polygons = [tuple(poly.vertices) for poly in mesh.polygons]
        from mathutils.bvhtree import BVHTree
        bvh = BVHTree.FromPolygons(world.tolist(), polygons, all_triangles=False, epsilon=0.0)
    finally:
        evaluated.to_mesh_clear()
    xs = np.linspace(min_corner[0], max_corner[0], resolution)
    ys = np.linspace(min_corner[1], max_corner[1], resolution)
    heights = np.full((resolution, resolution), np.nan, dtype=np.float64)
    top = float(max_corner[2]) + 10.0
    for row, y in enumerate(ys):
        for col, x in enumerate(xs):
            hit, _normal, _index, _distance = bvh.ray_cast((float(x), float(y), top), (0.0, 0.0, -1.0))
            if hit is not None:
                heights[row, col] = float(hit[2])
    finite = heights[np.isfinite(heights)]
    if finite.size == 0:
        raise ValueError("无法从地形对象采样高度")
    heights[np.isnan(heights)] = float(finite.min())
    return TerrainData(heights, width, depth, source='OBJECT', info='从对象采样')


def get_terrain_data(settings):
    obj = settings.terrain_object
    if obj is None or obj.name not in bpy.data.objects:
        obj = bpy.data.objects.get(TERRAIN_OBJECT)
    if obj is None:
        raise ValueError("请先在“地形中心”生成地形")
    return _terrain_data_from_terrain_object(obj)


def find_layout_object(context, settings):
    if settings.target_object is not None and settings.target_object.name in bpy.data.objects:
        return settings.target_object
    obj = bpy.data.objects.get('ICity Base')
    if obj is not None and obj.type == 'MESH':
        return obj

    def has_generator(candidate):
        for modifier in candidate.modifiers:
            if modifier.type == 'NODES':
                group = getattr(modifier, 'node_group', None)
                if group is not None and 'City_Generator' in group.name:
                    return True
                if 'City_Generator' in modifier.name:
                    return True
        return False

    active = context.view_layer.objects.active
    if active is not None and active.type == 'MESH' and has_generator(active):
        return active
    for candidate in context.scene.objects:
        if candidate.type == 'MESH' and has_generator(candidate):
            return candidate
    return None


def layout_conform_state(context, settings):
    """Return (state, target): none / engine / mesh.

    Generated CityGen and ICity layouts are placed by their generators at bake
    time; pre-conforming their vertices would double-transform them.
    """
    target = find_layout_object(context, settings)
    if target is None:
        return 'none', None
    if target.name == 'ICity Base' or _has_citygen_generator(target):
        return 'engine', target
    return 'mesh', target


def conform_base(context, settings):
    state, target = layout_conform_state(context, settings)
    if state == 'none':
        raise ValueError("未找到城市布局对象：请选择目标对象，或先生成 ICity / CityGen 城市")
    if state == 'engine':
        settings.status = "生成器布局无需预贴合；烘焙时会按地形自动落位并贴合道路"
        print(f"[CityForge] {settings.status}")
        return target
    terrain = get_terrain_data(settings)
    mesh = target.data
    count = len(mesh.vertices)
    if count == 0:
        raise ValueError("布局对象没有顶点")
    raw = np.empty(count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', raw)
    local = raw.reshape(-1, 3)
    matrix = np.array(target.matrix_world, dtype=np.float64)
    inverse = np.linalg.inv(matrix)
    world = local @ matrix[:3, :3].T + matrix[:3, 3]
    world[:, 2] = terrain.sample(world[:, 0], world[:, 1]) + float(settings.conform_offset)
    back = world @ inverse[:3, :3].T + inverse[:3, 3]
    mesh.vertices.foreach_set('co', back.ravel())
    mesh.update()
    target['cf_conformed'] = True
    settings.status = f"布局已贴合地形：{target.name}（{count} 个顶点）"
    print(f"[CityForge] {settings.status}")
    return target


def _city_objects(context, settings=None):
    """收集可烘焙的城市对象。

    除了 CityGen/ICity 生成器布局，用户在“布局对象”里指定的普通网格、
    以及打过参考图/贴合标记的布局网格（② 用过的对象）同样算作城市来源，
    避免 ② 能贴合而 ③ 烘焙报“未找到可烘焙的城市对象”。
    """
    designated = None
    terrain_obj = None
    if settings is not None:
        candidate = getattr(settings, 'target_object', None)
        if candidate is not None and candidate.name in bpy.data.objects:
            designated = candidate
        terrain_obj = getattr(settings, 'terrain_object', None)
    result = []
    for obj in context.scene.objects:
        if obj.type != 'MESH':
            continue
        if obj.get('cf_terrain') or obj.get('cf_baked'):
            continue
        if terrain_obj is not None and obj == terrain_obj:
            continue
        is_designated = designated is not None and obj == designated
        try:
            visible = obj.visible_get()
        except Exception:
            visible = not obj.hide_viewport
        if not visible and not is_designated:
            continue
        generated = _has_citygen_generator(obj)
        collections = [collection.name for collection in obj.users_collection]
        if obj.name.startswith('ICity') or 'ICity' in collections or 'ICity_Procedural' in collections:
            generated = True
        marked_layout = (
            bool(obj.get('cf_layout_image')) or bool(obj.get('cf_conformed'))
            or bool(obj.get('cf_plan_layout'))
        )
        if generated or is_designated or marked_layout:
            result.append(obj)
    return result


def bake_preview(context, settings):
    configure_categories(settings)
    get_terrain_data(settings)
    sources = _city_objects(context, settings)
    if not sources:
        raise ValueError("未找到可烘焙的城市对象")
    depsgraph = context.evaluated_depsgraph_get()
    object_count = 0
    vertex_count = 0
    polygon_count = 0
    ground_polygon_count = 0
    ground_candidate_count = 0
    modifier_count = 0
    for obj in sources:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = None
        try:
            mesh = evaluated.to_mesh()
            if mesh is None or len(mesh.polygons) == 0:
                continue
            object_count += 1
            modifier_count += len(obj.modifiers)
            vertex_count += len(mesh.vertices)
            polygon_count += len(mesh.polygons)
            ground_indices = {
                index for index, material in enumerate(mesh.materials)
                if material is not None and _material_category(material.name) == 'ground'
            }
            if not ground_indices:
                continue
            material_index = np.empty(len(mesh.polygons), dtype=np.int64)
            mesh.polygons.foreach_get('material_index', material_index)
            areas = np.empty(len(mesh.polygons), dtype=np.float64)
            mesh.polygons.foreach_get('area', areas)
            ground_mask = np.isin(material_index, list(ground_indices))
            ground_polygon_count += int(ground_mask.sum())
            ground_candidate_count += int((ground_mask & (areas >= float(settings.ground_min_area))).sum())
        finally:
            if mesh is not None:
                evaluated.to_mesh_clear()
    selected_ground = min(int(settings.ground_max_faces), ground_candidate_count)
    text = (
        f"烘焙预估：对象 {object_count}，修改器 {modifier_count}，顶点约 {vertex_count}，"
        f"多边形约 {polygon_count}；地面多边形 {ground_polygon_count}，"
        f"达到细分面积 {ground_candidate_count}，本次最多处理 {selected_ground}"
    )
    print('[CityForge]', text)
    return {
        'text': text,
        'objects': object_count,
        'modifiers': modifier_count,
        'vertices': vertex_count,
        'polygons': polygon_count,
        'ground_polygons': ground_polygon_count,
        'ground_candidates': ground_candidate_count,
        'ground_selected': selected_ground,
    }


def _ensure_collection(name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    if collection.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(collection)
    return collection


def _mesh_is_degenerate(mesh):
    count = len(mesh.vertices)
    if count == 0:
        return True
    raw = np.empty(count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', raw)
    co = raw.reshape(-1, 3)
    extent = co.max(axis=0) - co.min(axis=0)
    return bool(extent.max() < 1e-4)


def _realize_group():
    group = bpy.data.node_groups.get(REALIZE_GROUP)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(REALIZE_GROUP, 'GeometryNodeTree')
    group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    group_input = group.nodes.new('NodeGroupInput')
    group_output = group.nodes.new('NodeGroupOutput')
    realize = group.nodes.new('GeometryNodeRealizeInstances')
    group.links.new(group_input.outputs['Geometry'], realize.inputs['Geometry'])
    group.links.new(realize.outputs['Geometry'], group_output.inputs['Geometry'])
    return group


def _subdivide_ground_sheets(mesh, target_length=2.5, min_area=50.0, max_faces=200):
    if mesh is None or len(mesh.vertices) == 0 or len(mesh.polygons) == 0:
        return 0
    ground_indices = {
        index for index, material in enumerate(mesh.materials)
        if material is not None and _material_category(material.name) == 'ground'
    }
    if not ground_indices:
        return 0
    poly_count = len(mesh.polygons)
    material_indices = np.empty(poly_count, dtype=np.int64)
    mesh.polygons.foreach_get('material_index', material_indices)
    areas = np.empty(poly_count, dtype=np.float64)
    mesh.polygons.foreach_get('area', areas)
    mask = np.isin(material_indices, list(ground_indices)) & (areas >= min_area)
    candidates = np.nonzero(mask)[0]
    if candidates.size == 0:
        return 0
    if candidates.size > max_faces:
        candidates = candidates[np.argsort(areas[candidates])[::-1][:max_faces]]
    import bmesh
    bm = bmesh.new()
    extra = 0
    try:
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        edges = set()
        max_length = 0.0
        face_count = len(bm.faces)
        for index in candidates:
            if index >= face_count:
                continue
            face = bm.faces[int(index)]
            if not face.is_valid or face.material_index not in ground_indices:
                continue
            for edge in face.edges:
                edges.add(edge)
                max_length = max(max_length, edge.calc_length())
        if not edges:
            return 0
        cuts = max(1, min(30, int(max_length / target_length)))
        before = len(bm.verts)
        bmesh.ops.subdivide_edges(bm, edges=list(edges), cuts=cuts, use_grid_fill=True)
        extra = len(bm.verts) - before
        if extra:
            bm.to_mesh(mesh)
            mesh.update()
    finally:
        bm.free()
    return extra


def _evaluated_copy(context, source, collection):
    duplicate = source.copy()
    if source.data is not None:
        duplicate.data = source.data.copy()
        duplicate.data.name = source.data.name + '_BAKE'
    duplicate.parent = None
    duplicate.matrix_world = source.matrix_world.copy()
    collection.objects.link(duplicate)
    modifier = duplicate.modifiers.new('CF_Realize', 'NODES')
    modifier.node_group = _realize_group()
    duplicate_mesh = duplicate.data
    try:
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        evaluated = duplicate.evaluated_get(depsgraph)
        try:
            evaluated_mesh = evaluated.to_mesh()
            if evaluated_mesh is None or len(evaluated_mesh.vertices) == 0:
                return None
            mesh = evaluated_mesh.copy()
        finally:
            evaluated.to_mesh_clear()
    finally:
        bpy.data.objects.remove(duplicate, do_unlink=True)
        if duplicate_mesh is not None and duplicate_mesh.users == 0:
            bpy.data.meshes.remove(duplicate_mesh)
    if _mesh_is_degenerate(mesh):
        bpy.data.meshes.remove(mesh)
        return None
    baked_object = bpy.data.objects.new(source.name + '_BAKE', mesh)
    collection.objects.link(baked_object)
    baked_object.matrix_world = source.matrix_world.copy()
    return baked_object


def _convert_sources(context, sources, collection):
    context.view_layer.update()
    converted = []
    for source in sources:
        try:
            duplicate = _evaluated_copy(context, source, collection)
        except Exception as exc:
            print(f"[CityForge] 求值 {source.name} 失败: {exc}")
            continue
        if duplicate is None:
            print(f"[CityForge] 跳过空几何：{source.name}")
            continue
        converted.append(duplicate)
    return converted


def _join_objects(context, objects, name):
    if not objects:
        return None
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objects:
        obj.select_set(True)
    context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    merged = context.view_layer.objects.active
    merged.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return merged


def _apply_object_transform(context, obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


def _join_into_object(context, target, obj):
    bpy.ops.object.select_all(action='DESELECT')
    target.select_set(True)
    obj.select_set(True)
    context.view_layer.objects.active = target
    bpy.ops.object.join()
    return context.view_layer.objects.active


def _conform_prepared_mesh_steps(settings, mesh, terrain, foundations=None, stage_origin=0.38,
                                 stage_span=0.54):
    extra = _subdivide_ground_sheets(
        mesh,
        target_length=float(settings.ground_target_length),
        min_area=float(settings.ground_min_area),
        max_faces=int(settings.ground_max_faces),
    )
    if extra:
        print(f"[CityForge] 地表大面细分：新增 {extra} 个顶点")

    vertex_count = len(mesh.vertices)
    if vertex_count == 0:
        raise ValueError("烘焙网格为空")
    co = np.empty(vertex_count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    edges = np.empty(len(mesh.edges) * 2, dtype=np.int64)
    try:
        mesh.edges.foreach_get('vertices', edges)
    except Exception:
        edges = np.zeros(0, dtype=np.int64)
    labels, component_count = _components(vertex_count, edges)
    mins, maxs, sizes = _component_stats(co, labels, component_count)
    blocking = _blocking_components(mesh, labels, component_count)
    groups, boxes, core_flags, sheet_flags = _groups(
        mins, maxs, sizes, settings.building_min_height, settings.building_min_area, blocking,
        mesh=mesh, labels=labels,
    )
    groups = _merge_groups_by_faces(mesh, groups, labels)
    component_kind = np.full(component_count, 'other', dtype=object)
    print(f"[CityForge] 组件 {component_count}，结构种子 {int(core_flags.sum())}，分组 {len(groups)}")
    original_z = co[:, 2].copy()
    component_delta = np.zeros(component_count, dtype=np.float64)
    ground_components = np.zeros(component_count, dtype=bool)
    datum = float(mins[:, 2].min()) if component_count else 0.0
    ground_limit = datum + max(2.0, float(settings.building_min_height))
    stats = {'buildings': 0, 'props': 0, 'grounds': 0, 'others': 0,
             'ground_vertices': 0, 'components': component_count}
    kind_group_counts = {'building': 0, 'road': 0, 'prop': 0, 'other': 0}
    foundations = foundations if foundations is not None else {'verts': [], 'faces': [], 'count': 0}
    group_step = max(1, len(groups) // 80)
    for group_index, group in enumerate(groups):
        if group_index % group_step == 0:
            yield (
                stage_origin + stage_span * group_index / max(1, len(groups)),
                f"烘焙：贴合建筑/道路/设施 {group_index}/{len(groups)}",
            )
        if not group:
            continue
        comp_boxes = [boxes[index] for index in group]
        group_min_z = min(box[2] for box in comp_boxes)
        group_max_z = max(box[5] for box in comp_boxes)
        group_min_x = min(box[0] for box in comp_boxes)
        group_max_x = max(box[3] for box in comp_boxes)
        group_min_y = min(box[1] for box in comp_boxes)
        group_max_y = max(box[4] for box in comp_boxes)
        group_height = group_max_z - group_min_z
        group_area = max(0.0, group_max_x - group_min_x) * max(0.0, group_max_y - group_min_y)
        min_dimension = min(group_max_x - group_min_x, group_max_y - group_min_y)
        has_core = bool(core_flags[list(group)].any())
        all_sheets = bool(sheet_flags[list(group)].all())
        is_building = (
            has_core
            and group_height >= settings.building_min_height
            and group_area >= settings.building_min_area
            and min_dimension >= 1.0
        )
        is_prop = (not is_building) and (not all_sheets) and group_height >= 1.0
        component_indices = list(group)
        if is_building:
            component_kind[component_indices] = 'building'
            stats['buildings'] += 1
            kind_group_counts['building'] += 1
            if settings.bake_buildings:
                median_height = terrain.median_bbox(group_min_x, group_max_x, group_min_y, group_max_y, 14)
                component_delta[component_indices] = median_height - group_min_z
                if settings.use_foundations:
                    foot_vertices = co[np.isin(labels, component_indices)]
                    near_base = foot_vertices[foot_vertices[:, 2] <= group_min_z + 0.6]
                    if len(near_base) < 3:
                        near_base = foot_vertices
                    hull = _convex_hull(near_base[:, :2])
                    if len(hull) >= 3:
                        hull_area = abs(sum(
                            hull[i][0] * hull[(i + 1) % len(hull)][1] - hull[(i + 1) % len(hull)][0] * hull[i][1]
                            for i in range(len(hull))
                        )) * 0.5
                        if hull_area < 0.12 * group_area:
                            hull = _convex_hull(foot_vertices[:, :2])
                    if len(hull) >= 3:
                        hull_x = [point[0] for point in hull]
                        hull_y = [point[1] for point in hull]
                        lowest = terrain.min_bbox(min(hull_x), max(hull_x), min(hull_y), max(hull_y), 14)
                        _add_foundation_geometry(
                            foundations, hull,
                            median_height + 0.04,
                            lowest - float(settings.foundation_extra),
                        )
            continue
        if not is_prop and group_max_z <= ground_limit:
            component_kind[component_indices] = 'road'
            ground_components[component_indices] = True
            stats['grounds'] += 1
            kind_group_counts['road'] += 1
            stats['ground_vertices'] += int(sum(int(sizes[index]) for index in group))
            continue
        if is_prop:
            component_kind[component_indices] = 'prop'
            stats['props'] += 1
            kind_group_counts['prop'] += 1
            if settings.bake_props:
                center_x = (group_min_x + group_max_x) / 2.0
                center_y = (group_min_y + group_max_y) / 2.0
                component_delta[component_indices] = float(terrain.sample(center_x, center_y)) - group_min_z
            continue
        stats['others'] += 1
        kind_group_counts['other'] += 1

    yield (stage_origin + stage_span, "烘焙：写入地形贴合高度…")
    new_z = original_z.copy()
    new_z += component_delta[labels]
    if settings.bake_roads:
        ground_vertex_mask = ground_components[labels]
        if ground_vertex_mask.any():
            ground_component_indices = np.nonzero(ground_components)[0]
            ground_base_z = float(mins[ground_component_indices, 2].min()) if ground_component_indices.size else 0.0
            ground_offsets = original_z - ground_base_z
            new_z[ground_vertex_mask] = (
                terrain.sample(co[ground_vertex_mask, 0], co[ground_vertex_mask, 1])
                + ground_offsets[ground_vertex_mask]
            )
    co[:, 2] = new_z
    mesh.vertices.foreach_set('co', co.ravel())
    mesh.update()
    stats['foundation_faces'] = len(foundations['faces'])
    return {
        'stats': stats,
        'labels': labels,
        'component_kind': component_kind,
        'component_sizes': sizes,
        'kind_group_counts': kind_group_counts,
    }


def _split_baked_mesh(context, target, labels, component_kind, component_sizes):
    """把烘焙结果按建筑/道路/设施/其他拆成独立对象。

    实现要点：不能依赖 bpy.ops.mesh.separate 的多轮拆分。
    separate 会重排顶点索引，使基于顶点标签的 face→类别映射在第二轮之后失效
    （道路组被拆走后，剩下的设施面查不到类别，会被误并入 other）。
    这里改为：一次性算出每个面的类别，再按类别直接重建各分组的网格，
    顶点索引全程自洽。
    """
    collection = bpy.data.collections.get(BAKE_COLLECTION)
    if collection is None:
        return [target]
    if len(target.data.polygons) == 0:
        return [target]

    component_count = int(len(component_sizes))
    face_components = _polygon_face_labels(target.data, labels)
    face_kinds = [
        str(component_kind[int(index)]) if index < len(component_kind) else 'other'
        for index in face_components
    ]

    # 读取源网格的面/顶点数据
    mesh = target.data
    loop_starts = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get('loop_start', loop_starts)
    loop_total = len(mesh.loops)
    loops = np.empty(loop_total, dtype=np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    vertex_count = len(mesh.vertices)
    coords = np.empty(vertex_count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', coords)
    coords = coords.reshape(-1, 3)
    material_indices = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get('material_index', material_indices)

    # 面 → 该面用到的顶点列表
    face_vertices = []
    for index in range(len(mesh.polygons)):
        start = int(loop_starts[index])
        end = int(loop_starts[index + 1]) if index + 1 < len(mesh.polygons) else loop_total
        face_vertices.append(loops[start:end])

    materials = list(mesh.materials)

    def build_part(kind, part_name):
        """按类别重建一个独立网格对象；该类别没有面时返回 None。"""
        selected = [i for i, face_kind in enumerate(face_kinds) if face_kind == kind]
        if not selected:
            return None
        used = sorted({int(v) for i in selected for v in face_vertices[i]})
        remap = np.empty(vertex_count, dtype=np.int64)
        remap.fill(-1)
        for new_index, old_index in enumerate(used):
            remap[old_index] = new_index
        new_vertices = coords[used]
        new_loops = []
        for i in selected:
            new_loops.extend(int(remap[int(v)]) for v in face_vertices[i])
        new_faces = []
        cursor = 0
        for i in selected:
            count = len(face_vertices[i])
            new_faces.append(list(new_loops[cursor:cursor + count]))
            cursor += count
        new_mesh = bpy.data.meshes.new(part_name)
        new_mesh.from_pydata(
            [tuple(vertex) for vertex in new_vertices],
            [],
            new_faces,
        )
        new_mesh.validate()
        new_mesh.update()
        for material in materials:
            new_mesh.materials.append(material)
        # from_pydata 会重排面顺序，逐面写回材质索引
        if len(new_mesh.polygons) == len(selected):
            new_mesh.polygons.foreach_set(
                'material_index',
                material_indices[np.asarray(selected, dtype=np.int64)],
            )
            new_mesh.update()
        obj = bpy.data.objects.new(part_name, new_mesh)
        collection.objects.link(obj)
        return obj

    result = []
    for kind, name in BAKE_SPLIT_NAMES.items():
        if kind == 'other':
            continue
        obj = build_part(kind, name)
        if obj is None:
            continue
        obj['cf_baked'] = True
        obj['cf_bake_part'] = kind
        obj['cf_bake_part_stats'] = json.dumps({
            'components': int((component_kind == kind).sum()),
            'vertices': int(component_sizes[component_kind == kind].sum()) if component_count else 0,
        }, ensure_ascii=False)
        mark_object(
            obj, ROLE_BAKED, source_module='city_forge.conform',
            stage='bake', bake_mode='SPLIT', bake_part=kind,
        )
        result.append(obj)

    # 原对象只保留 other 类别的面
    remaining = [i for i, face_kind in enumerate(face_kinds) if face_kind == 'other']
    if remaining:
        used = sorted({int(v) for i in remaining for v in face_vertices[i]})
        remap = np.empty(vertex_count, dtype=np.int64)
        remap.fill(-1)
        for new_index, old_index in enumerate(used):
            remap[old_index] = new_index
        new_loops = []
        for i in remaining:
            new_loops.extend(int(remap[int(v)]) for v in face_vertices[i])
        new_faces = []
        cursor = 0
        for i in remaining:
            count = len(face_vertices[i])
            new_faces.append(list(new_loops[cursor:cursor + count]))
            cursor += count
        target_mesh = bpy.data.meshes.new(BAKE_SPLIT_NAMES['other'])
        target_mesh.from_pydata(
            [tuple(vertex) for vertex in coords[used]],
            [],
            new_faces,
        )
        target_mesh.validate()
        target_mesh.update()
        for material in materials:
            target_mesh.materials.append(material)
        if len(target_mesh.polygons) == len(remaining):
            target_mesh.polygons.foreach_set(
                'material_index',
                material_indices[np.asarray(remaining, dtype=np.int64)],
            )
            target_mesh.update()
        old_mesh = target.data
        target.data = target_mesh
        if old_mesh is not None and old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)
        target.name = BAKE_SPLIT_NAMES['other']
        target['cf_baked'] = True
        target['cf_bake_part'] = 'other'
        target['cf_bake_part_stats'] = json.dumps({
            'components': int((component_kind == 'other').sum()),
            'vertices': int(component_sizes[component_kind == 'other'].sum()) if component_count else 0,
        }, ensure_ascii=False)
        mark_object(
            target, ROLE_BAKED, source_module='city_forge.conform',
            stage='bake', bake_mode='SPLIT', bake_part='other',
        )
        result.append(target)
    else:
        old_mesh = target.data
        bpy.data.objects.remove(target, do_unlink=True)
        if old_mesh is not None and old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)
    return result


def _components(vertex_count, edges):
    """求网格顶点的连通分量标签。

    采用向量化标签传播（np.minimum.at），而非纯 Python 并查集：
    benchmark 显示城市网格图上向量化算法快约一倍，且实现更简洁。
    这里把固定的 100 轮上限改为「收敛即停 + 安全上限」，
    避免极端细长/链状图超过 100 轮仍未收敛而串组。
    """
    parent = np.arange(vertex_count, dtype=np.int64)
    if edges.size == 0:
        return parent, vertex_count
    e0 = edges[0::2]
    e1 = edges[1::2]
    # 安全上限按规模自适应，至少 100，最多 512
    max_rounds = max(100, min(512, int(np.log2(max(vertex_count, 2))) * 4))
    converged = False
    for _ in range(max_rounds):
        candidate = parent.copy()
        np.minimum.at(candidate, e0, parent[e1])
        np.minimum.at(candidate, e1, parent[e0])
        updated = candidate[parent]
        if np.array_equal(updated, parent):
            converged = True
            break
        parent = updated
    if not converged:
        print(f"[CityForge] 警告：连通分量 {max_rounds} 轮未收敛（{vertex_count} 顶点），结果可能不完整")
    _roots, labels = np.unique(parent, return_inverse=True)
    return labels, int(labels.max()) + 1


def _polygon_face_labels(mesh, vertex_labels):
    polygon_count = len(mesh.polygons)
    if polygon_count == 0:
        return np.zeros(0, dtype=np.int64)
    loop_starts = np.empty(polygon_count, dtype=np.int64)
    mesh.polygons.foreach_get('loop_start', loop_starts)
    loop_total = len(mesh.loops)
    loops = np.empty(loop_total, dtype=np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    union = _UnionFind(polygon_count)
    seeds = np.empty(polygon_count, dtype=np.int64)
    face_edges = {}
    for face_index, loop_start in enumerate(loop_starts):
        loop_end = loop_starts[face_index + 1] if face_index + 1 < polygon_count else loop_total
        vertices = loops[int(loop_start):int(loop_end)]
        seeds[face_index] = int(vertex_labels[vertices[0]])
        for edge_index in range(len(vertices)):
            a = int(vertices[edge_index])
            b = int(vertices[(edge_index + 1) % len(vertices)])
            edge = (min(a, b), max(a, b))
            other = face_edges.get(edge)
            if other is None:
                face_edges[edge] = face_index
            else:
                union.union(other, face_index)
    result = np.empty(polygon_count, dtype=np.int64)
    root_to_label = {}
    for face_index in range(polygon_count):
        root = union.find(face_index)
        label = root_to_label.get(root)
        if label is None:
            label = int(seeds[face_index])
            root_to_label[root] = label
        result[face_index] = label
    return result


def _merge_groups_by_faces(mesh, groups, vertex_labels):
    union = _UnionFind(len(groups))
    group_by_component = {}
    for group_index, group in enumerate(groups):
        for component_index in group:
            group_by_component[int(component_index)] = group_index
    loop_starts = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get('loop_start', loop_starts)
    loop_total = len(mesh.loops)
    loops = np.empty(loop_total, dtype=np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    face_edges = {}
    polygon_union = _UnionFind(len(mesh.polygons))
    for face_index, loop_start in enumerate(loop_starts):
        loop_end = loop_starts[face_index + 1] if face_index + 1 < len(mesh.polygons) else loop_total
        vertices = loops[int(loop_start):int(loop_end)]
        for edge_index in range(len(vertices)):
            a = int(vertices[edge_index])
            b = int(vertices[(edge_index + 1) % len(vertices)])
            edge = (min(a, b), max(a, b))
            other_face = face_edges.get(edge)
            if other_face is not None:
                polygon_union.union(other_face, face_index)
            face_edges[edge] = face_index
    root_vertices = {}
    for face_index, loop_start in enumerate(loop_starts):
        loop_end = loop_starts[face_index + 1] if face_index + 1 < len(mesh.polygons) else loop_total
        vertices = loops[int(loop_start):int(loop_end)]
        root = polygon_union.find(face_index)
        root_vertices.setdefault(root, set()).update(int(v) for v in vertices)
    for vertices in root_vertices.values():
        group_indices = {
            group_by_component[int(vertex_labels[vertex])]
            for vertex in vertices
            if int(vertex_labels[vertex]) in group_by_component
        }
        group_indices = list(group_indices)
        for group_index in group_indices[1:]:
            union.union(group_indices[0], group_index)
    merged = {}
    result = []
    for group_index, group in enumerate(groups):
        root = union.find(group_index)
        target = merged.get(root)
        if target is None:
            merged[root] = len(result)
            result.append(group)
        else:
            result[target] = tuple(sorted(set(result[target]) | set(group)))
    return result


def _component_stats(co, labels, count):
    mins = np.full((count, 3), np.inf, dtype=np.float64)
    maxs = np.full((count, 3), -np.inf, dtype=np.float64)
    for axis in range(3):
        np.minimum.at(mins[:, axis], labels, co[:, axis])
        np.maximum.at(maxs[:, axis], labels, co[:, axis])
    sizes = np.bincount(labels, minlength=count)
    return mins, maxs, sizes


def _xy_overlap(a, b, margin=0.35):
    return not (
        a[3] < b[0] - margin or b[3] < a[0] - margin
        or a[4] < b[1] - margin or b[4] < a[1] - margin
    )


def _z_overlap(a, b, margin=1.5):
    return not (a[5] + margin < b[2] or b[5] + margin < a[2])


def _inside_xy(inner, outer, margin=0.5):
    return (
        inner[0] >= outer[0] - margin and inner[3] <= outer[3] + margin
        and inner[1] >= outer[1] - margin and inner[4] <= outer[4] + margin
    )


class _UnionFind:
    def __init__(self, size):
        self.parent = list(range(size))

    def find(self, index):
        parent = self.parent
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _blocking_components(mesh, labels, count):
    flags = np.zeros(count, dtype=bool)
    if count == 0 or len(mesh.polygons) == 0 or len(mesh.materials) == 0:
        return flags
    order = {'ground': 0, 'veg': 1, 'prop': 2, 'building': 3, 'unknown': 4}
    categories = np.array(
        [order[_material_category(material.name if material is not None else '')]
         for material in mesh.materials],
        dtype=np.int64,
    )
    if not (categories < 4).any():
        return flags
    poly_count = len(mesh.polygons)
    loop_starts = np.empty(poly_count, dtype=np.int64)
    mesh.polygons.foreach_get('loop_start', loop_starts)
    loops = np.empty(len(mesh.loops), dtype=np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    material_indices = np.empty(poly_count, dtype=np.int64)
    mesh.polygons.foreach_get('material_index', material_indices)
    if material_indices.size == 0 or int(material_indices.max()) >= len(categories):
        return flags
    poly_labels = labels[loops[loop_starts]]
    material_categories = categories[material_indices]
    totals = np.bincount(poly_labels, minlength=count)
    blocking = np.zeros(count, dtype=np.int64)
    for category in (0, 1, 2):
        selected = material_categories == category
        if selected.any():
            blocking += np.bincount(poly_labels[selected], minlength=count)
    valid = totals > 0
    flags[valid] = blocking[valid] * 2 >= totals[valid]
    return flags


def _groups(mins, maxs, sizes, building_min_height, building_min_area=20.0, blocking=None,
            margin=0.3, mesh=None, labels=None):
    count = len(sizes)
    boxes = []
    metrics = []
    seeds = []
    datum = float(mins[:, 2].min()) if count else 0.0
    for index in range(count):
        box = (
            float(mins[index, 0]), float(mins[index, 1]), float(mins[index, 2]),
            float(maxs[index, 0]), float(maxs[index, 1]), float(maxs[index, 2]),
        )
        boxes.append(box)
        width = max(0.0, box[3] - box[0])
        depth = max(0.0, box[4] - box[1])
        height = max(0.0, box[5] - box[2])
        area = width * depth
        max_dimension = max(width, depth, 1e-9)
        sheet = area > 400.0 and (height < 1.0 or height < 0.25 * max_dimension)
        if area > 400.0 and sizes[index] < 32:
            sheet = True
        metrics.append((width, depth, height, area, sheet))
        if width <= 0.0 and depth <= 0.0 and height <= 0.0:
            continue
        if box[5] <= datum + 1.0 and height < 1.0:
            continue
        seeds.append(index)

    # CityGen towers are built from thousands of disconnected facade shards;
    # cluster components by footprint proximity instead of per-component height.
    # Owner-per-cell rasterization avoids quadratic candidate pairs; props only join
    # structures when their footprints really overlap (keeps roof units with buildings,
    # stops parked-car rows bridging separate blocks).
    union = _UnionFind(count)
    cell = 0.5
    owners_struct = {}
    owners_other = {}
    structural = None if blocking is None else ~blocking

    def boxes_overlap(box, b):
        return min(box[3], b[3]) > max(box[0], b[0]) and min(box[4], b[4]) > max(box[1], b[1])

    for index in seeds:
        box = boxes[index]
        is_struct = True if structural is None else bool(structural[index])
        x0 = int(math.floor((box[0] - margin) / cell))
        x1 = int(math.floor((box[3] + margin) / cell))
        y0 = int(math.floor((box[1] - margin) / cell))
        y1 = int(math.floor((box[4] + margin) / cell))
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                key = (cx, cy)
                if is_struct:
                    other = owners_struct.get(key)
                    if other is None:
                        owners_struct[key] = index
                    else:
                        union.union(other, index)
                    mixed = owners_other.get(key)
                    if mixed is not None and boxes_overlap(box, boxes[mixed]):
                        union.union(mixed, index)
                else:
                    other = owners_other.get(key)
                    if other is None:
                        owners_other[key] = index
                    else:
                        union.union(other, index)
                    mixed = owners_struct.get(key)
                    if mixed is not None and boxes_overlap(box, boxes[mixed]):
                        union.union(mixed, index)

    seed_set = set(seeds)
    grouped = {}
    for index in seeds:
        root = union.find(index)
        grouped.setdefault(root, []).append(index)
    result = [tuple(indices) for indices in grouped.values()]
    result.extend([(index,) for index in range(count) if index not in seed_set])
    core_flags = np.zeros(count, dtype=bool)
    sheet_flags = np.zeros(count, dtype=bool)
    if seeds:
        seed_index = np.asarray(seeds, dtype=np.int64)
        if blocking is None:
            core_flags[seed_index] = True
        else:
            core_flags[seed_index] = ~blocking[seed_index]
    sheet_flags[:] = [metric[4] for metric in metrics]
    return result, boxes, core_flags, sheet_flags


def _convex_hull(points):
    unique = sorted({(round(float(x), 3), round(float(y), 3)) for x, y in points})
    if len(unique) <= 2:
        return unique

    def cross(origin, a, b):
        return (a[0] - origin[0]) * (b[1] - origin[1]) - (a[1] - origin[1]) * (b[0] - origin[0])

    lower = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _foundation_material():
    mat = bpy.data.materials.get(FOUNDATION_MATERIAL)
    if mat is None:
        mat = bpy.data.materials.new(FOUNDATION_MATERIAL)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Base Color'].default_value = (0.23, 0.225, 0.205, 1.0)
    if 'Roughness' in bsdf.inputs:
        bsdf.inputs['Roughness'].default_value = 0.95
    mat.node_tree.links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
    mat.diffuse_color = (0.23, 0.225, 0.205, 1.0)
    return mat


def _add_foundation_geometry(accumulated, hull, top_z, bottom_z):
    if len(hull) < 3 or top_z - bottom_z < 0.02:
        return
    offset = accumulated['count']
    n = len(hull)
    for x, y in hull:
        accumulated['verts'].append((x, y, bottom_z))
    for x, y in hull:
        accumulated['verts'].append((x, y, top_z))
    accumulated['faces'].append(tuple(range(offset + n - 1, offset - 1, -1)))
    accumulated['faces'].append(tuple(range(offset + n, offset + 2 * n)))
    for index in range(n):
        nxt = (index + 1) % n
        accumulated['faces'].append((
            offset + index, offset + nxt, offset + n + nxt, offset + n + index,
        ))
    accumulated['count'] += 2 * n


def _cleanup_previous_bake(settings):
    restore_bake(settings, update_status=False)
    collection = bpy.data.collections.get(BAKE_COLLECTION)
    if collection is not None:
        for obj in list(collection.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection)


def bake_city_steps(settings, context=None):
    context = context or bpy.context
    configure_categories(settings)
    terrain = get_terrain_data(settings)
    _cleanup_previous_bake(settings)
    try:
        settings.id_data['cf_bake_in_progress'] = True
    except Exception:
        pass
    yield (0.02, "烘焙：准备地形与城市对象…")
    sources = _city_objects(context, settings)
    if not sources:
        raise ValueError("未找到可烘焙的城市对象。请先生成城市，并确认布局/生成对象可见。")
    records = []
    for obj in sources:
        try:
            hidden = obj.hide_get()
        except Exception:
            hidden = False
        records.append({
            'name': obj.name,
            'hide_viewport': obj.hide_viewport,
            'hide_render': obj.hide_render,
            'hidden': hidden,
        })
    yield (0.10, f"烘焙：记录 {len(records)} 个源对象，开始实体化…")
    collection = _ensure_collection(BAKE_COLLECTION)
    foundations = {'verts': [], 'faces': [], 'count': 0}
    output_mode = getattr(settings, 'bake_output_mode', 'MERGED')
    baked_objects = []
    total_stats = {'buildings': 0, 'props': 0, 'grounds': 0, 'others': 0,
                   'ground_vertices': 0, 'components': 0, 'foundation_faces': 0}

    if output_mode == 'KEEP':
        from .performance import source_fingerprint, terrain_fingerprint
        terrain_key = terrain_fingerprint(settings)
        for index, source in enumerate(sources):
            yield (
                0.10 + 0.15 * index / max(1, len(sources)),
                f"烘焙：实体化 {index + 1}/{len(sources)}：{source.name}",
            )
            baked = _evaluated_copy(context, source, collection)
            if baked is None:
                continue
            _apply_object_transform(context, baked)
            origin = 0.25 + 0.65 * index / max(1, len(sources))
            span = 0.65 / max(1, len(sources))
            conform_result = yield from _conform_prepared_mesh_steps(
                settings, baked.data, terrain, foundations=foundations,
                stage_origin=origin, stage_span=span,
            )
            for key in ('buildings', 'props', 'grounds', 'others', 'components', 'ground_vertices'):
                total_stats[key] += int(conform_result['stats'].get(key, 0))
            baked.name = source.name + '_Baked'
            baked['cf_baked'] = True
            baked['cf_bake_mode'] = output_mode
            baked['cf_source_name'] = source.name
            baked['cf_source_key'] = source_fingerprint(source, context)
            baked['cf_terrain_key'] = terrain_key
            mark_object(
                baked, ROLE_BAKED, source_module='city_forge.conform',
                stage='bake', bake_mode=output_mode,
            )
            baked['cf_bake_stats'] = json.dumps(conform_result['stats'], ensure_ascii=False)
            baked_objects.append(baked)
        if not baked_objects:
            raise ValueError("城市对象转换后为空，请检查生成器是否有效。")
    else:
        merged = None
        for index, source in enumerate(sources):
            yield (
                0.10 + 0.15 * index / max(1, len(sources)),
                f"烘焙：实体化并增量合并 {index + 1}/{len(sources)}：{source.name}",
            )
            converted = _evaluated_copy(context, source, collection)
            if converted is None:
                continue
            _apply_object_transform(context, converted)
            if merged is None:
                converted.name = BAKE_OBJECT
                merged = converted
            else:
                merged = _join_into_object(context, merged, converted)
        if merged is None:
            raise ValueError("城市对象转换后为空，请检查生成器是否有效。")
        yield (0.25, "烘焙：已增量合并，分析网格组件与贴合分组…")
        conform_result = yield from _conform_prepared_mesh_steps(
            settings, merged.data, terrain, foundations=foundations,
            stage_origin=0.30, stage_span=0.60,
        )
        for key in ('buildings', 'props', 'grounds', 'others', 'components', 'ground_vertices'):
            total_stats[key] += int(conform_result['stats'].get(key, 0))
        if output_mode == 'SPLIT':
            yield (0.93, "烘焙：按建筑、道路、设施拆分对象…")
            baked_objects = _split_baked_mesh(
                context, merged,
                conform_result['labels'], conform_result['component_kind'],
                conform_result['component_sizes'],
            )
            for obj in baked_objects:
                obj['cf_bake_mode'] = output_mode
        else:
            merged.name = BAKE_OBJECT
            merged['cf_baked'] = True
            merged['cf_bake_mode'] = output_mode
            mark_object(
                merged, ROLE_BAKED, source_module='city_forge.conform',
                stage='bake', bake_mode=output_mode,
            )
            merged['cf_bake_stats'] = json.dumps(conform_result['stats'], ensure_ascii=False)
            baked_objects = [merged]

    total_stats['foundation_faces'] = len(foundations['faces'])

    if foundations['verts']:
        foundation_mesh = bpy.data.meshes.new(FOUNDATION_OBJECT)
        foundation_mesh.from_pydata(foundations['verts'], [], foundations['faces'])
        foundation_mesh.validate()
        foundation_mesh.update()
        foundation_mesh.materials.append(_foundation_material())
        foundation_obj = bpy.data.objects.new(FOUNDATION_OBJECT, foundation_mesh)
        collection.objects.link(foundation_obj)
        foundation_obj['cf_foundation'] = True
        mark_object(
            foundation_obj, ROLE_FOUNDATION, source_module='city_forge.conform',
            stage='bake',
        )
        try:
            foundation_obj.hide_set(False)
        except Exception:
            pass

    for record in records:
        obj = bpy.data.objects.get(record['name'])
        if obj is None:
            continue
        obj.hide_viewport = True
        obj.hide_render = True
        try:
            obj.hide_set(True)
        except Exception:
            pass
    settings.baked_originals = json.dumps(records, ensure_ascii=False)
    for obj in baked_objects:
        if 'cf_bake_stats' not in obj:
            obj['cf_bake_stats'] = json.dumps(total_stats, ensure_ascii=False)
    stats_text = json.dumps(total_stats, ensure_ascii=False)
    if output_mode == 'MERGED' and baked_objects:
        baked_objects[0]['cf_bake_stats'] = stats_text
    settings.id_data['cf_last_bake_stats'] = stats_text
    output_label = {
        'MERGED': '合并输出',
        'SPLIT': f'分组输出 {len(baked_objects)} 个对象',
        'KEEP': f'逐对象输出 {len(baked_objects)} 个对象',
    }.get(output_mode, output_mode)
    settings.status = (
        f"烘焙完成（{output_label}）：建筑 {total_stats['buildings']} 组，"
        f"设施 {total_stats['props']} 组，道路组件 {total_stats['grounds']}，"
        f"道路顶点 {total_stats['ground_vertices']}，地基面 {len(foundations['faces'])}"
    )
    update_stage(
        context.scene,
        'bake',
        output_mode=output_mode,
        buildings=int(total_stats['buildings']),
        roads=int(total_stats['grounds']),
        props=int(total_stats['props']),
        foundation_faces=int(len(foundations['faces'])),
    )
    print(f"[CityForge] {settings.status}")
    try:
        settings.id_data.pop('cf_bake_in_progress', None)
    except Exception:
        pass
    return baked_objects[0] if baked_objects else None


def bake_city_abort(settings, message="烘焙已取消"):
    """Remove temporary bake data after a failed or cancelled bake."""
    id_data = settings.id_data
    in_progress = True
    try:
        in_progress = bool(id_data.get('cf_bake_in_progress'))
    except Exception:
        pass
    if not in_progress:
        settings.status = message
        print(f"[CityForge] {message}")
        return
    try:
        _cleanup_previous_bake(settings)
    except Exception:
        traceback.print_exc()
    try:
        id_data.pop('cf_bake_in_progress', None)
    except Exception:
        pass
    settings.status = message
    print(f"[CityForge] {message}")


def bake_city(context, settings):
    """Synchronous wrapper (scripts/tests); UI uses bake_city_steps via tasks."""
    steps = bake_city_steps(settings, context=context)
    try:
        while True:
            next(steps)
    except StopIteration as stop:
        return stop.value
    except Exception:
        bake_city_abort(settings, "烘焙失败，临时结果已清理")
        raise


def restore_bake(settings, update_status=True):
    records = []
    try:
        records = json.loads(settings.baked_originals or '[]')
    except Exception:
        records = []
    for record in records:
        obj = bpy.data.objects.get(record.get('name', ''))
        if obj is None:
            continue
        obj.hide_viewport = bool(record.get('hide_viewport', False))
        obj.hide_render = bool(record.get('hide_render', False))
        try:
            obj.hide_set(bool(record.get('hidden', False)))
        except Exception:
            pass
    settings.baked_originals = '[]'
    collection = bpy.data.collections.get(BAKE_COLLECTION)
    if collection is not None:
        for obj in list(collection.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection)
    if update_status:
        settings.status = "已还原烘焙城市"
