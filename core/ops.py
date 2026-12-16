import json
import os
import math
import traceback

import addon_utils
import bpy
from bpy.props import StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper, ImportHelper

from . import (
    conform,
    georef,
    layout_image,
    license_audit,
    performance,
    plan_layout,
    project,
    props,
    road_graph,
    tasks,
    terrain,
    workflow,
)
from .prefs import get_prefs


def _settings(context):
    return context.scene.cf_terrain


def _fail(operator, exc):
    operator.report({'ERROR'}, str(exc))
    traceback.print_exc()
    return {'CANCELLED'}


def _ensure_gltf_exporter():
    try:
        bpy.ops.export_scene.gltf.get_rna_type()
        return
    except Exception:
        pass
    last_error = None
    for module_name in ('io_scene_gltf2', 'bl_ext.blender_org.io_scene_gltf2'):
        try:
            addon_utils.enable(module_name, default_set=True, persistent=True)
            bpy.ops.export_scene.gltf.get_rna_type()
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError(
        "Blender 官方 glTF/GLB 导出扩展未启用或不可用，请在“扩展 / 插件”中启用 "
        f"io_scene_gltf2 后重试（{last_error}）"
    )


def _select_terrain(context):
    obj = bpy.data.objects.get(terrain.TERRAIN_OBJECT)
    if obj is None:
        return
    try:
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        context.view_layer.objects.active = obj
    except Exception:
        traceback.print_exc()


def _task_busy(operator):
    info = tasks.active_info()
    if info:
        operator.report({'WARNING'}, f"已有任务正在运行：{info['name']}。请等待或先取消。")
        return True
    return False


def _set_status(settings, message):
    settings.status = message
    print(f"[CityForge] {message}")


def _status_failure(settings, prefix):
    def apply(exc):
        _set_status(settings, f"{prefix}：{exc}")
    return apply


def _status_cancel(settings, message):
    def apply(_payload=None):
        _set_status(settings, message)
    return apply


def _baked_part_count():
    collection = bpy.data.collections.get(conform.BAKE_COLLECTION)
    if collection is None:
        return 0
    return sum(
        1 for obj in collection.objects
        if obj.get('cf_baked') and not obj.get('cf_foundation')
    )


class CF_OT_BuildTerrain(Operator):
    bl_idname = 'cf.build_terrain'
    bl_label = "生成地形"
    bl_description = "按当前来源生成或替换 CSS_Terrain 地形"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            obj, _data, _bounds = terrain.build_terrain_object(settings)
        except Exception as exc:
            return _fail(self, exc)
        workflow.set_step(context.scene, settings, 1)
        _select_terrain(context)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        if settings.source != 'SRTM':
            return self.execute(context)
        if _task_busy(self):
            return {'CANCELLED'}
        settings.status = "准备下载 SRTM 瓦片…"

        def done(_result):
            workflow.set_step(context.scene, settings, 1)
            _select_terrain(context)

        def failed(exc):
            settings.status = f"地形生成失败：{exc}"

        def cancelled():
            settings.status = "SRTM 地形生成已取消"

        try:
            tasks.start(
                "生成 SRTM 地形", terrain.build_srtm_terrain_steps(settings),
                on_done=done, on_error=failed, on_cancel=cancelled,
            )
        except RuntimeError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "开始下载 SRTM 瓦片；可在面板中取消")
        return {'FINISHED'}


class CF_OT_RemoveTerrain(Operator):
    bl_idname = 'cf.remove_terrain'
    bl_label = "移除地形"
    bl_description = "删除 CityForge 生成的地形对象"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        terrain.remove_terrain(_settings(context))
        self.report({'INFO'}, "地形已移除")
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        obj = settings.terrain_object or bpy.data.objects.get(terrain.TERRAIN_OBJECT)
        if obj is None:
            self.report({'INFO'}, "尚未生成地形")
            return {'CANCELLED'}
        faces = len(obj.data.polygons) if obj.type == 'MESH' else 0
        message = (
            f"将删除地形对象 {obj.name}（{faces:,} 个面）。\n"
            "已贴合或已烘焙的城市不会自动还原；重新生成地形后需要再次贴合 / 烘焙。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="移除地形", message=message, confirm_text="移除", icon='WARNING',
        )


class CF_OT_ConformBase(Operator):
    bl_idname = 'cf.conform_base'
    bl_label = "布局贴合地形"
    bl_description = "把自定义网格布局的顶点抬到地形高度；CityGen/ICity 生成器布局会自动落位，无需预贴合"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        state, target = conform.layout_conform_state(context, settings)
        try:
            target = conform.conform_base(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        if state == 'engine':
            self.report({'INFO'}, f"{target.name} 由引擎自动贴合，无需手动操作")
        else:
            self.report({'INFO'}, f"已贴合：{target.name}")
        return {'FINISHED'}


class CF_OT_BakeCity(Operator):
    bl_idname = 'cf.bake_city'
    bl_label = "烘焙城市跟随"
    bl_description = "实体化城市，建筑整体落位并生成地基，道路逐点贴合，设施整体落位"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        if context.mode != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
        try:
            conform.bake_city(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        workflow.set_step(context.scene, settings, 4)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        if _task_busy(self):
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
        settings.status = "准备烘焙城市…"

        def failed(exc):
            conform.bake_city_abort(settings, f"烘焙失败：{exc}")

        def done(_result):
            workflow.set_step(context.scene, settings, 4)

        def cancelled():
            conform.bake_city_abort(settings, "烘焙已取消")

        try:
            tasks.start(
                "烘焙城市", conform.bake_city_steps(settings, context=context),
                on_done=done, on_error=failed, on_cancel=cancelled,
            )
        except RuntimeError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "开始烘焙；可在面板中查看进度或取消")
        return {'FINISHED'}


class CF_OT_RestoreBake(Operator):
    bl_idname = 'cf.restore_bake'
    bl_label = "还原烘焙"
    bl_description = "删除烘焙结果并恢复原城市对象"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            conform.restore_bake(_settings(context))
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "已还原烘焙城市")
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        baked = _baked_part_count()
        try:
            originals = json.loads(settings.baked_originals or '[]')
        except (ValueError, TypeError):
            originals = []
        if baked == 0 and not originals:
            self.report({'INFO'}, "当前没有烘焙结果可还原")
            return {'CANCELLED'}
        message = (
            f"将删除 {baked} 个烘焙对象及地基，并恢复 {len(originals)} 个源对象。\n"
            "对烘焙结果做的后续修改会丢失。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="还原烘焙", message=message, confirm_text="还原", icon='WARNING',
        )


class CF_OT_BakePreview(Operator):
    bl_idname = 'cf.bake_preview'
    bl_label = "烘焙前预估"
    bl_description = "不修改场景，统计烘焙对象、顶点、多边形和地面细分数量"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            preview = conform.bake_preview(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        settings.status = preview['text']
        self.report({'INFO'}, preview['text'])
        return {'FINISHED'}


class CF_OT_SubdivideLayout(Operator):
    bl_idname = 'cf.subdivide_layout'
    bl_label = "细分布局网格"
    bl_description = "按细分次数切分布局网格，使参考图可以逐块控制建筑"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if context.area is not None:
            return context.window_manager.invoke_props_dialog(self, width=430)
        return self.execute(context)

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        target = conform.find_layout_object(context, settings)
        cuts = int(settings.layout_subdiv_cuts)
        if target is None or target.type != 'MESH':
            layout.label(text="未找到布局网格对象", icon='ERROR')
            return
        current = len(target.data.polygons)
        estimate = layout_image.estimate_subdivide_faces(target, cuts)
        layout.label(text=f"对象：{target.name}", icon='OBJECT_DATA')
        layout.label(text=f"面数：{current:,} → 约 {estimate:,}（细分 {cuts} 次）")
        if estimate > layout_image.MAX_SUBDIV_FACES:
            layout.label(text=f"超过安全上限 {layout_image.MAX_SUBDIV_FACES:,}，将被拒绝", icon='ERROR')
        elif estimate > 500_000:
            layout.label(text="面数很大，细分可能耗时较长", icon='ERROR')
        layout.label(text="会先自动备份当前网格，之后可在“参考图布局”面板还原。", icon='INFO')
        layout.label(text="ICity Base 细分可能改变城市尺度。", icon='ERROR')

    def execute(self, context):
        settings = _settings(context)
        try:
            added = layout_image.subdivide_layout(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, f"新增 {added} 个面")
        return {'FINISHED'}


class CF_OT_RestoreSubdivLayout(Operator):
    bl_idname = 'cf.restore_subdiv_layout'
    bl_label = "还原细分前网格"
    bl_description = "用自动备份的网格替换当前布局，撤销此前的细分"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        target = settings.target_object or bpy.data.objects.get('CSS_City_Layout')
        if target is None or target.type != 'MESH':
            self.report({'INFO'}, "没有可还原的细分网格")
            return {'CANCELLED'}
        try:
            faces = layout_image.restore_layout_subdivision(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, f"已还原细分前网格（{faces} 个面）")
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        target = settings.target_object or bpy.data.objects.get('CSS_City_Layout')
        if target is None or target.type != 'MESH':
            self.report({'INFO'}, "没有可还原的细分网格")
            return {'CANCELLED'}
        faces = len(target.data.polygons)
        message = (
            f"将把 {target.name} 还原成分细之前的网格（当前 {faces:,} 个面）。\n"
            "此操作不可撤销到细分前状态；已烘焙的城市不受影响。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="还原细分", message=message, confirm_text="还原", icon='WARNING',
        )


class CF_OT_ApplyLayoutImage(Operator):
    bl_idname = 'cf.apply_layout_image'
    bl_label = "应用参考图布局"
    bl_description = "按参考图颜色写入公园、楼层和现代楼属性"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        if not settings.layout_image_path:
            self.report({'INFO'}, "尚未选择参考图")
            return {'CANCELLED'}
        target = settings.target_object or bpy.data.objects.get('CSS_City_Layout')
        if target is None or target.type != 'MESH':
            self.report({'INFO'}, "请先选择布局网格对象")
            return {'CANCELLED'}
        try:
            parks, modern = layout_image.apply_layout_image(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, f"公园 {parks} 面，现代楼 {modern} 面")
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        image_path = settings.layout_image_path
        if not image_path:
            self.report({'INFO'}, "尚未选择参考图")
            return {'CANCELLED'}
        target = settings.target_object or bpy.data.objects.get('CSS_City_Layout')
        if target is None or target.type != 'MESH':
            self.report({'INFO'}, "请先选择布局网格对象")
            return {'CANCELLED'}
        faces = len(target.data.polygons)
        name = os.path.basename(bpy.path.abspath(image_path))
        message = (
            f"将按参考图 {name} 覆盖 {target.name} 的属性"
            f"（{faces:,} 个面）。\n"
            "已有的楼层、公园和现代楼标记会被全部重写。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="应用参考图布局", message=message, confirm_text="应用", icon='WARNING',
        )


def _plan_object_count():
    return sum(1 for obj in bpy.data.objects if obj.get(plan_layout.PLAN_TAG))


class CF_OT_BuildPlanLayout(Operator):
    bl_idname = 'cf.build_plan_layout'
    bl_label = "生成参考图足迹建筑"
    bl_description = "按参考图提取建筑足迹、道路，生成随图变化的楼房体量、路面与沿街设施"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            result = plan_layout.build_plan_layout(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        workflow.set_step(context.scene, settings, 3)
        self.report(
            {'INFO'},
            f"建筑 {result['buildings']} 栋，路线 {result['routes']} 条",
        )
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        if _task_busy(self):
            return {'CANCELLED'}
        path = bpy.path.abspath(settings.layout_image_path) if settings.layout_image_path else ''
        if not path or not os.path.isfile(path):
            self.report({'ERROR'}, "请先在“参考图布局”选择参考图")
            return {'CANCELLED'}
        settings.status = "准备解析参考图…"
        def done(_result):
            workflow.set_step(context.scene, settings, 3)

        try:
            tasks.start(
                "参考图足迹规划", plan_layout.build_plan_steps(context, settings),
                on_done=done,
                on_error=_status_failure(settings, "足迹规划失败"),
                on_cancel=_status_cancel(settings, "足迹规划已取消"),
            )
        except RuntimeError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "开始解析参考图；可在面板中查看进度或取消")
        return {'FINISHED'}


class CF_OT_ClearPlanLayout(Operator):
    bl_idname = 'cf.clear_plan_layout'
    bl_label = "清除足迹规划对象"
    bl_description = "删除参考图或矢量生成的建筑、路线、道路与沿街设施"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        count = _plan_object_count()
        plan_layout.clear_plan_layout(context)
        settings.plan_info = "已清除足迹规划对象"
        settings.status = "已清除足迹规划对象"
        self.report({'INFO'}, f"已清除 {count} 个足迹规划对象")
        return {'FINISHED'}

    def invoke(self, context, event):
        count = _plan_object_count()
        if count == 0:
            self.report({'INFO'}, "当前没有足迹规划对象")
            return {'CANCELLED'}
        message = (
            f"将删除 {count} 个足迹规划对象（建筑 / 路线 / 路面 / 设施）。\n"
            "如已烘焙，烘焙结果不受影响；删除后需要重新生成。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="清除足迹规划对象", message=message,
            confirm_text="清除", icon='WARNING',
        )


def _plan_plane_z(settings):
    from mathutils import Vector

    objects = [
        settings.target_object,
        bpy.data.objects.get(plan_layout.PLAN_BUILDINGS),
        settings.terrain_object,
        bpy.data.objects.get(terrain.TERRAIN_OBJECT),
    ]
    seen = set()
    values = []
    for obj in objects:
        if obj is None or obj.name in seen or obj.type not in {'MESH', 'CURVE'}:
            continue
        seen.add(obj.name)
        try:
            matrix = obj.matrix_world
            zs = [(matrix @ Vector(corner)).z for corner in obj.bound_box]
        except Exception:
            continue
        if zs:
            values.append((min(zs) + max(zs)) * 0.5)
    return max(values) if values else 0.0


def _pick_plan_point(context, x, y):
    from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
    from mathutils import Vector

    region = context.region
    region_data = context.region_data
    if region is None or region_data is None:
        raise ValueError("请在 3D 视图中运行两点拾取")
    origin = region_2d_to_origin_3d(region, region_data, x, y)
    direction = region_2d_to_vector_3d(region, region_data, x, y).normalized()
    try:
        result = context.scene.ray_cast(
            context.evaluated_depsgraph_get(), origin, direction
        )
    except Exception:
        result = (False, None)
    if result[0] and result[1] is not None:
        location = result[1]
    else:
        plane_z = _plan_plane_z(context.scene.cf_terrain)
        if abs(float(direction.z)) < 1e-6:
            raise ValueError("当前视角与标定平面平行，请切换到俯视或透视视角")
        distance = (plane_z - float(origin.z)) / float(direction.z)
        if distance <= 0.0:
            raise ValueError("拾取射线未命中布局平面，请调整视角后重试")
        location = origin + direction * distance
    return Vector((float(location.x), float(location.y), 0.0))


class CF_OT_PickPlanScale(Operator):
    bl_idname = 'cf.pick_plan_scale'
    bl_label = "两点拾取图纸比例"
    bl_description = "在布局、地形或参考平面点击两个点，测量其世界距离"
    bl_options = {'REGISTER'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'ERROR'}, "请在 3D 视图中运行两点拾取")
            return {'CANCELLED'}
        if context.region is None or context.region_data is None:
            self.report({'ERROR'}, "无法读取 3D 视图拾取环境")
            return {'CANCELLED'}
        self._points = []
        settings = _settings(context)
        settings.status = "图纸比例：点击第一个点，右键或 Esc 取消"
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _settings(context).status = "已取消两点比例拾取"
            return {'CANCELLED'}
        if event.type != 'LEFTMOUSE' or event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        try:
            point = _pick_plan_point(
                context, event.mouse_region_x, event.mouse_region_y
            )
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self._points.append(point)
        settings = _settings(context)
        if len(self._points) == 1:
            settings.status = "图纸比例：已记录第一个点，请点击第二个点"
            self.report({'INFO'}, "已记录第一个点")
            return {'RUNNING_MODAL'}
        first, second = self._points
        measured = float((second - first).length)
        if measured <= 1e-5:
            self._points = []
            settings.status = "两点距离过近，请重新点击第二个点"
            self.report({'WARNING'}, "两点距离过近，请重新拾取")
            return {'RUNNING_MODAL'}
        settings.plan_scale_measured = measured
        settings.status = f"两点拾取完成：世界距离 {measured:.3f} m；请输入已知距离并应用比例"
        settings.plan_info = settings.status
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ApplyPlanScale(Operator):
    bl_idname = 'cf.apply_plan_scale'
    bl_label = "应用图纸比例"
    bl_description = "用已知距离除以两点拾取距离，缩放后续参考图与矢量映射"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        measured = float(settings.plan_scale_measured)
        known = float(settings.plan_scale_known)
        if measured <= 1e-5:
            self.report({'ERROR'}, "请先拾取两个点或填写有效拾取距离")
            return {'CANCELLED'}
        factor = known / measured
        if not 0.0001 <= factor <= 10000.0:
            self.report({'ERROR'}, f"比例 {factor:.6f} 超出安全范围 0.0001–10000")
            return {'CANCELLED'}
        settings.plan_scale_factor = factor
        settings.plan_info = (
            f"已应用图纸比例 {factor:.4f}：{measured:.3f} m → {known:.3f} m；"
            "重新生成参考图或矢量规划后生效"
        )
        settings.status = settings.plan_info
        project.update_stage(
            context, 'layout', scale_factor=factor, scale_known=known,
            scale_measured=measured, scale_method='two_point',
        )
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ResetPlanScale(Operator):
    bl_idname = 'cf.reset_plan_scale'
    bl_label = "重置图纸比例"
    bl_description = "把参考图映射比例恢复为 1.0，不修改地形和已有对象"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        settings.plan_scale_factor = 1.0
        settings.plan_info = "图纸比例已重置为 1.0；重新生成规划后生效"
        settings.status = settings.plan_info
        project.update_stage(context, 'layout', scale_factor=1.0, scale_method='reset')
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_SavePlanPreset(Operator):
    bl_idname = 'cf.save_plan_preset'
    bl_label = "保存城市方案"
    bl_description = "把地形、图纸、楼型、人车和烘焙参数保存到当前 .blend 的 Text 数据块"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            count = project.save_preset(settings, settings.plan_preset_name)
        except Exception as exc:
            return _fail(self, exc)
        project.update_stage(
            context, 'preset', action='save', name=settings.plan_preset_name,
            fields=count,
        )
        settings.status = f"已保存城市方案：{settings.plan_preset_name}（{count} 项参数）"
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_LoadPlanPreset(Operator):
    bl_idname = 'cf.load_plan_preset'
    bl_label = "载入城市方案"
    bl_description = "从当前 .blend 的 Text 数据块恢复已保存的城市方案参数"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            count = project.load_preset(settings, settings.plan_preset_name)
        except Exception as exc:
            return _fail(self, exc)
        project.update_stage(
            context, 'preset', action='load', name=settings.plan_preset_name,
            fields=count,
        )
        settings.status = f"已载入城市方案：{settings.plan_preset_name}（{count} 项参数）"
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ApplyPlanAutoBuilding(Operator):
    bl_idname = 'cf.apply_plan_autobuilding'
    bl_label = "套用 Auto-Building 楼型"
    bl_description = "按足迹建筑范围引用本机 Auto-Building 几何节点预设，生成带实时细节的楼房"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import autobuilding
            created = autobuilding.apply_to_plan_buildings(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.ab_info)
        return {'FINISHED'}


class CF_OT_ClearPlanAutoBuilding(Operator):
    bl_idname = 'cf.clear_plan_autobuilding'
    bl_label = "清除 Auto-Building 楼型"
    bl_description = "删除链接的 Auto-Building 楼型对象，并恢复足迹体量建筑"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        from . import autobuilding
        removed = autobuilding.clear_plan_autobuilding(context, settings)
        self.report({'INFO'}, f"已清除 {removed} 个 Auto-Building 楼型对象" if removed else "当前没有 Auto-Building 楼型")
        return {'FINISHED'}


class CF_OT_AutoPlanThreshold(Operator):
    bl_idname = 'cf.auto_plan_threshold'
    bl_label = "自适应阈值"
    bl_description = "按 Otsu 法自动估算当前图纸的背景亮度或深色阈值"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            key, value = plan_layout.auto_threshold(settings)
        except Exception as exc:
            return _fail(self, exc)
        label = "背景亮度阈值" if key == 'plan_bg_threshold' else "深色阈值"
        settings.status = f"已自动设置{label}为 {value:.3f}"
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ImportPlanVector(Operator, ImportHelper):
    bl_idname = 'cf.import_plan_vector'
    bl_label = "导入 SVG / DXF 平面图"
    bl_description = "导入 SVG / DXF 平面图：闭合轮廓生成足迹建筑，开放线生成道路与路线"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ""
    filter_glob: StringProperty(default="*.svg;*.dxf", options={'HIDDEN'})

    def execute(self, context):
        settings = _settings(context)
        if not self.filepath:
            self.report({'ERROR'}, "未选择矢量文件")
            return {'CANCELLED'}
        try:
            from . import plan_vector
            result = plan_vector.build_from_vector(context, settings, self.filepath)
        except Exception as exc:
            return _fail(self, exc)
        self.report(
            {'INFO'},
            f"建筑 {result['buildings']} 栋，路线 {result['routes']} 条",
        )
        return {'FINISHED'}


class CF_OT_ImportOsmCity(Operator):
    bl_idname = 'cf.import_osm_city'
    bl_label = "导入 OSM 城市（当前选区）"
    bl_description = "调用 Concept Studio OSM，按 CityForge 当前地图选区导入真实 OSM 建筑与道路"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            osm = plan_layout.ensure_concept_studio_osm()
            points = plan_layout.sync_osm_selection(settings, osm)
            if not bpy.ops.concept_studio_osm.import_osm.poll():
                raise RuntimeError("Concept Studio OSM 的导入算子当前不可用")
            bpy.ops.concept_studio_osm.import_osm('INVOKE_DEFAULT')
        except Exception as exc:
            return _fail(self, exc)
        message = f"已把 {points} 个选区顶点同步到 Concept Studio OSM 并开始导入"
        settings.status = message
        self.report({'INFO'}, message)
        return {'FINISHED'}


class CF_OT_ExportCityGltf(Operator, ExportHelper):
    bl_idname = 'cf.export_city_gltf'
    bl_label = "导出城市 GLB"
    bl_description = "把当前城市（烘焙结果 / 足迹规划 / 车辆行人）导出为 GLB 模型"
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN'})

    def execute(self, context):
        settings = _settings(context)
        path = bpy.path.abspath(self.filepath)
        if not path:
            self.report({'ERROR'}, "未指定导出路径")
            return {'CANCELLED'}
        if not path.lower().endswith('.glb'):
            path += '.glb'
        from . import population
        targets = []
        seen = set()

        def collect(obj):
            if obj is None or obj.name in seen:
                return
            seen.add(obj.name)
            targets.append(obj)

        for collection_name in (conform.BAKE_COLLECTION, plan_layout.PLAN_COLLECTION):
            collection = bpy.data.collections.get(collection_name)
            if collection is not None:
                for obj in collection.all_objects:
                    collect(obj)
        for obj in bpy.data.objects:
            if obj.get(plan_layout.PLAN_TAG):
                collect(obj)
            elif obj.name in {population.VEHICLE_OBJECT, population.PEDESTRIAN_OBJECT}:
                collect(obj)
        if not targets:
            try:
                for obj in conform._city_objects(context, settings):
                    collect(obj)
            except Exception:
                pass
        if not targets:
            self.report({'ERROR'}, "没有可导出的城市对象：请先生成 / 烘焙城市")
            return {'CANCELLED'}
        try:
            for obj in context.view_layer.objects:
                obj.select_set(False)
            for obj in targets:
                try:
                    obj.select_set(True)
                except Exception:
                    pass
            context.view_layer.objects.active = targets[0]
            _ensure_gltf_exporter()
            bpy.ops.export_scene.gltf(
                filepath=path,
                export_format='GLB',
                use_selection=True,
                export_apply=True,
                export_animations=False,
            )
        except Exception as exc:
            return _fail(self, exc)
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            self.report({'ERROR'}, "导出未生成有效文件")
            return {'CANCELLED'}
        size_mb = os.path.getsize(path) / (1024 * 1024)
        message = f"已导出 {len(targets)} 个对象到 {path}（{size_mb:.2f} MB）"
        settings.status = message
        project.update_stage(
            context.scene, 'output',
            path=path, objects=len(targets), size_bytes=os.path.getsize(path),
        )
        workflow.set_step(context.scene, settings, 5)
        self.report({'INFO'}, message)
        return {'FINISHED'}


class CF_OT_ImportCityGen(Operator):
    bl_idname = 'cf.import_citygen'
    bl_label = "导入 CityGen"
    bl_description = "追加 CityGen 城市布局对象、节点组和资产集合"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            bpy.ops.cg.import_node_group()
        except Exception as exc:
            return _fail(self, exc)
        obj = bpy.data.objects.get('City_Generator_2.0_Object')
        if obj is not None:
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            context.view_layer.objects.active = obj
            try:
                bpy.ops.view3d.view_selected(use_all_regions=False)
            except Exception:
                pass
        self.report({'INFO'}, "CityGen 已导入")
        return {'FINISHED'}


class CF_OT_ApplyCityGen(Operator):
    bl_idname = 'cf.apply_citygen'
    bl_label = "应用到选中网格"
    bl_description = "为活动网格添加 CityGen 2.0 几何节点修改器"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.active_object is None or context.active_object.type != 'MESH':
            self.report({'ERROR'}, "请先选中一个网格对象")
            return {'CANCELLED'}
        try:
            bpy.ops.cg.apply_node_group()
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "CityGen 修改器已应用")
        return {'FINISHED'}


class CF_OT_StartICity(Operator):
    bl_idname = 'cf.start_icity'
    bl_label = "启动 ICity"
    bl_description = "追加 ICity 起始城市、资产和程序化节点"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            bpy.ops.sna.start_5209e()
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "ICity 已启动")
        return {'FINISHED'}


class CF_OT_RefreshICity(Operator):
    bl_idname = 'cf.refresh_icity'
    bl_label = "刷新 ICity 资产"
    bl_description = "重新扫描内置或自定义 ICity 资产目录"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        prefs = get_prefs()
        custom = prefs.sna_assets_path.strip() if prefs else ''
        if custom:
            if not os.path.isdir(custom):
                self.report({'ERROR'}, "自定义 ICity 资产路径不存在，请在偏好设置中检查")
                return {'CANCELLED'}
            themes = [name for name in os.listdir(custom) if os.path.isdir(os.path.join(custom, name))]
            if not themes:
                self.report({'ERROR'}, "资产路径下没有主题文件夹，应直接包含 Default 等目录")
                return {'CANCELLED'}
        try:
            bpy.ops.sna.refresh_c6cb8()
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "ICity 资产已刷新")
        return {'FINISHED'}


class CF_OT_SelectTerrain(Operator):
    bl_idname = 'cf.select_terrain'
    bl_label = "查看地形"
    bl_description = "选中地形对象并聚焦视图"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        obj = settings.terrain_object or bpy.data.objects.get(terrain.TERRAIN_OBJECT)
        if obj is None:
            self.report({'ERROR'}, "尚未生成地形")
            return {'CANCELLED'}
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        context.view_layer.objects.active = obj
        try:
            bpy.ops.view3d.view_selected(use_all_regions=False)
        except Exception:
            pass
        return {'FINISHED'}


class CF_OT_OpenPrefs(Operator):
    bl_idname = 'cf.open_prefs'
    bl_label = "打开 CityForge 偏好"
    bl_description = "打开插件偏好设置"
    bl_options = {'REGISTER'}

    def execute(self, context):
        try:
            bpy.ops.screen.userpref_show('INVOKE_DEFAULT', section='ADDONS')
            context.window_manager.addon_search = 'CityForge'
        except Exception as exc:
            return _fail(self, exc)
        return {'FINISHED'}


class CF_OT_Report(Operator):
    bl_idname = 'cf.report'
    bl_label = "统计当前场景"
    bl_description = "统计城市与地形对象，并输出到控制台"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        city_objects = conform._city_objects(context)
        terrain_obj = settings.terrain_object or bpy.data.objects.get(terrain.TERRAIN_OBJECT)
        lines = [
            f"地形：{terrain_obj.name if terrain_obj else '无'}",
            f"城市对象：{len(city_objects)}",
            f"布局目标：{settings.target_object.name if settings.target_object else '自动'}",
            f"状态：{settings.status}",
        ]
        print("[CityForge] " + " | ".join(lines))
        self.report({'INFO'}, "；".join(lines))
        return {'FINISHED'}


class CF_OT_ToggleAdapter(Operator):
    bl_idname = 'cf.toggle_adapter'
    bl_label = "启用 / 禁用外部插件"
    bl_description = "切换该外部插件的启用状态；CityForge 不修改插件文件"
    bl_options = {'REGISTER'}

    module: bpy.props.StringProperty()

    def execute(self, context):
        from . import adapters
        module = self.module
        if not module:
            self.report({'ERROR'}, "未指定插件模块")
            return {'CANCELLED'}
        was_enabled = module in bpy.context.preferences.addons.keys()
        try:
            if was_enabled:
                bpy.ops.preferences.addon_disable(module=module)
            else:
                bpy.ops.preferences.addon_enable(module=module)
        except Exception as exc:
            self.report({'ERROR'}, f"{'禁用' if was_enabled else '启用'} {module} 失败：{exc}")
            traceback.print_exc()
            return {'CANCELLED'}
        adapters.refresh_scan_cache()
        self.report({'INFO'}, f"{module} 已{'禁用' if was_enabled else '启用'}")
        return {'FINISHED'}


class CF_OT_OpenMapPicker(Operator):
    bl_idname = 'cf.open_map_picker'
    bl_label = "打开地图选区"
    bl_description = "在浏览器中打开本地地图，框选区域后一键发送回 Blender"
    bl_options = {'REGISTER'}

    def execute(self, context):
        try:
            from . import map_picker
            url = map_picker.start_server(context)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, f"地图已打开：{url}")
        return {'FINISHED'}


class CF_OT_CloseMapPicker(Operator):
    bl_idname = 'cf.close_map_picker'
    bl_label = "关闭地图选区"
    bl_description = "关闭地图选区本地服务器"
    bl_options = {'REGISTER'}

    def execute(self, context):
        from . import map_picker
        map_picker.stop_server()
        context.scene.cf_terrain.map_url = ''
        self.report({'INFO'}, "地图选区服务器已关闭")
        return {'FINISHED'}


class CF_OT_ImportRegionImage(Operator):
    bl_idname = 'cf.import_region_image'
    bl_label = "下载选区卫星影像"
    bl_description = "按当前经纬度与跨度下载卫星影像，保存并填入参考图布局"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import region_image
            half_lat = (settings.span_y / 2.0) / 110540.0
            half_lon = (settings.span_x / 2.0) / (111320.0 * max(0.05, math.cos(math.radians(settings.lat))))
            bounds = (
                settings.lat - half_lat, settings.lat + half_lat,
                settings.lon - half_lon, settings.lon + half_lon,
            )
            polygon = None
            if settings.selection_polygon:
                try:
                    raw = json.loads(settings.selection_polygon)
                    if isinstance(raw, list) and len(raw) >= 3:
                        polygon = [(float(point[0]), float(point[1])) for point in raw]
                except (ValueError, TypeError, IndexError):
                    polygon = None
            info = region_image.start_job(
                settings, bounds, settings.imagery_provider, polygon=polygon,
                _zoom=(settings.imagery_requested_zoom or None),
                max_tiles=settings.imagery_max_tiles,
                max_side=settings.imagery_max_side,
            )
        except Exception as exc:
            return _fail(self, exc)
        zoom_note = f"，请求 z{info['requested_zoom']}" if info.get('requested_zoom') != info['zoom'] else ''
        self.report({'INFO'}, f"开始下载区域影像（{info['cols']}×{info['rows']} 瓦片，z{info['zoom']}{zoom_note}）")
        return {'FINISHED'}


class CF_OT_CancelRegionImage(Operator):
    bl_idname = 'cf.cancel_region_image'
    bl_label = "取消影像下载"
    bl_description = "取消当前区域卫星影像下载任务"
    bl_options = {'REGISTER'}

    def execute(self, context):
        from . import region_image
        job = region_image.active_job()
        if job is None or job.get('cancelled'):
            self.report({'INFO'}, "当前没有正在下载的区域影像")
            return {'CANCELLED'}
        region_image.cancel_active()
        self.report({'INFO'}, "正在取消区域影像下载")
        return {'FINISHED'}


class CF_OT_RetryRegionImage(Operator):
    bl_idname = 'cf.retry_region_image'
    bl_label = "重试失败瓦片"
    bl_description = "复用上次选区和本地缓存，重新下载失败的瓦片"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import region_image
            info = region_image.retry_failed_job(settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, f"开始重试失败瓦片（{info['cols']}×{info['rows']} 瓦片，z{info['zoom']}）")
        return {'FINISHED'}


class CF_OT_ClearOutline(Operator):
    bl_idname = 'cf.clear_outline'
    bl_label = "清除轮廓"
    bl_description = "清除地图轮廓选区；发送矩形或半径选区时也会自动清除"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        settings.selection_polygon = ''
        settings.status = "已清除轮廓选区"
        self.report({'INFO'}, "已清除轮廓选区")
        return {'FINISHED'}


class CF_OT_ScanPeopleAssets(Operator):
    bl_idname = 'cf.scan_people_assets'
    bl_label = "扫描人物资产"
    bl_description = "扫描人物资产目录中的 .blend 文件，统计可调用的人形对象"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import population
            files = population.scan_people_assets(settings)
        except Exception as exc:
            return _fail(self, exc)
        total = sum(len(names) for names in files.values())
        self.report({'INFO'}, f"发现 {total} 个候选人形对象（{len(files)} 个 .blend）")
        return {'FINISHED'}

    def invoke(self, context, event):
        settings = _settings(context)
        if _task_busy(self):
            return {'CANCELLED'}
        settings.status = "准备扫描人物资产…"

        def done(files):
            settings.status = settings.pedestrian_asset_info

        def failed(exc):
            settings.status = f"人物资产扫描失败：{exc}"

        def cancelled():
            settings.status = "人物资产扫描已取消"

        try:
            from . import population
            tasks.start(
                "扫描人物资产", population.scan_people_assets_steps(settings),
                on_done=done, on_error=failed, on_cancel=cancelled,
            )
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "开始扫描人物资产；可在面板中取消")
        return {'FINISHED'}


class CF_OT_CancelTask(Operator):
    bl_idname = 'cf.cancel_task'
    bl_label = "取消当前任务"
    bl_description = "请求取消正在运行的后台任务（SRTM 下载、烘焙、人物资产扫描）"
    bl_options = {'REGISTER'}

    def execute(self, context):
        if tasks.cancel_active():
            self.report({'INFO'}, "已请求取消当前任务")
            return {'FINISHED'}
        self.report({'INFO'}, "当前没有正在运行的任务")
        return {'CANCELLED'}


class CF_OT_AddVehicles(Operator):
    bl_idname = 'cf.add_vehicles'
    bl_label = "添加车辆"
    bl_description = "在道路材质面上随机分布车辆，沿道路方向摆放"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import population
            population.add_vehicles(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_AddPedestrians(Operator):
    bl_idname = 'cf.add_pedestrians'
    bl_label = "添加行人"
    bl_description = "在人行道 / 广场 / 公园材质面上随机分布行人"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import population
            population.add_pedestrians(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ClearPopulation(Operator):
    bl_idname = 'cf.clear_population'
    bl_label = "清除车辆与行人"
    bl_description = "删除 CityForge 生成的车辆和行人对象"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        from . import population
        population.clear_population(context, settings)
        self.report({'INFO'}, "已清除车辆与行人")
        return {'FINISHED'}

    def invoke(self, context, event):
        from . import population
        found = [
            obj.name
            for obj in (
                bpy.data.objects.get(population.VEHICLE_OBJECT),
                bpy.data.objects.get(population.PEDESTRIAN_OBJECT),
            )
            if obj is not None
        ]
        if not found:
            self.report({'INFO'}, "尚未添加车辆或行人")
            return {'CANCELLED'}
        message = (
            f"将删除 {len(found)} 个对象：{'、'.join(found)}。\n"
            "车辆与行人是独立生成的对象，删除后需要重新添加。"
        )
        return context.window_manager.invoke_confirm(
            self, event, title="清除车辆与行人", message=message, confirm_text="清除", icon='WARNING',
        )


class CF_OT_AddTraffic(Operator):
    bl_idname = 'cf.add_traffic'
    bl_label = "添加动态车流"
    bl_description = "沿路线循环行驶的 Follow Path 车流动画（内置简单驱动表达式）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import motion
            motion.add_traffic(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ClearTraffic(Operator):
    bl_idname = 'cf.clear_traffic'
    bl_label = "清除动态车流"
    bl_description = "删除 CityForge 生成的动态车流对象与临时路线"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        from . import motion
        removed = motion.clear_traffic(context, settings)
        self.report({'INFO'}, f"已清除动态车流（{removed} 个对象）" if removed else "当前没有动态车流")
        return {'FINISHED'}


class CF_OT_AddPathPedestrians(Operator):
    bl_idname = 'cf.add_path_pedestrians'
    bl_label = "添加路径行人"
    bl_description = "沿路线循环行走的 Follow Path 行人动画（含摆臂 / 步伐驱动）"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            from . import motion
            motion.add_path_pedestrians(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.status)
        return {'FINISHED'}


class CF_OT_ClearPathPedestrians(Operator):
    bl_idname = 'cf.clear_path_pedestrians'
    bl_label = "清除路径行人"
    bl_description = "删除 CityForge 生成的路径行人对象与临时路线"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        from . import motion
        removed = motion.clear_path_pedestrians(context, settings)
        self.report({'INFO'}, f"已清除路径行人（{removed} 个对象）" if removed else "当前没有路径行人")
        return {'FINISHED'}


class CF_OT_ApplyQualityPreset(Operator):
    bl_idname = 'cf.apply_quality_preset'
    bl_label = "重新应用质量档位"
    bl_description = "把当前所选档位的参数重新写入，覆盖手动修改"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        if not props.apply_quality_preset(settings):
            self.report({'INFO'}, "当前为自定义档，请先选择低 / 中 / 高档位")
            return {'CANCELLED'}
        label = next((item[1] for item in props.QUALITY_ITEMS
                      if item[0] == settings.quality_preset), settings.quality_preset)
        self.report({'INFO'}, f"已应用质量档位：{label}")
        return {'FINISHED'}


class CF_OT_WorkflowSetStep(Operator):
    bl_idname = 'cf.workflow_set_step'
    bl_label = "切换生产阶段"
    bl_description = "切换六阶段生产向导中的当前步骤"
    bl_options = {'REGISTER'}

    step: bpy.props.IntProperty(min=0, max=5, default=0)

    def execute(self, context):
        index = workflow.set_step(context.scene, _settings(context), self.step)
        self.report({'INFO'}, f"当前阶段：{workflow.STEPS[index][1]}")
        return {'FINISHED'}


class CF_OT_WorkflowPrev(Operator):
    bl_idname = 'cf.workflow_prev'
    bl_label = "上一生产阶段"
    bl_description = "返回六阶段生产向导的上一步"
    bl_options = {'REGISTER'}

    def execute(self, context):
        workflow.move_step(context.scene, _settings(context), -1)
        return {'FINISHED'}


class CF_OT_WorkflowNext(Operator):
    bl_idname = 'cf.workflow_next'
    bl_label = "下一生产阶段"
    bl_description = "进入六阶段生产向导的下一步"
    bl_options = {'REGISTER'}

    def execute(self, context):
        workflow.move_step(context.scene, _settings(context), 1)
        return {'FINISHED'}


class CF_OT_ApplyGeoref(Operator):
    bl_idname = 'cf.apply_georef'
    bl_label = "写入手工 GIS 锚点"
    bl_description = "按纬经度、场景位移与 EPSG 写入地形地理配准"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            georef.apply_manual_anchor(context.scene, settings)
        except Exception as exc:
            return _fail(self, exc)
        workflow.set_step(context.scene, settings, 2)
        self.report({'INFO'}, settings.geo_info)
        return {'FINISHED'}


class CF_OT_ClearGeoref(Operator):
    bl_idname = 'cf.clear_georef'
    bl_label = "清除 GIS 配准"
    bl_description = "移除地形对象上的地理配准元数据"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        georef.clear_georef(context.scene, settings)
        self.report({'INFO'}, "已清除 GIS 配准")
        return {'FINISHED'}


def _route_curves():
    collection = bpy.data.collections.get(plan_layout.PLAN_COLLECTION)
    objects = collection.all_objects if collection is not None else bpy.data.objects
    return [
        obj for obj in objects
        if obj.get(plan_layout.ROUTE_TAG) and obj.type == 'CURVE'
    ]


def _routes_from_curves(curves):
    routes = []
    for obj in curves:
        for spline in obj.data.splines:
            points = [
                (float(point.co.x), float(point.co.y))
                for point in spline.points
            ]
            if len(points) >= 2:
                routes.append(points)
    return routes


class CF_OT_RebuildRoadGraph(Operator):
    bl_idname = 'cf.rebuild_road_graph'
    bl_label = "重建道路拓扑图"
    bl_description = "从现有路线曲线重建节点、交叉口、道路分级与信号灯"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        routes = _routes_from_curves(_route_curves())
        if not routes:
            self.report({'ERROR'}, "尚未找到道路中心线，请先生成足迹 / 矢量布局")
            return {'CANCELLED'}
        sampler = plan_layout._terrain_sampler(settings)[0]
        try:
            graph = road_graph.record_road_graph(
                context.scene, settings, routes, sampler,
            )
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.road_graph_info)
        workflow.set_step(context.scene, settings, 3)
        return {'FINISHED'}


class CF_OT_ClearRoadGraph(Operator):
    bl_idname = 'cf.clear_road_graph'
    bl_label = "清除道路拓扑图"
    bl_description = "删除 CityForge 生成的道路图数据与信号灯，不删除路线曲线"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        road_graph.clear_road_graph()
        settings = _settings(context)
        settings.road_graph_info = "道路拓扑图已清除"
        settings.status = settings.road_graph_info
        self.report({'INFO'}, settings.road_graph_info)
        return {'FINISHED'}


class CF_OT_ChunkBakedCity(Operator):
    bl_idname = 'cf.chunk_baked_city'
    bl_label = "空间分块烘焙结果"
    bl_description = "按 XY 空间块复制烘焙网格，原对象自动隐藏且可恢复"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            result = performance.spatial_chunk_baked(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.chunk_info)
        return {'FINISHED'}


class CF_OT_ClearBakeChunks(Operator):
    bl_idname = 'cf.clear_bake_chunks'
    bl_label = "恢复烘焙对象并清除分块"
    bl_description = "删除空间分块，并恢复被隐藏的原始烘焙对象"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        result = performance.clear_spatial_chunks()
        settings = _settings(context)
        settings.chunk_info = (
            f"已清除 {result['removed']} 个分块，恢复 {result['restored']} 个对象"
        )
        settings.status = settings.chunk_info
        self.report({'INFO'}, settings.chunk_info)
        return {'FINISHED'}


class CF_OT_GenerateLODs(Operator):
    bl_idname = 'cf.generate_lods'
    bl_label = "生成烘焙 LOD"
    bl_description = "为每个烘焙网格生成可切换的 Decimate LOD"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        try:
            result = performance.generate_lods(context, settings)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.lod_info)
        return {'FINISHED'}


class CF_OT_ClearLODs(Operator):
    bl_idname = 'cf.clear_lods'
    bl_label = "清除 LOD"
    bl_description = "删除 CityForge 生成的 LOD 集合"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        removed = performance.clear_lods()
        settings = _settings(context)
        settings.lod_info = f"已清除 {removed} 个 LOD 对象"
        settings.status = settings.lod_info
        self.report({'INFO'}, settings.lod_info)
        return {'FINISHED'}


class CF_OT_IncrementalBake(Operator):
    bl_idname = 'cf.incremental_bake'
    bl_label = "增量烘焙"
    bl_description = "仅重烘焙源对象或地形指纹发生变化的 KEEP 模式结果"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        if _task_busy(self):
            return {'CANCELLED'}
        def failed(exc):
            settings.status = f"增量烘焙失败：{exc}"

        def cancelled():
            settings.status = "增量烘焙已取消"

        try:
            tasks.start(
                "增量烘焙", performance.incremental_bake_steps(context, settings),
                on_error=failed, on_cancel=cancelled,
            )
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, "开始比较源对象与地形指纹")
        return {'FINISHED'}


class CF_OT_AuditLicenses(Operator):
    bl_idname = 'cf.audit_licenses'
    bl_label = "第三方许可审计"
    bl_description = "只读扫描 CityForge 与本机城市/资产插件许可证，不修改外部插件"
    bl_options = {'REGISTER'}

    def execute(self, context):
        settings = _settings(context)
        try:
            result = license_audit.audit()
            license_audit.write_report(result, settings=settings, scene=context.scene)
        except Exception as exc:
            return _fail(self, exc)
        self.report({'INFO'}, settings.license_audit_info)
        return {'FINISHED'}


CLASSES = (
    CF_OT_BuildTerrain,
    CF_OT_RemoveTerrain,
    CF_OT_ConformBase,
    CF_OT_BakeCity,
    CF_OT_BakePreview,
    CF_OT_RestoreBake,
    CF_OT_SubdivideLayout,
    CF_OT_RestoreSubdivLayout,
    CF_OT_ApplyLayoutImage,
    CF_OT_BuildPlanLayout,
    CF_OT_ClearPlanLayout,
    CF_OT_PickPlanScale,
    CF_OT_ApplyPlanScale,
    CF_OT_ResetPlanScale,
    CF_OT_SavePlanPreset,
    CF_OT_LoadPlanPreset,
    CF_OT_ApplyPlanAutoBuilding,
    CF_OT_ClearPlanAutoBuilding,
    CF_OT_AutoPlanThreshold,
    CF_OT_ImportPlanVector,
    CF_OT_ImportOsmCity,
    CF_OT_ExportCityGltf,
    CF_OT_ImportCityGen,
    CF_OT_ApplyCityGen,
    CF_OT_StartICity,
    CF_OT_RefreshICity,
    CF_OT_SelectTerrain,
    CF_OT_OpenPrefs,
    CF_OT_Report,
    CF_OT_ToggleAdapter,
    CF_OT_OpenMapPicker,
    CF_OT_CloseMapPicker,
    CF_OT_ImportRegionImage,
    CF_OT_CancelRegionImage,
    CF_OT_RetryRegionImage,
    CF_OT_ClearOutline,
    CF_OT_ScanPeopleAssets,
    CF_OT_CancelTask,
    CF_OT_AddVehicles,
    CF_OT_AddPedestrians,
    CF_OT_ClearPopulation,
    CF_OT_AddTraffic,
    CF_OT_ClearTraffic,
    CF_OT_AddPathPedestrians,
    CF_OT_ClearPathPedestrians,
    CF_OT_ApplyQualityPreset,
    CF_OT_WorkflowSetStep,
    CF_OT_WorkflowPrev,
    CF_OT_WorkflowNext,
    CF_OT_ApplyGeoref,
    CF_OT_ClearGeoref,
    CF_OT_RebuildRoadGraph,
    CF_OT_ClearRoadGraph,
    CF_OT_ChunkBakedCity,
    CF_OT_ClearBakeChunks,
    CF_OT_GenerateLODs,
    CF_OT_ClearLODs,
    CF_OT_IncrementalBake,
    CF_OT_AuditLicenses,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
