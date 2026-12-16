"""动态车流与路径行人：沿道路中心线循环行驶 / 行走的 Follow Path 动画。

由 CityLayoutStudio 的 traffic.py / pedestrians.py 整合而来，改用 CityForge 的
CF_ 命名、材质与足迹道路中心线（CF_Plan_Route_*）。运动使用 Blender 内置
Follow Path 约束和简单驱动表达式（仅数学运算与自定义属性，不执行外部脚本）。
"""

import time

import bpy
import numpy as np

from . import plan_layout
from .population import _CAR_PAINTS, _SHIRTS, _basic_material
from .project import ROLE_POPULATION, mark_object, update_stage

TRAFFIC_COLLECTION = 'CSS_Traffic'
PATH_PED_COLLECTION = 'CSS_PathPedestrians'
MOTION_ROUTE_COLLECTION = 'CSS_MotionRoutes'
TRAFFIC_TAG = 'cf_traffic'
PATH_PED_TAG = 'cf_path_pedestrian'
MOTION_ROUTE_TAG = 'cf_motion_route'

_HEADLIGHT = ('CF_Car_Headlight', (1.0, 0.95, 0.75, 1.0))
_TAILLIGHT = ('CF_Car_Taillight', (0.90, 0.05, 0.05, 1.0))
_TIRE = ('CF_Car_Tire', (0.03, 0.03, 0.03, 1.0))
_PANTS = ('CF_Ped_Pants', (0.10, 0.11, 0.15, 1.0))
_SKIN = ('CF_Ped_Skin', (0.72, 0.52, 0.40, 1.0))

_vehicle_meshes = None
_walker_meshes = None


def _emissive_material(name, rgba, strength=4.0):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = _basic_material(name, rgba, roughness=0.4)
    shader = material.node_tree.nodes.get('Principled BSDF')
    if shader is not None:
        for key, value in (
            ('Emission Color', rgba),
            ('Emission Strength', strength),
        ):
            if key in shader.inputs:
                shader.inputs[key].default_value = value
    return material


def _box(verts, faces, x0, x1, y0, y1, z0, z1):
    base = len(verts)
    for zb in (z0, z1):
        for xb, yb in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            verts.append((xb, yb, zb))
    faces.extend((
        (base + 0, base + 3, base + 2, base + 1),
        (base + 4, base + 5, base + 6, base + 7),
        (base + 0, base + 1, base + 5, base + 4),
        (base + 1, base + 2, base + 6, base + 5),
        (base + 2, base + 3, base + 7, base + 6),
        (base + 3, base + 0, base + 4, base + 7),
    ))


def _build_mesh(name, verts, faces, materials, mats):
    mesh = bpy.data.meshes.get(name)
    if mesh is not None:
        bpy.data.meshes.remove(mesh)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.validate()
    mesh.update()
    for material in materials:
        mesh.materials.append(material)
    if mats:
        mesh.polygons.foreach_set('material_index', np.asarray(mats, dtype=np.int32))
    return mesh.name


def _vehicle_meshes_lazy():
    global _vehicle_meshes
    if _vehicle_meshes and all(name in bpy.data.meshes for name in _vehicle_meshes):
        return _vehicle_meshes
    glass = _basic_material('CF_Car_Glass', (0.05, 0.08, 0.10, 1.0), roughness=0.15, metallic=0.3)
    tire = _basic_material(*_TIRE, roughness=0.9)
    head = _emissive_material(*_HEADLIGHT)
    tail = _emissive_material(*_TAILLIGHT)
    names = []
    for index, (name, color) in enumerate(_CAR_PAINTS):
        body = _basic_material(name, color, roughness=0.35, metallic=0.6)
        verts = []
        faces = []
        mats = []
        # 车头朝 +Y；下车身、座舱、四轮、前灯 / 尾灯
        _box(verts, faces, -0.95, 0.95, -2.2, 2.2, 0.36, 1.05)
        mats.extend([0] * 6)
        _box(verts, faces, -0.80, 0.80, -1.25, 0.70, 1.05, 1.60)
        mats.extend([1] * 6)
        for side in (-1, 1):
            for axle in (-1, 1):
                x0, x1 = sorted((side * 0.80, side * 0.98))
                yc = axle * 1.40
                _box(verts, faces, x0, x1, yc - 0.35, yc + 0.35, 0.02, 0.64)
                mats.extend([2] * 6)
        for side in (-1, 1):
            x0, x1 = sorted((side * 0.55, side * 0.82))
            _box(verts, faces, x0, x1, 2.18, 2.28, 0.65, 0.85)
            mats.extend([3] * 6)
            _box(verts, faces, x0, x1, -2.28, -2.18, 0.70, 0.90)
            mats.extend([4] * 6)
        names.append(_build_mesh(
            f'CF_Traffic_Car_Body_{index}', verts, faces,
            (body, glass, tire, head, tail), mats,
        ))
    _vehicle_meshes = names
    return _vehicle_meshes


def _walker_meshes_lazy():
    global _walker_meshes
    if (
        _walker_meshes
        and all(name in bpy.data.meshes for name in _walker_meshes['bodies'])
        and _walker_meshes['leg'] in bpy.data.meshes
    ):
        return _walker_meshes
    pants = _basic_material(*_PANTS, roughness=0.9)
    skin = _basic_material(*_SKIN, roughness=0.75)
    bodies = []
    for index, (name, color) in enumerate(_SHIRTS):
        shirt = _basic_material(name, color, roughness=0.85)
        verts = []
        faces = []
        mats = []
        _box(verts, faces, -0.21, 0.21, -0.12, 0.12, 0.79, 1.40)
        mats.extend([0] * 6)
        for side in (-1, 1):
            _box(verts, faces, side * 0.24, side * 0.34, -0.055, 0.055, 0.86, 1.34)
            mats.extend([0] * 6)
        _box(verts, faces, -0.115, 0.115, -0.11, 0.11, 1.42, 1.66)
        mats.extend([2] * 6)
        bodies.append(_build_mesh(
            f'CF_Traffic_Walker_Body_{index}', verts, faces,
            (shirt, pants, skin), mats,
        ))
    leg_verts = []
    leg_faces = []
    _box(leg_verts, leg_faces, -0.075, 0.075, -0.075, 0.075, -0.79, 0.0)
    leg_name = _build_mesh('CF_Traffic_Walker_Leg', leg_verts, leg_faces, (pants,), [])
    _walker_meshes = {'bodies': bodies, 'leg': leg_name}
    return _walker_meshes


def _ensure_collection(name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    scene = bpy.context.scene
    if collection.name not in scene.collection.children:
        scene.collection.children.link(collection)
    return collection


def _prune_collection(name):
    collection = bpy.data.collections.get(name)
    if collection is not None and not collection.objects and not collection.children:
        bpy.data.collections.remove(collection)


def _remove_tagged(tag):
    removed = 0
    for obj in list(bpy.data.objects):
        if obj.get(tag):
            bpy.data.objects.remove(obj, do_unlink=True)
            removed += 1
    return removed


def _add_driver(owner, path, expression, variables, index=-1, source=None):
    """添加简单驱动表达式；变量读取 source（默认 owner）上的自定义属性。"""
    fcurve = owner.driver_add(path, index)
    driver = fcurve.driver
    driver.type = 'SCRIPTED'
    target = source if source is not None else owner
    for name in variables:
        variable = driver.variables.new()
        variable.name = name
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id_type = 'OBJECT'
        variable.targets[0].id = target
        variable.targets[0].data_path = f'["{name}"]'
    driver.expression = expression
    return fcurve


def _spline_points_world(obj, spline):
    matrix = obj.matrix_world
    if spline.type == 'BEZIER':
        return [matrix @ point.co for point in spline.bezier_points]
    return [matrix @ point.co.to_3d() for point in spline.points]


def _ensure_route_length(obj):
    length = obj.get('cf_route_length')
    if length is not None and float(length) > 0.0:
        return max(float(length), 1.0)
    total = 0.0
    for spline in obj.data.splines:
        points = _spline_points_world(obj, spline)
        total += sum(
            (points[index] - points[index - 1]).length
            for index in range(1, len(points))
        )
    total = max(total, 1.0)
    obj['cf_route_length'] = total
    return total


def _routes_from_curves(scene, curve_objects):
    source_key = ','.join(sorted(obj.name for obj in curve_objects))
    existing = [
        obj for obj in scene.objects
        if obj.type == 'CURVE' and obj.get(MOTION_ROUTE_TAG)
    ]
    if existing and all(obj.get('cf_route_source') == source_key for obj in existing):
        for obj in existing:
            _ensure_route_length(obj)
        return sorted(existing, key=lambda item: item.name)
    for obj in existing:
        curve = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if curve is not None and curve.users == 0:
            bpy.data.curves.remove(curve)
    collection = _ensure_collection(MOTION_ROUTE_COLLECTION)
    created = []
    for source in curve_objects:
        matrix = source.matrix_world
        for spline in source.data.splines:
            if spline.type == 'BEZIER':
                points = [matrix @ point.co for point in spline.bezier_points]
            else:
                points = [matrix @ point.co.to_3d() for point in spline.points]
            if len(points) < 2:
                continue
            name = f'CF_Motion_Route_{len(created):02d}'
            curve = bpy.data.curves.new(name, 'CURVE')
            curve.dimensions = '3D'
            curve.use_path = True
            target = curve.splines.new('POLY')
            target.points.add(len(points) - 1)
            for index, point in enumerate(points):
                target.points[index].co = (point.x, point.y, point.z, 1.0)
            route = bpy.data.objects.new(name, curve)
            collection.objects.link(route)
            route[MOTION_ROUTE_TAG] = True
            route['cf_route_source'] = source_key
            length = sum(
                (points[index] - points[index - 1]).length
                for index in range(1, len(points))
            )
            route['cf_route_length'] = max(length, 1.0)
            route.hide_render = True
            route.display_type = 'WIRE'
            created.append(route)
    return created


def collect_routes(scene, settings):
    """返回可用于车流 / 路径行人的路线曲线：指定集合优先，否则用足迹道路中心线。"""
    pointer = getattr(settings, 'traffic_path_collection', None)
    if pointer is not None and pointer.name in bpy.data.collections:
        curves = [obj for obj in pointer.all_objects if obj.type == 'CURVE']
        if curves:
            converted = _routes_from_curves(scene, curves)
            if converted:
                return converted
    routes = []
    for obj in scene.objects:
        if obj.type == 'CURVE' and (obj.get(plan_layout.ROUTE_TAG) or obj.get(MOTION_ROUTE_TAG)):
            if obj.get(plan_layout.ROUTE_TAG) and not obj.data.use_path:
                obj.data.use_path = True
            _ensure_route_length(obj)
            routes.append(obj)
    return routes


def _prune_motion_routes():
    if any(
        obj.get(TRAFFIC_TAG) or obj.get(PATH_PED_TAG)
        for obj in bpy.data.objects
    ):
        return
    for obj in list(bpy.data.objects):
        if not obj.get(MOTION_ROUTE_TAG):
            continue
        curve = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if curve is not None and curve.users == 0:
            bpy.data.curves.remove(curve)
    _prune_collection(MOTION_ROUTE_COLLECTION)


def _resolve_seed(raw):
    seed = int(raw)
    if seed <= 0:
        seed = int(time.time_ns() & 0x7FFFFFFF)
    return seed


def _route_pick(routes, cumulative, rng):
    route_index = int(np.searchsorted(cumulative, float(rng.random()) * float(cumulative[-1])))
    route_index = min(max(route_index, 0), len(routes) - 1)
    route = routes[route_index]
    return route, _ensure_route_length(route)


def _speed_range(low, high):
    low = float(low)
    high = float(high)
    if high < low:
        low, high = high, low
    if high - low < 0.05:
        high = low + 0.05
    return low, high


def _spawn_vehicle(collection, routes, cumulative, rng, index, settings, fps, meshes):
    route, length = _route_pick(routes, cumulative, rng)
    low, high = _speed_range(settings.traffic_speed_min, settings.traffic_speed_max)
    speed = low + float(rng.random()) * (high - low)
    phase = float(rng.random())
    reverse = bool(settings.traffic_reverse) and bool(rng.random() < 0.5)
    lane = float(settings.traffic_lane_offset) * (-1.0 if reverse else 1.0)
    rate = speed / (fps * length)

    root = bpy.data.objects.new(f'CF_Traffic_{index:04d}', None)
    root.empty_display_type = 'CIRCLE'
    root.empty_display_size = 0.8
    root[TRAFFIC_TAG] = True
    root['cf_phase'] = phase
    root['cf_rate'] = rate
    collection.objects.link(root)
    mark_object(root, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='traffic')

    constraint = root.constraints.new('FOLLOW_PATH')
    constraint.name = 'Follow Path'
    constraint.target = route
    constraint.use_fixed_location = True
    constraint.use_curve_follow = True
    constraint.forward_axis = 'TRACK_NEGATIVE_Y' if reverse else 'FORWARD_Y'
    constraint.up_axis = 'UP_Z'
    if reverse:
        expression = '1.0 - fmod(cf_phase + frame*cf_rate, 1.0)'
    else:
        expression = 'fmod(cf_phase + frame*cf_rate, 1.0)'
    _add_driver(
        root, 'constraints["Follow Path"].offset_factor',
        expression, ('cf_phase', 'cf_rate'),
    )

    rig = bpy.data.objects.new(f'CF_Traffic_Rig_{index:04d}', None)
    rig[TRAFFIC_TAG] = True
    mark_object(rig, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='traffic')
    rig.location = (lane, 0.0, 0.0)
    rig.empty_display_size = 0.2
    collection.objects.link(rig)
    rig.parent = root

    body = bpy.data.objects.new(
        f'CF_Traffic_Body_{index:04d}',
        bpy.data.meshes[meshes[int(rng.integers(0, len(meshes)))]],
    )
    body[TRAFFIC_TAG] = True
    mark_object(body, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='traffic')
    collection.objects.link(body)
    body.parent = rig
    return root


def add_traffic(context, settings):
    scene = context.scene
    count = int(settings.traffic_count)
    if count <= 0:
        raise ValueError("动态车流数量必须大于 0")
    routes = [obj for obj in collect_routes(scene, settings) if obj.type == 'CURVE']
    if not routes:
        raise ValueError(
            "没有可用路线：请先“生成足迹建筑”提取道路中心线，"
            "或在“车辆与行人”面板指定包含曲线路径的路线集合"
        )
    _remove_tagged(TRAFFIC_TAG)
    collection = _ensure_collection(TRAFFIC_COLLECTION)
    meshes = _vehicle_meshes_lazy()
    lengths = np.asarray([_ensure_route_length(obj) for obj in routes], dtype=np.float64)
    cumulative = np.cumsum(lengths)
    seed = _resolve_seed(settings.traffic_seed)
    rng = np.random.default_rng(seed)
    fps = max(float(scene.render.fps) / max(float(scene.render.fps_base), 0.001), 1.0)
    for index in range(count):
        _spawn_vehicle(collection, routes, cumulative, rng, index, settings, fps, meshes)
    direction = '双向车道' if settings.traffic_reverse else '单向'
    settings.traffic_info = (
        f"已添加动态车流 {count} 辆，沿 {len(routes)} 条路线循环行驶"
        f"（{direction}，种子 {seed}）"
    )
    settings.status = settings.traffic_info
    update_stage(scene, 'population', traffic=int(count), traffic_seed=int(seed))
    return count


def clear_traffic(context=None, settings=None):
    removed = _remove_tagged(TRAFFIC_TAG)
    _prune_collection(TRAFFIC_COLLECTION)
    _prune_motion_routes()
    if settings is not None:
        settings.traffic_info = "尚未添加动态车流"
        settings.status = f"已清除动态车流（{removed} 个对象）" if removed else settings.status
    return removed


def _spawn_walker(collection, routes, cumulative, rng, index, settings, fps, meshes):
    route, length = _route_pick(routes, cumulative, rng)
    low, high = _speed_range(settings.path_ped_speed_min, settings.path_ped_speed_max)
    speed = low + float(rng.random()) * (high - low)
    scale_low, scale_high = _speed_range(settings.path_ped_scale_min, settings.path_ped_scale_max)
    scale = scale_low + float(rng.random()) * (scale_high - scale_low)
    phase = float(rng.random())
    reverse = bool(settings.path_ped_reverse) and bool(rng.random() < 0.5)
    lateral = (float(rng.random()) * 2.0 - 1.0) * float(settings.path_ped_lateral_spread)
    rate = speed / (fps * length)
    step_rate = 6.28318 * max(speed * 1.25, 1.0) / fps
    swing = 0.55 + float(rng.random()) * 0.15

    root = bpy.data.objects.new(f'CF_PathPed_{index:04d}', None)
    root.empty_display_type = 'CIRCLE'
    root.empty_display_size = 0.3
    root[PATH_PED_TAG] = True
    mark_object(root, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='path_pedestrians')
    root['cf_phase'] = phase
    root['cf_rate'] = rate
    root['cf_step'] = step_rate
    root['cf_phase_rad'] = phase * 6.28318
    root['cf_swing'] = swing
    collection.objects.link(root)

    constraint = root.constraints.new('FOLLOW_PATH')
    constraint.name = 'Follow Path'
    constraint.target = route
    constraint.use_fixed_location = True
    constraint.use_curve_follow = True
    constraint.forward_axis = 'TRACK_NEGATIVE_Y' if reverse else 'FORWARD_Y'
    constraint.up_axis = 'UP_Z'
    if reverse:
        expression = '1.0 - fmod(cf_phase + frame*cf_rate, 1.0)'
    else:
        expression = 'fmod(cf_phase + frame*cf_rate, 1.0)'
    _add_driver(
        root, 'constraints["Follow Path"].offset_factor',
        expression, ('cf_phase', 'cf_rate'),
    )

    rig = bpy.data.objects.new(f'CF_PathPed_Rig_{index:04d}', None)
    rig[PATH_PED_TAG] = True
    mark_object(rig, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='path_pedestrians')
    rig.location = (lateral, 0.0, 0.0)
    rig.scale = (scale, scale, scale)
    rig.empty_display_size = 0.1
    collection.objects.link(rig)
    rig.parent = root

    body = bpy.data.objects.new(
        f'CF_PathPed_Body_{index:04d}',
        bpy.data.meshes[meshes['bodies'][int(rng.integers(0, len(meshes['bodies'])))]],
    )
    body[PATH_PED_TAG] = True
    mark_object(body, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='path_pedestrians')
    collection.objects.link(body)
    body.parent = rig
    _add_driver(
        body, 'location',
        '0.016 - 0.016*cos(2*(frame*cf_step + cf_phase_rad))',
        ('cf_step', 'cf_phase_rad'), index=2, source=root,
    )

    for side, phase_shift in ((-1, '0.0'), (1, '3.14159')):
        leg = bpy.data.objects.new(
            f'CF_PathPed_Leg{"L" if side < 0 else "R"}_{index:04d}',
            bpy.data.meshes[meshes['leg']],
        )
        leg[PATH_PED_TAG] = True
        mark_object(leg, ROLE_POPULATION, source_module='city_forge.motion', stage='population', population_kind='path_pedestrians')
        leg.location = (side * 0.115, 0.0, 0.79)
        collection.objects.link(leg)
        leg.parent = rig
        _add_driver(
            leg, 'rotation_euler',
            f'sin(frame*cf_step + cf_phase_rad + {phase_shift})*cf_swing',
            ('cf_step', 'cf_phase_rad', 'cf_swing'), index=0, source=root,
        )
    return root


def add_path_pedestrians(context, settings):
    scene = context.scene
    count = int(settings.path_ped_count)
    if count <= 0:
        raise ValueError("路径行人数量必须大于 0")
    routes = [obj for obj in collect_routes(scene, settings) if obj.type == 'CURVE']
    if not routes:
        raise ValueError(
            "没有可用路线：请先“生成足迹建筑”提取道路中心线，"
            "或在“车辆与行人”面板指定包含曲线路径的路线集合"
        )
    _remove_tagged(PATH_PED_TAG)
    collection = _ensure_collection(PATH_PED_COLLECTION)
    meshes = _walker_meshes_lazy()
    lengths = np.asarray([_ensure_route_length(obj) for obj in routes], dtype=np.float64)
    cumulative = np.cumsum(lengths)
    seed = _resolve_seed(settings.path_ped_seed)
    rng = np.random.default_rng(seed)
    fps = max(float(scene.render.fps) / max(float(scene.render.fps_base), 0.001), 1.0)
    for index in range(count):
        _spawn_walker(collection, routes, cumulative, rng, index, settings, fps, meshes)
    direction = '双向' if settings.path_ped_reverse else '单向'
    settings.path_ped_info = (
        f"已添加路径行人 {count} 人，沿 {len(routes)} 条路线行走"
        f"（{direction}，种子 {seed}）"
    )
    settings.status = settings.path_ped_info
    update_stage(scene, 'population', path_pedestrians=int(count), path_ped_seed=int(seed))
    return count


def clear_path_pedestrians(context=None, settings=None):
    removed = _remove_tagged(PATH_PED_TAG)
    _prune_collection(PATH_PED_COLLECTION)
    _prune_motion_routes()
    if settings is not None:
        settings.path_ped_info = "尚未添加路径行人"
        settings.status = f"已清除路径行人（{removed} 个对象）" if removed else settings.status
    return removed
