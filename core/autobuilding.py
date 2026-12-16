"""Auto-Building 几何节点楼型库：把本机 Auto-Building 资产套用到足迹建筑。

资产库不随 CityForge 打包，而是以链接方式引用本机已安装 Auto-Building 插件的
``Auto-Building_1.1.4_Presets_Full.blend``：按足迹包围盒和楼高缩放预设对象，
保留其 ``GN_Auto-Building`` 几何节点修改器（窗、门、屋顶、装饰等实时细节）。
生成对象带 ``cf_plan_layout`` 标记，可继续烘焙、分布车辆行人或导出 GLB。
"""

import json
import os

import addon_utils
import bpy
import numpy as np

from . import plan_layout

TAG = 'cf_autobuilding'
ASSET_FILENAME = 'Auto-Building_1.1.4_Presets_Full.blend'
_LEGACY_NAMES_CACHE = {}
_TEMPLATE_CACHE = {}

_MEDIEVAL = [f'中世纪房屋House_Medieval_{letter}' for letter in 'ABCDEFGHIJKL']
_VENICE = (
    [f'威尼斯房屋Venice House {letter}' for letter in 'ABCDEFGH']
    + [f'威尼斯宫Venice Palace {letter}' for letter in 'ABCD']
)
_TATOOINE = [f'塔图因房屋Tatooine_House_{letter}' for letter in 'ABCDEFGHIJK']
_WASTELAND = (
    [f'荒地房屋House_Wasteland_{letter}' for letter in 'ABCDEFGHIJ']
    + ['荒地塔房屋House_Wasteland_Tower']
)
_SCIFI = [f'科幻Sci-Fi_{letter}' for letter in 'ABCD']
_CASTLE = [f'城堡Castle_{letter}' for letter in 'ABCDEFGHIJK']
_OLD = [f'旧房子HouseOld_{letter}' for letter in 'ABC']
_JAPANESE = [f'老日式房屋House_OldJapanese_{letter}' for letter in 'ABC']
_NEOCLASSICAL = ['新古典主义建筑Building_NeoClassical']
_SKYSCRAPER = ['摩天大楼Skyscrapper']
_HAUNTED = ['幽灵公馆HauntedMansion']
_ASIAN = ['亚洲区块Asian Block']
_STYLIZED = ['风格化房屋 Stylized House']

CATEGORY_PRESETS = {
    'MEDIEVAL': _MEDIEVAL,
    'VENICE': _VENICE,
    'TATOOINE': _TATOOINE,
    'WASTELAND': _WASTELAND,
    'SCIFI': _SCIFI,
    'CASTLE': _CASTLE,
    'OLD': _OLD,
    'JAPANESE': _JAPANESE,
    'NEOCLASSICAL': _NEOCLASSICAL,
    'SKYSCRAPER': _SKYSCRAPER,
    'HAUNTED': _HAUNTED,
    'ASIAN': _ASIAN,
    'STYLIZED': _STYLIZED,
}

CATEGORY_LABELS = {
    'MIXED': '自动混搭',
    'MEDIEVAL': '中世纪房屋',
    'VENICE': '威尼斯',
    'TATOOINE': '塔图因',
    'WASTELAND': '荒地',
    'SCIFI': '科幻',
    'CASTLE': '城堡',
    'OLD': '旧房子',
    'JAPANESE': '老日式',
    'NEOCLASSICAL': '新古典主义',
    'SKYSCRAPER': '摩天大楼',
    'HAUNTED': '幽灵公馆',
    'ASIAN': '亚洲区块',
    'STYLIZED': '风格化房屋',
}

_MIXED_RESIDENTIAL = (
    _MEDIEVAL
    + [f'威尼斯房屋Venice House {letter}' for letter in 'ABCDEFGH']
    + _TATOOINE
    + _WASTELAND
    + _OLD
    + _JAPANESE
    + _STYLIZED
    + _NEOCLASSICAL
)
_MIXED_TALL = (
    _SKYSCRAPER
    + ['威尼斯宫Venice Palace B', '威尼斯宫Venice Palace C', '威尼斯宫Venice Palace A']
    + ['科幻Sci-Fi_D', '科幻Sci-Fi_C', '科幻Sci-Fi_A']
    + _NEOCLASSICAL
)
_ALL_PRESETS = []
for _names in CATEGORY_PRESETS.values():
    for _name in _names:
        if _name not in _ALL_PRESETS:
            _ALL_PRESETS.append(_name)


def find_asset_path(settings=None):
    custom = (getattr(settings, 'ab_asset_path', '') or '').strip() if settings is not None else ''
    if custom:
        path = bpy.path.abspath(custom)
        if os.path.isfile(path):
            return path
        raise ValueError(f"Auto-Building 资产文件不存在：{path}")
    candidates = []
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    addons_dir = os.path.dirname(here)
    candidates.append(os.path.join(addons_dir, 'autobuilding', 'assets', ASSET_FILENAME))
    try:
        for module in addon_utils.modules():
            name = getattr(module, '__name__', '').lower()
            file_path = getattr(module, '__file__', None)
            if not file_path:
                continue
            if 'autobuilding' in name or 'auto_building' in name or 'auto-building' in name:
                folder = os.path.dirname(file_path)
                candidates.append(os.path.join(folder, 'assets', ASSET_FILENAME))
                assets_dir = os.path.join(folder, 'assets')
                if os.path.isdir(assets_dir):
                    for entry in sorted(os.listdir(assets_dir)):
                        if entry.lower().endswith('.blend'):
                            candidates.append(os.path.join(assets_dir, entry))
    except Exception:
        pass
    try:
        for base in bpy.utils.script_paths():
            candidates.append(os.path.join(base, 'addons', 'autobuilding', 'assets', ASSET_FILENAME))
    except Exception:
        pass
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    raise ValueError(
        "未找到 Auto-Building 资产库（Auto-Building_1.1.4_Presets_Full.blend）。"
        "请安装 / 启用 Auto-Building 插件，或在面板中填写其 assets 下的 .blend 路径"
    )


def _library_object_names(asset_path):
    key = os.path.normcase(os.path.abspath(asset_path))
    cached = _LEGACY_NAMES_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        with bpy.data.libraries.load(asset_path, link=False) as (source, _target):
            names = set(source.objects)
    except Exception as exc:
        raise ValueError(f"无法读取 Auto-Building 资产库：{exc}") from exc
    _LEGACY_NAMES_CACHE[key] = names
    return names


def _category_pool(category, height, available):
    if category == 'MIXED':
        base = _MIXED_TALL if float(height) >= 30.0 else _MIXED_RESIDENTIAL
    else:
        base = CATEGORY_PRESETS.get(category, [])
    pool = [name for name in base if name in available]
    if not pool:
        pool = [name for name in _ALL_PRESETS if name in available]
    return pool


def _link_preset(asset_path, preset_name):
    key = (os.path.normcase(os.path.abspath(asset_path)), preset_name)
    cached = _TEMPLATE_CACHE.get(key)
    if cached is not None and cached.name in bpy.data.objects:
        return cached
    existing = bpy.data.objects.get(preset_name)
    if existing is not None and existing.library is not None:
        try:
            same = os.path.normcase(bpy.path.abspath(existing.library.filepath)) == key[0]
        except Exception:
            same = False
        if same and existing.type == 'MESH':
            _TEMPLATE_CACHE[key] = existing
            return existing
    try:
        with bpy.data.libraries.load(asset_path, link=True) as (source, target):
            if preset_name not in source.objects:
                return None
            target.objects = [preset_name]
    except Exception as exc:
        raise RuntimeError(f"加载 Auto-Building 楼型失败：{preset_name}（{exc}）") from exc
    template = target.objects[0] if target.objects else None
    if template is not None:
        _TEMPLATE_CACHE[key] = template
    return template


def _mesh_bounds(mesh):
    raw = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', raw)
    coords = raw.reshape(-1, 3)
    return coords.min(axis=0), coords.max(axis=0)


_MODIFIER_CASTS = {
    'NodeSocketBool': bool,
    'NodeSocketInt': int,
    'NodeSocketFloat': float,
    'NodeSocketString': str,
}


def _normalize_modifier_inputs(obj):
    """修复同资产第二次链接加载时布尔输入被存成 int 的类型不匹配。"""
    for modifier in obj.modifiers:
        if modifier.type != 'NODES' or modifier.node_group is None:
            continue
        properties = getattr(modifier, 'properties', None)
        inputs = getattr(properties, 'inputs', None)
        for item in modifier.node_group.interface.items_tree:
            if getattr(item, 'in_out', '') != 'INPUT':
                continue
            cast = _MODIFIER_CASTS.get(item.socket_type)
            if cast is None:
                continue
            socket = None
            if inputs is not None and hasattr(inputs, item.identifier):
                socket = getattr(inputs, item.identifier)
                value = getattr(socket, 'value', None)
            else:
                try:
                    value = modifier.get(item.identifier)
                except TypeError:
                    try:
                        value = modifier[item.identifier]
                    except (KeyError, TypeError):
                        value = None
            if value is None or type(value) is cast:
                continue
            if socket is not None:
                socket.value = cast(value)
            else:
                modifier[item.identifier] = cast(value)


def _footprint_polygon(record):
    try:
        points = np.asarray(record.get('poly', []), dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 3:
        return None
    if not np.isfinite(points).all():
        return None
    x = points[:, 0]
    y = points[:, 1]
    area = 0.5 * float(np.sum(x * np.roll(y, -1) - y * np.roll(x, -1)))
    if abs(area) < 1.0:
        return None
    return points if area > 0.0 else points[::-1]


def _footprint_mesh(template_mesh, points, index):
    min_corner, max_corner = _mesh_bounds(template_mesh)
    center_x = float((points[:, 0].min() + points[:, 0].max()) * 0.5)
    center_y = float((points[:, 1].min() + points[:, 1].max()) * 0.5)
    bottom = float(min_corner[2])
    top = float(max_corner[2])
    count = len(points)
    vertices = [
        (float(x) - center_x, float(y) - center_y, bottom)
        for x, y in points
    ]
    vertices.extend(
        (float(x) - center_x, float(y) - center_y, top)
        for x, y in points
    )
    faces = [tuple(range(count - 1, -1, -1)), tuple(range(count, count * 2))]
    for index in range(count):
        next_index = (index + 1) % count
        faces.append((
            index, next_index, count + next_index, count + index,
        ))
    mesh = bpy.data.meshes.new(f'CF_AB_Footprint_Mesh_{index:03d}')
    mesh.from_pydata(vertices, [], faces)
    for material in template_mesh.materials:
        mesh.materials.append(material)
    material_names = [
        material.name if material is not None else ''
        for material in mesh.materials
    ]
    wall_index = next(
        (slot for slot, name in enumerate(material_names) if name == 'ID_WallA'),
        next((slot for slot, name in enumerate(material_names) if 'WallA' in name), 0),
    )
    roof_index = next(
        (slot for slot, name in enumerate(material_names) if name == 'ID_RoofFlat'),
        wall_index,
    )
    material_indices = np.full(len(faces), wall_index, dtype=np.int32)
    material_indices[1] = roof_index
    mesh.polygons.foreach_set('material_index', material_indices)
    mesh.uv_layers.new(name='UVMap')
    if template_mesh.attributes.get('crease_edge') is not None:
        mesh.attributes.new('crease_edge', 'FLOAT', 'EDGE')
    mesh.validate()
    mesh.update()
    return mesh


def _instantiate(
    scene, collection, template, preset_name, record, asset_path, index,
    shape_mode='FOLLOW',
):
    if template.type != 'MESH' or template.data is None or not template.data.vertices:
        return None
    min_corner, max_corner = _mesh_bounds(template.data)
    size = max_corner - min_corner
    if size[0] <= 1e-4 or size[1] <= 1e-4 or size[2] <= 1e-4:
        return None
    target_w = max(float(record['max_x']) - float(record['min_x']), 1.0)
    target_d = max(float(record['max_y']) - float(record['min_y']), 1.0)
    target_h = max(float(record['height']), 0.5)
    scale_x = target_w / float(size[0])
    scale_y = target_d / float(size[1])
    scale_z = target_h / float(size[2])
    points = _footprint_polygon(record) if shape_mode == 'FOLLOW' else None

    obj = template.copy()
    _normalize_modifier_inputs(obj)
    obj.name = f"CF_AB_{index:03d}_{preset_name}"[:60]
    obj.hide_viewport = False
    obj.hide_render = False
    obj.parent = None
    obj.rotation_euler = (0.0, 0.0, 0.0)
    if points is not None:
        obj.data = _footprint_mesh(template.data, points, index)
        obj.scale = (1.0, 1.0, scale_z)
        obj.location = (
            float((points[:, 0].min() + points[:, 0].max()) * 0.5),
            float((points[:, 1].min() + points[:, 1].max()) * 0.5),
            float(record['ground_z']) - float(min_corner[2]) * scale_z,
        )
        obj['cf_ab_shape_mode'] = 'FOLLOW'
        obj['cf_ab_footprint_vertices'] = len(points)
    else:
        obj.scale = (scale_x, scale_y, scale_z)
        obj.location = (
            float(record['min_x']) - float(min_corner[0]) * scale_x,
            float(record['min_y']) - float(min_corner[1]) * scale_y,
            float(record['ground_z']) - float(min_corner[2]) * scale_z,
        )
        obj['cf_ab_shape_mode'] = 'BBOX'
    for owner in list(obj.users_collection):
        owner.objects.unlink(obj)
    collection.objects.link(obj)
    obj[plan_layout.PLAN_TAG] = True
    obj['cf_plan_kind'] = 'buildings'
    obj[TAG] = True
    obj['cf_ab_preset'] = preset_name
    obj['cf_ab_asset'] = asset_path
    obj['cf_ab_building_index'] = index
    return obj


def _set_massing_hidden(massing, hidden):
    massing.hide_viewport = hidden
    massing.hide_render = hidden
    try:
        massing.hide_set(hidden)
    except Exception:
        pass
    if hidden:
        massing['cf_plan_massing_replaced'] = True
    else:
        massing.pop('cf_plan_massing_replaced', None)


def clear_plan_autobuilding(context=None, settings=None, update_status=True):
    removed = 0
    for obj in list(bpy.data.objects):
        if not obj.get(TAG):
            continue
        bpy.data.objects.remove(obj, do_unlink=True)
        removed += 1
    massing = bpy.data.objects.get(plan_layout.PLAN_BUILDINGS)
    if massing is not None and massing.get('cf_plan_massing_replaced'):
        _set_massing_hidden(massing, False)
    if settings is not None and update_status:
        settings.ab_info = "尚未套用 Auto-Building 楼型"
        if removed:
            settings.status = "已清除 Auto-Building 楼型，恢复足迹体量建筑"
    return removed


def apply_to_plan_buildings(context, settings):
    scene = context.scene
    massing = bpy.data.objects.get(plan_layout.PLAN_BUILDINGS)
    if massing is None or not massing.get(plan_layout.PLAN_TAG):
        raise ValueError("请先在“参考图足迹建筑”点击“生成足迹建筑”或导入平面图")
    try:
        records = json.loads(massing.get('cf_plan_building_records', '[]'))
    except Exception:
        records = []
    if not records:
        raise ValueError("当前足迹建筑缺少楼房记录，请重新点击“生成足迹建筑”")

    asset_path = find_asset_path(settings)
    available = _library_object_names(asset_path)
    if not available:
        raise ValueError("Auto-Building 资产库中没有可用对象")
    category = getattr(settings, 'ab_category', 'MIXED')
    shape_mode = getattr(settings, 'ab_shape_mode', 'FOLLOW')
    initial_pool = _category_pool(category, records[0].get('height', 0.0), available)
    if not initial_pool:
        raise ValueError("Auto-Building 资产库中未找到所选风格的楼型预设")

    clear_plan_autobuilding(context, settings, update_status=False)
    collection = plan_layout._owned_collection(scene)
    rng = np.random.default_rng(int(settings.plan_seed) + 907)
    templates = {}
    created = []
    for index, record in enumerate(records):
        pool = _category_pool(category, record.get('height', 0.0), available)
        if not pool:
            continue
        preset_name = str(pool[int(rng.integers(0, len(pool)))])
        template = templates.get(preset_name)
        if template is None:
            template = _link_preset(asset_path, preset_name)
            if template is None:
                continue
            templates[preset_name] = template
        obj = _instantiate(
            scene, collection, template, preset_name, record, asset_path, index,
            shape_mode=shape_mode,
        )
        if obj is not None:
            created.append(obj)
    if not created:
        raise ValueError("未能从 Auto-Building 资产库创建楼房对象，请检查资产库是否完整")

    _set_massing_hidden(massing, True)
    label = CATEGORY_LABELS.get(category, category)
    followed = sum(obj.get('cf_ab_shape_mode') == 'FOLLOW' for obj in created)
    fallback = len(created) - followed
    shape_info = f"轮廓贴合 {followed} 栋"
    if fallback:
        shape_info += f"，包围盒回退 {fallback} 栋"
    settings.ab_info = (
        f"Auto-Building 楼型：{len(created)} 栋（{label}，"
        f"{shape_info}，引用 {os.path.basename(asset_path)}）"
    )
    settings.status = settings.ab_info + "；可继续烘焙、分布车辆行人或导出 GLB"
    return created
