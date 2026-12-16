import json
import math
import os
import re

import bpy
import numpy as np
from mathutils import Matrix
from .project import ROLE_POPULATION, mark_object, update_stage

COLLECTION = 'CSS_Population'
VEHICLE_OBJECT = 'CSS_Vehicles'
PEDESTRIAN_OBJECT = 'CSS_Pedestrians'

_ROAD_PATTERN = re.compile(
    r'(road|street|lane|asphalt|drive|parking|crosswalk|marking|highway|motorway|tarmac)',
    re.I,
)
_PED_PATTERN = re.compile(
    r'(sidewalk|footpath|pavement|plaza|path|crosswalk|grass|lawn|park|ground|terrain|plinth|yard)',
    re.I,
)
_PEOPLE_NAME = re.compile(
    r'^g-rp_|^photo-(?:man|woman|couple)'
    r'|(?:^|[ _#-])(?:man|woman|women|lady|girl|boy|child|person|people|human|character)(?:[ _#-]|$)',
    re.I,
)
_PEOPLE_DIR_KEYWORDS = ('人物', '角色', 'people', 'person', 'human', 'character', 'crowd')

_CAR_PAINTS = (
    ('CF_Car_Paint_0', (0.86, 0.86, 0.88, 1.0)),
    ('CF_Car_Paint_1', (0.045, 0.045, 0.055, 1.0)),
    ('CF_Car_Paint_2', (0.48, 0.50, 0.53, 1.0)),
    ('CF_Car_Paint_3', (0.52, 0.05, 0.05, 1.0)),
    ('CF_Car_Paint_4', (0.06, 0.16, 0.48, 1.0)),
    ('CF_Car_Paint_5', (0.82, 0.62, 0.08, 1.0)),
)
_SHIRTS = (
    ('CF_Ped_Shirt_0', (0.58, 0.09, 0.09, 1.0)),
    ('CF_Ped_Shirt_1', (0.08, 0.19, 0.5, 1.0)),
    ('CF_Ped_Shirt_2', (0.13, 0.38, 0.16, 1.0)),
    ('CF_Ped_Shirt_3', (0.75, 0.62, 0.12, 1.0)),
    ('CF_Ped_Shirt_4', (0.82, 0.82, 0.84, 1.0)),
    ('CF_Ped_Shirt_5', (0.32, 0.12, 0.36, 1.0)),
)


def _basic_material(name, rgba, roughness=0.7, metallic=0.0):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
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


def _vehicle_materials():
    materials = []
    for name, color in _CAR_PAINTS:
        materials.append(_basic_material(name, color, roughness=0.35, metallic=0.6))
    materials.append(_basic_material('CF_Car_Glass', (0.04, 0.06, 0.08, 1.0), roughness=0.15, metallic=0.3))
    materials.append(_basic_material('CF_Car_Wheel', (0.025, 0.025, 0.028, 1.0), roughness=0.9))
    return materials


def _pedestrian_materials():
    materials = []
    for name, color in _SHIRTS:
        materials.append(_basic_material(name, color, roughness=0.85))
    materials.append(_basic_material('CF_Ped_Pants', (0.10, 0.11, 0.15, 1.0), roughness=0.9))
    materials.append(_basic_material('CF_Ped_Skin', (0.72, 0.52, 0.40, 1.0), roughness=0.75))
    return materials


class _Accumulator:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.mats = []

    def box(self, origin, axes, x0, x1, y0, y1, z0, z1, material_index):
        ox, oy, oz = origin
        ax, ay, az = axes
        base = len(self.verts)
        for xb, yb, zb in (
            (x0, y0, z0), (x0, y0, z1), (x0, y1, z0), (x0, y1, z1),
            (x1, y0, z0), (x1, y0, z1), (x1, y1, z0), (x1, y1, z1),
        ):
            self.verts.append((
                ox + ax[0] * xb + ay[0] * yb + az[0] * zb,
                oy + ax[1] * xb + ay[1] * yb + az[1] * zb,
                oz + ax[2] * xb + ay[2] * yb + az[2] * zb,
            ))
        for face in (
            (0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1),
            (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5),
        ):
            self.faces.append(tuple(base + index for index in face))
            self.mats.append(material_index)


def _source_objects(context, settings):
    from .conform import BAKE_OBJECT, _city_objects
    baked = bpy.data.objects.get(BAKE_OBJECT)
    if baked is not None and baked.type == 'MESH' and len(baked.data.polygons):
        return [baked]
    target = getattr(settings, 'target_object', None)
    cities = _city_objects(context, settings)
    if cities:
        return cities
    if target is not None and target.name in bpy.data.objects and target.type == 'MESH':
        return [target]
    if cities:
        return cities
    fallback = []
    for obj in context.scene.objects:
        if obj.type != 'MESH' or obj.get('cf_terrain') or obj.get('cf_population'):
            continue
        if len(obj.data.polygons) == 0:
            continue
        fallback.append(obj)
    return fallback


def _collect_triangles(context, settings, pattern):
    from .conform import _material_category
    objects = _source_objects(context, settings)
    if not objects:
        raise ValueError("未找到城市对象：请先生成 CityGen / ICity 城市，建议烘焙后再添加")
    depsgraph = context.evaluated_depsgraph_get()
    triangles = []
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = None
        try:
            mesh = evaluated.to_mesh()
            if mesh is None or len(mesh.vertices) == 0 or len(mesh.polygons) == 0:
                continue
            matrix = np.array(evaluated.matrix_world, dtype=np.float64)
            raw = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
            mesh.vertices.foreach_get('co', raw)
            world = raw.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
            names = [material.name if material is not None else '' for material in mesh.materials]
            keep = [index for index, name in enumerate(names) if name and pattern.search(name)]
            if not keep:
                keep = [
                    index for index, name in enumerate(names)
                    if name and _material_category(name) == 'ground'
                ]
            if not keep:
                continue
            poly_count = len(mesh.polygons)
            material_index = np.empty(poly_count, dtype=np.int64)
            mesh.polygons.foreach_get('material_index', material_index)
            loop_total = np.empty(poly_count, dtype=np.int64)
            mesh.polygons.foreach_get('loop_total', loop_total)
            loop_start = np.empty(poly_count, dtype=np.int64)
            mesh.polygons.foreach_get('loop_start', loop_start)
            loops = np.empty(len(mesh.loops), dtype=np.int64)
            mesh.loops.foreach_get('vertex_index', loops)
            mask = np.isin(material_index, keep) & (loop_total >= 3)
            for poly_index in np.nonzero(mask)[0]:
                start = int(loop_start[poly_index])
                total = int(loop_total[poly_index])
                ids = loops[start:start + total]
                v0 = world[ids[0]]
                for k in range(1, total - 1):
                    triangles.append((v0, world[ids[k]], world[ids[k + 1]]))
        except Exception as exc:
            print(f'[CityForge] 采样 {obj.name} 失败: {exc}')
        finally:
            if mesh is not None:
                evaluated.to_mesh_clear()
    if not triangles:
        return None
    return np.asarray(triangles, dtype=np.float64)


def _sample_surfaces(triangles, count, rng, min_normal_z):
    v0 = triangles[:, 0]
    v1 = triangles[:, 1]
    v2 = triangles[:, 2]
    normals = np.cross(v1 - v0, v2 - v0)
    lengths = np.linalg.norm(normals, axis=1)
    valid = lengths > 1e-6
    normals[valid] /= lengths[valid, None]
    areas = lengths * 0.5
    valid &= (normals[:, 2] >= min_normal_z) & (areas > 0.5)
    if not valid.any():
        raise ValueError("未找到足够平缓的道路 / 地面表面，请检查城市材质或坡度")
    candidates = np.nonzero(valid)[0]
    weights = areas[candidates]
    weights /= weights.sum()
    picks = rng.choice(candidates, size=count, p=weights)
    edge = np.stack((v1[picks] - v0[picks], v2[picks] - v1[picks], v0[picks] - v2[picks]), axis=1)
    r1 = np.sqrt(rng.random(count))
    r2 = rng.random(count)
    positions = (
        (1.0 - r1)[:, None] * v0[picks]
        + (r1 * (1.0 - r2))[:, None] * v1[picks]
        + (r1 * r2)[:, None] * v2[picks]
    )
    return positions, normals[picks], edge


def _add_car(accumulator, position, normal, edge, rng):
    up = np.array(normal, dtype=np.float64)
    if up[2] < 0:
        up = -up
    forward = edge[int(rng.randint(0, 3))]
    flat = forward - up * float(np.dot(forward, up))
    if np.linalg.norm(flat) < 1e-6:
        flat = np.cross(up, (0.0, 1.0, 0.0))
    flat /= max(np.linalg.norm(flat), 1e-9)
    right = np.cross(flat, up)
    right /= max(np.linalg.norm(right), 1e-9)
    scale = 0.9 + float(rng.random()) * 0.25
    length = 4.4 * scale
    width = 1.8 * scale
    wheel_z = 0.34 * scale
    body_z = 0.42 * scale
    cabin_z = 1.04 * scale
    cabin_top = 1.5 * scale
    origin = tuple(position + up * 0.03)
    axes = (tuple(right), tuple(flat), tuple(up))
    paint = int(rng.randint(0, len(_CAR_PAINTS)))
    accumulator.box(origin, axes, -width / 2, width / 2, -length / 2, length / 2, body_z, cabin_z, paint)
    accumulator.box(origin, axes, -width / 2 + 0.12, width / 2 - 0.12,
                    1.15 - length / 2, length / 2 - 0.75, cabin_z, cabin_top, len(_CAR_PAINTS))
    for wheel_x0, wheel_x1 in ((-width / 2 - 0.02, -width / 2 + 0.22), (width / 2 - 0.22, width / 2 + 0.02)):
        for wheel_y in (-length / 2 + 0.85, length / 2 - 0.85):
            accumulator.box(origin, axes, wheel_x0, wheel_x1,
                            wheel_y - 0.33 * scale, wheel_y + 0.33 * scale, 0.0, body_z,
                            len(_CAR_PAINTS) + 1)


def _add_pedestrian(accumulator, position, edge, rng):
    up = np.array((0.0, 0.0, 1.0))
    lengths = np.linalg.norm(edge, axis=1)
    forward = edge[int(np.argmax(lengths))]
    flat = np.array((forward[0], forward[1], 0.0))
    if np.linalg.norm(flat) < 1e-6:
        flat = np.array((0.0, 1.0, 0.0))
    flat /= np.linalg.norm(flat)
    right = np.cross(flat, up)
    scale = 0.9 + float(rng.random()) * 0.22
    shirt = int(rng.randint(0, len(_SHIRTS)))
    pants_index = len(_SHIRTS)
    skin_index = len(_SHIRTS) + 1
    origin = tuple(np.array((position[0], position[1], position[2] + 0.02)))
    axes = (tuple(right), tuple(flat), tuple(up))
    accumulator.box(origin, axes, -0.15 * scale, -0.02 * scale, -0.09 * scale, 0.09 * scale, 0.0, 0.78 * scale, pants_index)
    accumulator.box(origin, axes, 0.02 * scale, 0.15 * scale, -0.09 * scale, 0.09 * scale, 0.0, 0.78 * scale, pants_index)
    accumulator.box(origin, axes, -0.24 * scale, 0.24 * scale, -0.13 * scale, 0.13 * scale, 0.78 * scale, 1.42 * scale, shirt)
    accumulator.box(origin, axes, -0.34 * scale, -0.24 * scale, -0.06 * scale, 0.06 * scale, 0.86 * scale, 1.34 * scale, shirt)
    accumulator.box(origin, axes, 0.24 * scale, 0.34 * scale, -0.06 * scale, 0.06 * scale, 0.86 * scale, 1.34 * scale, shirt)
    accumulator.box(origin, axes, -0.11 * scale, 0.11 * scale, -0.11 * scale, 0.11 * scale, 1.42 * scale, 1.68 * scale, skin_index)


def _ensure_collection():
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
    scene = bpy.context.scene
    if collection.name not in scene.collection.children:
        scene.collection.children.link(collection)
    return collection


def _remove_named(name):
    obj = bpy.data.objects.get(name)
    if obj is not None:
        mesh = obj.data if obj.type == 'MESH' else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _remove_tagged(tag):
    for obj in list(bpy.data.objects):
        if obj.get('cf_population') != tag:
            continue
        mesh = obj.data if obj.type == 'MESH' else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _guess_people_dir():
    try:
        libraries = bpy.context.preferences.filepaths.asset_libraries
    except Exception:
        return ''
    for library in libraries:
        try:
            root = bpy.path.abspath(library.path)
        except Exception:
            continue
        if not root or not os.path.isdir(root):
            continue
        for base, dirs, files in os.walk(root):
            depth = 0 if base == root else os.path.relpath(base, root).count(os.sep) + 1
            if depth >= 2:
                dirs[:] = []
            name = os.path.basename(base).lower()
            if any(key in name for key in _PEOPLE_DIR_KEYWORDS):
                if any(item.lower().endswith('.blend') for item in files):
                    return base
                for sub in dirs:
                    try:
                        sub_files = os.listdir(os.path.join(base, sub))
                    except OSError:
                        continue
                    if any(item.lower().endswith('.blend') for item in sub_files):
                        return os.path.join(base, sub)
    return ''


def _scan_people_files(settings, directory):
    key = os.path.normcase(os.path.abspath(directory))
    cached = _cached_people_files(settings, key)
    if cached is not None:
        return cached
    found = {}
    print('[CityForge] 扫描人物资产目录:', directory)
    for base, dirs, names in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d != '__pycache__')
        for name in sorted(names):
            if not name.lower().endswith('.blend'):
                continue
            path = os.path.join(base, name)
            try:
                with bpy.data.libraries.load(path, link=False) as (src, _dst):
                    hits = [item for item in src.objects if item and _PEOPLE_NAME.search(item)]
            except Exception as exc:
                print('[CityForge] 读取人物资产失败:', path, exc)
                continue
            if hits:
                found[path] = hits
    settings.pedestrian_asset_cache = json.dumps({'dir': key, 'files': found}, ensure_ascii=False)
    return found


def _cached_people_files(settings, key):
    try:
        data = json.loads(settings.pedestrian_asset_cache or '{}')
    except ValueError:
        data = {}
    if isinstance(data, dict) and data.get('dir') == key and isinstance(data.get('files'), dict):
        return data['files']
    return None


def _iter_people_blends(directory):
    for base, dirs, names in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d != '__pycache__')
        for name in sorted(names):
            if name.lower().endswith('.blend'):
                yield os.path.join(base, name)


def _apply_people_scan_result(settings, files):
    total = sum(len(names) for names in files.values())
    if total:
        settings.pedestrian_asset_info = (
            f"发现 {total} 个候选人形对象（{len(files)} 个 .blend）；平面贴图人物将在添加时自动排除"
        )
    else:
        settings.pedestrian_asset_info = "未发现人形对象，请检查目录内容"
    print('[CityForge]', settings.pedestrian_asset_info)
    return files


def scan_people_assets_steps(settings, directory=None):
    """Generator version used by the UI task runner; yields scan progress."""
    directory = directory or settings.pedestrian_asset_dir or _guess_people_dir()
    if not directory:
        raise ValueError("未找到人物资产目录：请在面板中指定包含人物 .blend 的文件夹")
    directory = bpy.path.abspath(directory)
    if not os.path.isdir(directory):
        raise ValueError(f"人物资产目录不存在：{directory}")
    settings.pedestrian_asset_dir = directory
    key = os.path.normcase(os.path.abspath(directory))
    cached = _cached_people_files(settings, key)
    if cached is not None:
        yield (0.5, f"人物资产扫描：使用缓存（{len(cached)} 个 .blend）")
        return _apply_people_scan_result(settings, cached)
    paths = list(_iter_people_blends(directory))
    total = len(paths)
    found = {}
    yield (0.0, f"扫描人物资产 0/{total}…")
    for index, path in enumerate(paths, 1):
        try:
            with bpy.data.libraries.load(path, link=False) as (src, _dst):
                hits = [item for item in src.objects if item and _PEOPLE_NAME.search(item)]
        except Exception as exc:
            print('[CityForge] 读取人物资产失败:', path, exc)
            hits = []
        if hits:
            found[path] = hits
        if index % 3 == 0 or index == total:
            yield (
                index / max(1, total),
                f"扫描人物资产 {index}/{total}：{os.path.basename(path)}",
            )
    settings.pedestrian_asset_cache = json.dumps({'dir': key, 'files': found}, ensure_ascii=False)
    return _apply_people_scan_result(settings, found)


def scan_people_assets(settings, directory=None):
    directory = directory or settings.pedestrian_asset_dir or _guess_people_dir()
    if not directory:
        raise ValueError("未找到人物资产目录：请在面板中指定包含人物 .blend 的文件夹")
    directory = bpy.path.abspath(directory)
    if not os.path.isdir(directory):
        raise ValueError(f"人物资产目录不存在：{directory}")
    settings.pedestrian_asset_dir = directory
    files = _scan_people_files(settings, directory)
    return _apply_people_scan_result(settings, files)


def _append_objects(path, names):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        wanted = [name for name in names if name in src.objects]
        dst.objects = wanted
    return [obj for obj in dst.objects if obj is not None]


def _link_temp(obj):
    scene = bpy.context.scene
    if scene is not None and obj.name not in scene.collection.objects:
        scene.collection.objects.link(obj)


def _prepare_prototype(obj):
    if obj.type != 'MESH' or obj.data is None:
        return None
    mesh = obj.data
    total = len(mesh.vertices)
    if total < 150:
        return None
    matrix = obj.matrix_world.copy()
    raw = np.empty(total * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', raw)
    world = raw.reshape(-1, 3) @ np.array(matrix.to_3x3(), dtype=np.float64).T
    world += np.array(matrix.translation, dtype=np.float64)
    low = world.min(axis=0)
    high = world.max(axis=0)
    extent = high - low
    height = float(extent[2])
    depth = float(min(extent[0], extent[1]))
    if not (1.2 <= height <= 2.2) or depth < max(0.12, height * 0.06):
        return None
    mesh.transform(matrix)
    mesh.transform(Matrix.Translation((
        -float(low[0] + high[0]) * 0.5,
        -float(low[1] + high[1]) * 0.5,
        -float(low[2]),
    )))
    mesh.update()
    obj.matrix_world = Matrix.Identity(4)
    return obj


def _load_prototypes(settings, rng, limit=8):
    directory = settings.pedestrian_asset_dir or _guess_people_dir()
    if not directory:
        raise ValueError("请先在面板设置人物资产目录（包含人物 .blend 的文件夹）")
    directory = bpy.path.abspath(directory)
    if not os.path.isdir(directory):
        raise ValueError(f"人物资产目录不存在：{directory}")
    settings.pedestrian_asset_dir = directory
    files = _scan_people_files(settings, directory)
    entries = [(path, name) for path, names in files.items() for name in names]
    if not entries:
        raise ValueError("人物资产目录中未发现人形对象，请检查目录或重新扫描")
    rng.shuffle(entries)
    grouped = {}
    for path, name in entries:
        grouped.setdefault(path, []).append(name)
    prototypes = []
    for path, names in grouped.items():
        appended = _append_objects(path, names[:16])
        for obj in appended:
            _link_temp(obj)
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
        for obj in appended:
            prototype = _prepare_prototype(obj)
            if prototype is not None:
                prototypes.append(prototype)
            else:
                mesh = obj.data if obj.type == 'MESH' else None
                bpy.data.objects.remove(obj, do_unlink=True)
                if mesh is not None and mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
        if len(prototypes) >= limit:
            break
    for prototype in prototypes[limit:]:
        mesh = prototype.data
        bpy.data.objects.remove(prototype, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    del prototypes[limit:]
    if not prototypes:
        raise ValueError("未找到可用的 3D 人物（平面贴图人物已排除），请更换资产目录")
    return prototypes


def _add_asset_pedestrians(settings, count, rng, positions):
    prototypes = _load_prototypes(settings, rng)
    try:
        _remove_tagged('pedestrians')
        collection = _ensure_collection()
        root = bpy.data.objects.new(PEDESTRIAN_OBJECT, None)
        root.empty_display_type = 'CIRCLE'
        root.empty_display_size = 1.0
        root['cf_population'] = 'pedestrians'
        root['cf_count'] = int(count)
        root['cf_source'] = 'ASSET'
        mark_object(root, ROLE_POPULATION, source_module='city_forge.population', stage='population', population_kind='pedestrians')
        collection.objects.link(root)
        meshes = [prototype.data for prototype in prototypes]
        for index in range(count):
            obj = bpy.data.objects.new(f'CSS_Pedestrian_{index:04d}', meshes[int(rng.randint(0, len(meshes)))])
            collection.objects.link(obj)
            angle = float(rng.random()) * math.pi * 2.0
            scale = 0.92 + float(rng.random()) * 0.16
            x, y, z = positions[index]
            obj.matrix_world = (
                Matrix.Translation((float(x), float(y), float(z) + 0.02))
                @ Matrix.Rotation(angle, 4, 'Z')
                @ Matrix.Diagonal((scale, scale, scale, 1.0))
            )
            obj.parent = root
            obj['cf_population'] = 'pedestrians'
        return root, len(meshes)
    finally:
        for prototype in prototypes:
            mesh = prototype.data
            bpy.data.objects.remove(prototype, do_unlink=True)
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)


def _build_object(name, accumulator, materials, count, tag):
    if accumulator is None or not accumulator.faces:
        return None
    _remove_named(name)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(accumulator.verts, [], accumulator.faces)
    mesh.validate()
    mesh.update()
    for material in materials:
        mesh.materials.append(material)
    try:
        mesh.polygons.foreach_set('material_index', np.asarray(accumulator.mats, dtype=np.int32))
    except Exception:
        for polygon, material_index in zip(mesh.polygons, accumulator.mats):
            polygon.material_index = int(material_index)
    mesh.update()
    collection = _ensure_collection()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj['cf_population'] = tag
    obj['cf_count'] = int(count)
    mark_object(obj, ROLE_POPULATION, source_module='city_forge.population', stage='population', population_kind=tag)
    return obj


def _refresh_info(settings):
    parts = []
    vehicles = bpy.data.objects.get(VEHICLE_OBJECT)
    pedestrians = bpy.data.objects.get(PEDESTRIAN_OBJECT)
    if vehicles is not None:
        parts.append(f"车辆 {int(vehicles.get('cf_count', 0))}")
    if pedestrians is not None:
        parts.append(f"行人 {int(pedestrians.get('cf_count', 0))}")
    settings.population_info = "，".join(parts) if parts else "尚未添加"


def clear_population(context, settings):
    _remove_tagged('vehicles')
    _remove_tagged('pedestrians')
    _remove_named(VEHICLE_OBJECT)
    _remove_named(PEDESTRIAN_OBJECT)
    settings.population_info = "尚未添加"
    settings.status = "已清除车辆与行人"
    print('[CityForge]', settings.status)


def _run_steps(steps):
    try:
        while True:
            next(steps)
    except StopIteration as stop:
        return stop.value


def add_vehicles_steps(context, settings):
    from .conform import configure_categories
    configure_categories(settings)
    count = int(settings.vehicle_count)
    if count <= 0:
        raise ValueError("车辆数量为 0")
    seed = int(settings.population_seed) or int(np.random.randint(1, 999999))
    rng = np.random.RandomState(seed)
    yield (0.05, "车辆：采样道路表面…")
    triangles = _collect_triangles(context, settings, _ROAD_PATTERN)
    if triangles is None:
        raise ValueError("未找到道路材质的面，请先生成城市并确认道路可见")
    positions, normals, edges = _sample_surfaces(triangles, count, rng, 0.6)
    yield (0.15, f"车辆：生成 {count} 辆车…")
    accumulator = _Accumulator()
    step = max(1, count // 20)
    for index in range(count):
        _add_car(accumulator, positions[index], normals[index], edges[index], rng)
        if index % step == 0:
            yield (0.15 + 0.7 * index / count, f"车辆：生成车体 {index}/{count}…")
    yield (0.9, "车辆：写入网格与材质…")
    obj = _build_object(VEHICLE_OBJECT, accumulator, _vehicle_materials(), count, 'vehicles')
    _refresh_info(settings)
    settings.status = f"已添加车辆 {count} 辆（种子 {seed}）" if obj is not None else "车辆生成失败"
    mark_object(obj, ROLE_POPULATION, source_module='city_forge.population', stage='population', population_kind='vehicles')
    if obj is not None:
        update_stage(context.scene, 'population', vehicles=int(count), seed=int(seed))
    print('[CityForge]', settings.status)
    return obj


def add_vehicles(context, settings):
    return _run_steps(add_vehicles_steps(context, settings))


def add_pedestrians_steps(context, settings):
    from .conform import configure_categories
    configure_categories(settings)
    count = int(settings.pedestrian_count)
    if count <= 0:
        raise ValueError("行人数量为 0")
    seed = int(settings.population_seed) or int(np.random.randint(1, 999999))
    rng = np.random.RandomState(seed)
    yield (0.05, "行人：采样人行道 / 广场 / 公园表面…")
    triangles = _collect_triangles(context, settings, _PED_PATTERN)
    if triangles is None:
        raise ValueError("未找到人行道 / 地面材质的面，请先生成城市并确认道路可见")
    positions, _normals, edges = _sample_surfaces(triangles, count, rng, 0.5)
    if getattr(settings, 'pedestrian_source', 'PROCEDURAL') == 'ASSET':
        yield (0.25, f"行人：加载人物资产并摆放 {count} 人…")
        obj, kinds = _add_asset_pedestrians(settings, count, rng, positions)
        _refresh_info(settings)
        settings.status = (
            f"已添加资产库行人 {count} 人（{kinds} 种人物，种子 {seed}）"
            if obj is not None else "资产库行人生成失败"
        )
        mark_object(obj, ROLE_POPULATION, source_module='city_forge.population', stage='population', population_kind='pedestrians')
        if obj is not None:
            update_stage(context.scene, 'population', pedestrians=int(count), seed=int(seed))
        print('[CityForge]', settings.status)
        return obj
    yield (0.15, f"行人：生成 {count} 个行人…")
    _remove_tagged('pedestrians')
    accumulator = _Accumulator()
    step = max(1, count // 20)
    for index in range(count):
        _add_pedestrian(accumulator, positions[index], edges[index], rng)
        if index % step == 0:
            yield (0.15 + 0.7 * index / count, f"行人：生成人偶 {index}/{count}…")
    yield (0.9, "行人：写入网格与材质…")
    obj = _build_object(PEDESTRIAN_OBJECT, accumulator, _pedestrian_materials(), count, 'pedestrians')
    _refresh_info(settings)
    settings.status = f"已添加行人 {count} 人（种子 {seed}）" if obj is not None else "行人生成失败"
    mark_object(obj, ROLE_POPULATION, source_module='city_forge.population', stage='population', population_kind='pedestrians')
    if obj is not None:
        update_stage(context.scene, 'population', pedestrians=int(count), seed=int(seed))
    print('[CityForge]', settings.status)
    return obj


def add_pedestrians(context, settings):
    return _run_steps(add_pedestrians_steps(context, settings))
