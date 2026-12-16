"""统一城市项目数据契约与对象角色标记。"""

import json
from datetime import datetime, timezone

import bpy


SCHEMA_VERSION = 2
PROJECT_KEY = 'cf_project'
ROLE_KEY = 'cf_role'
SOURCE_KEY = 'cf_source_module'
STAGE_KEY = 'cf_stage'
PRESET_PREFIX = 'CF_CityPreset_'

PRESET_FIELDS = (
    'quality_preset', 'source', 'source_path', 'use_custom_size', 'width',
    'depth', 'resolution', 'max_elevation', 'geotiff_z_mode', 'z_scale',
    'base_height', 'zero_base', 'invert', 'smooth', 'lat', 'lon', 'span_x',
    'span_y', 'geo_crs', 'geo_anchor_enabled', 'geo_anchor_lat',
    'geo_anchor_lon', 'geo_anchor_x', 'geo_anchor_y',
    'conform_offset', 'plan_style', 'segmentation_backend',
    'segmentation_mask_dir',
    'layout_image_path', 'layout_subdiv_cuts', 'layout_invert_height',
    'layout_height_min', 'layout_height_max', 'layout_modern_threshold',
    'layout_park',
    'plan_bg_threshold', 'plan_fg_dark_threshold', 'plan_height_min',
    'plan_height_max', 'plan_height_mapping', 'plan_min_area', 'plan_simplify',
    'plan_massing_style', 'plan_massing_inset', 'plan_massing_tiers',
    'plan_seed', 'plan_build_roads', 'plan_road_width', 'plan_sidewalk_width',
    'road_graph_enabled', 'road_graph_join_tolerance', 'road_signal_enabled',
    'road_signal_max', 'plan_road_markings', 'plan_street_furniture',
    'plan_streetlight_spacing', 'plan_streettree_spacing',
    'plan_scale_measured', 'plan_scale_known',
    'plan_scale_factor', 'bake_output_mode', 'bake_buildings', 'bake_props',
    'bake_roads', 'use_foundations', 'foundation_extra', 'ground_target_length',
    'ground_min_area', 'ground_max_faces', 'building_min_area',
    'building_min_height', 'use_custom_categories', 'cat_keywords_veg',
    'cat_keywords_prop', 'cat_keywords_building', 'cat_keywords_ground',
    'ab_category', 'ab_shape_mode', 'ab_asset_path',
    'imagery_provider', 'imagery_requested_zoom', 'imagery_max_tiles',
    'imagery_max_side', 'region_image_path', 'region_image_meta',
    'vehicle_count', 'pedestrian_count', 'pedestrian_source',
    'pedestrian_asset_dir', 'population_seed', 'traffic_count',
    'traffic_speed_min', 'traffic_speed_max',
    'traffic_lane_offset', 'traffic_reverse', 'traffic_seed', 'path_ped_count',
    'path_ped_speed_min', 'path_ped_speed_max', 'path_ped_scale_min',
    'path_ped_scale_max', 'path_ped_lateral_spread', 'path_ped_reverse',
    'path_ped_seed', 'workflow_step', 'perf_chunk_size', 'perf_max_chunks',
    'perf_lod_ratios',
)

ROLE_TERRAIN = 'terrain'
ROLE_LAYOUT = 'layout'
ROLE_BUILDING = 'building'
ROLE_ROAD = 'road'
ROLE_PROP = 'prop'
ROLE_POPULATION = 'population'
ROLE_BAKED = 'baked'
ROLE_FOUNDATION = 'foundation'


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def ensure_project(scene):
    """创建并返回场景级项目元数据，兼容旧 .blend。"""
    raw = scene.get(PROJECT_KEY, '')
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    changed = False
    if data.get('schema') != SCHEMA_VERSION:
        data['schema'] = SCHEMA_VERSION
        changed = True
    if not data.get('created_at'):
        data['created_at'] = _now()
        changed = True
    if not isinstance(data.get('generator'), str):
        data['generator'] = 'CityForge'
        changed = True
    stages = data.get('stages')
    if not isinstance(stages, dict):
        data['stages'] = {}
        changed = True
    else:
        for stage, values in list(stages.items()):
            if not isinstance(values, dict):
                stages[stage] = {}
                changed = True
    if changed or not raw:
        scene[PROJECT_KEY] = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return data


def _resolve_scene(scene_or_settings):
    if scene_or_settings is None:
        return bpy.context.scene
    scene = getattr(scene_or_settings, 'scene', scene_or_settings)
    if not hasattr(scene, 'collection'):
        scene = getattr(scene_or_settings, 'id_data', scene)
    if not hasattr(scene, 'get'):
        raise TypeError('项目阶段必须绑定到 Blender Scene')
    return scene


def update_stage(scene_or_settings, stage, **values):
    scene = _resolve_scene(scene_or_settings)
    data = ensure_project(scene)
    stages = data.setdefault('stages', {})
    stage_data = stages.get(stage)
    if not isinstance(stage_data, dict):
        stage_data = {}
        stages[stage] = stage_data
    stage_data.update(values)
    stage_data['updated_at'] = _now()
    scene[PROJECT_KEY] = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return data


def mark_object(obj, role, source_module='city_forge', stage='generate', **values):
    """为生成物写入稳定角色标记，供统计、烘焙、导出使用。"""
    if obj is None:
        return obj
    obj[ROLE_KEY] = str(role)
    obj[SOURCE_KEY] = str(source_module)
    obj[STAGE_KEY] = str(stage)
    for key, value in values.items():
        obj[f'cf_{key}'] = value
    return obj


def object_role(obj, default='other'):
    if obj is None:
        return default
    return str(obj.get(ROLE_KEY, default))


def scene_summary(scene):
    data = ensure_project(scene)
    return {
        'schema': data.get('schema', SCHEMA_VERSION),
        'generator': data.get('generator', 'CityForge'),
        'stages': len(data.get('stages', {})),
    }


def save_preset(settings, name):
    name = str(name or '').strip()
    if not name:
        raise ValueError('请填写城市方案名称')
    invalid = set('/\\:*?"<>|')
    if any(char in invalid or ord(char) < 32 for char in name):
        raise ValueError('方案名称不能包含文件名保留字符')
    payload = {
        'schema': SCHEMA_VERSION,
        'name': name,
        'fields': {
            field: getattr(settings, field)
            for field in PRESET_FIELDS
            if hasattr(settings, field)
        },
    }
    text_name = PRESET_PREFIX + name
    text = bpy.data.texts.get(text_name) or bpy.data.texts.new(text_name)
    text.clear()
    text.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return len(payload['fields'])


def load_preset(settings, name):
    name = str(name or '').strip()
    text = bpy.data.texts.get(PRESET_PREFIX + name)
    if text is None:
        raise ValueError(f'当前 .blend 中没有名为“{name}”的方案预设')
    try:
        payload = json.loads(text.as_string())
    except (TypeError, ValueError) as exc:
        raise ValueError(f'方案预设损坏：{exc}') from exc
    if not isinstance(payload, dict):
        raise ValueError('方案预设根节点损坏')
    fields = payload.get('fields')
    if not isinstance(fields, dict):
        raise ValueError('方案预设缺少有效参数')
    previous = {}
    applied = 0
    try:
        for field in PRESET_FIELDS:
            if field not in fields or not hasattr(settings, field):
                continue
            previous[field] = getattr(settings, field)
            setattr(settings, field, fields[field])
            applied += 1
    except Exception as exc:
        for field, value in previous.items():
            try:
                setattr(settings, field, value)
            except Exception:
                pass
        raise ValueError(f'方案预设参数无效：{exc}') from exc
    return applied
