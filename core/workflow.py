"""Persistent six-stage production workflow for CityForge."""

import bpy

from . import project

STEPS = (
    ('terrain', '地形数据', '生成或导入可用的地形'),
    ('georef', 'GIS 配准', '配置 WGS84 / UTM 锚点和 CRS'),
    ('layout', '城市布局', '导入引擎、参考图或矢量布局'),
    ('roads', '道路拓扑', '生成路线、交叉口与道路分级'),
    ('bake', '贴合烘焙', '实体化并跟随地形'),
    ('export', '检查导出', '许可审计并导出 GLB'),
)


def _plan_objects():
    return [obj for obj in bpy.data.objects if obj.get('cf_plan_layout')]


def _baked_objects():
    from .conform import BAKE_COLLECTION

    collection = bpy.data.collections.get(BAKE_COLLECTION)
    if collection is None:
        return []
    return [obj for obj in collection.all_objects if obj.get('cf_baked')]


def stage_state(scene, settings):
    data = project.ensure_project(scene)
    stages = data.get('stages', {})
    terrain_obj = getattr(settings, 'terrain_object', None)
    if terrain_obj is None or terrain_obj.name not in bpy.data.objects:
        terrain_obj = bpy.data.objects.get('CSS_Terrain')
    plan_objects = _plan_objects()
    route_objects = [obj for obj in plan_objects if obj.get('cf_plan_route')]
    graph_data = next((obj for obj in plan_objects if obj.get('cf_road_graph')), None)
    results = {
        'terrain': bool(terrain_obj is not None),
        'georef': bool(terrain_obj is not None and terrain_obj.get('cf_geo')),
        'layout': bool(
            stages.get('layout') or plan_objects
            or getattr(settings, 'target_object', None) is not None
        ),
        'roads': bool(stages.get('roads') or graph_data),
        'bake': bool(stages.get('bake') or _baked_objects()),
        'export': bool(stages.get('output')),
    }
    details = {
        'terrain': terrain_obj.name if terrain_obj is not None else '尚未生成',
        'georef': getattr(settings, 'geo_info', '未配置'),
        'layout': f'{len(plan_objects)} 个足迹/布局对象',
        'roads': getattr(settings, 'road_graph_info', f'{len(route_objects)} 条路线，尚无拓扑图'),
        'bake': f'{len(_baked_objects())} 个烘焙对象',
        'export': stages.get('output', {}).get('path', '尚未导出'),
    }
    return results, details


def current_step(scene, settings):
    results, _details = stage_state(scene, settings)
    try:
        saved = int(getattr(settings, 'workflow_step', 0))
    except (TypeError, ValueError):
        saved = 0
    if 0 <= saved < len(STEPS) and not results[STEPS[saved][0]]:
        return saved
    for index, (key, _label, _hint) in enumerate(STEPS):
        if not results[key]:
            return index
    return len(STEPS) - 1


def set_step(scene, settings, index):
    index = max(0, min(len(STEPS) - 1, int(index)))
    settings.workflow_step = index
    settings.workflow_info = f'当前阶段：{STEPS[index][1]}'
    return index


def move_step(scene, settings, delta):
    return set_step(scene, settings, current_step(scene, settings) + int(delta))


def completion_count(scene, settings):
    results, _details = stage_state(scene, settings)
    return sum(1 for key, _label, _hint in STEPS if results[key])
