import json
import os

import bpy

from . import adapters, conform, layout_image, project, region_image, tasks, workflow
from .prefs import get_prefs
from .props import quality_hint, SOURCE_ITEMS
from .state import get_engine_errors

CATEGORY = '🏠️'


class CF_PT_Root(bpy.types.Panel):
    bl_idname = 'CF_PT_root'
    bl_label = "🏙 城市工坊 CityForge"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        box = layout.box()
        box.label(text=settings.status, icon='INFO')
        summary = project.scene_summary(context.scene)
        box.label(
            text=f"项目契约 v{summary['schema']} · 已记录 {summary['stages']} 个生产阶段",
            icon='FILE_TEXT',
        )
        results, details = workflow.stage_state(context.scene, settings)
        current = workflow.current_step(context.scene, settings)
        completed = sum(1 for key, _label, _hint in workflow.STEPS if results[key])
        box.label(text=f"生产向导 {completed}/{len(workflow.STEPS)} · {settings.workflow_info}", icon='SORTLIST')
        grid = box.grid_flow(columns=3, align=True, even_columns=True)
        for index, (key, label, _hint) in enumerate(workflow.STEPS):
            icon = 'CHECKMARK' if results[key] else ('PLAY' if index == current else 'DOT')
            op = grid.operator(
                'cf.workflow_set_step',
                text=f"{index + 1} {label}",
                icon=icon,
                emboss=index == current,
            )
            op.step = index
        row = box.row(align=True)
        row.operator('cf.workflow_prev', text="上一步", icon='BACK')
        row.label(text=workflow.STEPS[current][2], icon='INFO')
        row.operator('cf.workflow_next', text="下一步", icon='FORWARD')
        box.label(text=details[workflow.STEPS[current][0]], icon='INFO')
        qrow = box.row(align=True)
        qrow.label(text="质量档位", icon='PREFERENCES')
        qrow.prop(settings, 'quality_preset', text="")
        task = tasks.active_info()
        if task:
            task_box = box.box()
            task_box.label(
                text=f"后台任务：{task['name']} {task['progress'] * 100:.0f}%",
                icon='TIME',
            )
            task_box.label(text=task['label'])
            task_box.operator('cf.cancel_task', text="取消当前任务", icon='CANCEL')
        errors = get_engine_errors()
        if errors:
            alert = box.box()
            alert.alert = True
            alert.label(text="引擎未完全加载", icon='ERROR')
            for label, _details in errors:
                alert.label(text=label)
        conflicts = adapters.active_conflicts()
        if conflicts:
            alert = box.box()
            alert.alert = True
            alert.label(text="检测到重复的城市引擎插件", icon='ERROR')
            for module_name, reason in conflicts:
                alert.label(text=f"{module_name}：{reason}")
        column = layout.column(align=True)
        step = column.row()
        step.scale_y = 1.5
        step.operator('cf.build_terrain', text="① 生成地形", icon='WORLD')
        step = column.row()
        step.scale_y = 1.5
        state, target = conform.layout_conform_state(context, settings)
        if state == 'engine':
            step.enabled = False
            step.operator('cf.conform_base', text="② 布局自动贴合（无需操作）", icon='CHECKMARK')
        elif state == 'none':
            step.enabled = False
            step.operator('cf.conform_base', text="② 暂无布局对象（先生成城市）", icon='SNAP_ON')
        else:
            step.operator('cf.conform_base', text="② 布局贴合", icon='SNAP_ON')
        step = column.row()
        step.scale_y = 1.5
        step.operator('cf.bake_city', text="③ 烘焙跟随", icon='MOD_BUILD')
        row = layout.row(align=True)
        row.operator('cf.restore_bake', text="还原", icon='LOOP_BACK')
        row.operator('cf.report', text="统计", icon='INFO')
        row.operator('cf.export_city_gltf', text="导出 GLB", icon='EXPORT')


class CF_PT_Quick(bpy.types.Panel):
    bl_idname = 'CF_PT_quick'
    bl_label = "快速开始"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        layout.label(text="城市引擎", icon='HOME')
        row = layout.row(align=True)
        row.scale_y = 1.35
        row.operator('cf.import_citygen', text="导入 CityGen", icon='IMPORT')
        row.operator('cf.start_icity', text="启动 ICity", icon='HOME')
        layout.label(text="地形", icon='WORLD')
        row = layout.row(align=True)
        row.operator('cf.select_terrain', text="查看地形", icon='VIEWZOOM')
        row.operator('cf.remove_terrain', text="移除地形", icon='TRASH')
        layout.label(text=f"地形：{settings.terrain_object.name if settings.terrain_object else '无'}")


class CF_PT_Terrain(bpy.types.Panel):
    bl_idname = 'CF_PT_terrain'
    bl_label = "地形中心"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        box = layout.box()
        box.label(text="数据来源", icon='WORLD_DATA')
        grid = box.grid_flow(columns=2, align=True, even_columns=True)
        for identifier, label, _description in SOURCE_ITEMS:
            grid.prop_enum(settings, 'source', identifier, text=label)
        source = settings.source
        if source in {'HEIGHTMAP', 'ASC', 'GEOTIFF'}:
            box.prop(settings, 'source_path', text="文件")
        elif source == 'MESH':
            box.prop(settings, 'mesh_object', text="源网格")
        elif source == 'SRTM':
            row = box.row(align=True)
            row.prop(settings, 'lat')
            row.prop(settings, 'lon')
            row = box.row(align=True)
            row.prop(settings, 'span_x')
            row.prop(settings, 'span_y')
            row = box.row(align=True)
            row.scale_y = 1.3
            row.operator('cf.open_map_picker', text="打开地图选区", icon='WORLD')
            row.operator('cf.close_map_picker', text="关闭地图", icon='CANCEL')
            if settings.map_url:
                box.label(text=f"地图地址：{settings.map_url}", icon='URL')
            outline_count = 0
            if settings.selection_polygon:
                try:
                    outline_count = len(json.loads(settings.selection_polygon))
                except (ValueError, TypeError):
                    outline_count = 0
            if outline_count:
                row = box.row(align=True)
                row.label(text=f"轮廓选区：{outline_count} 个顶点（影像已裁剪）", icon='SNAP_FACE')
                row.operator('cf.clear_outline', text="", icon='X')
            box.label(text="在浏览器地图上框选区域并发送，自动填入中心与跨度", icon='INFO')
            box.label(text="地图支持矩形 / 半径 / 轮廓；轮廓会裁剪卫星影像", icon='INFO')
            box.label(text="首次使用需联网下载瓦片，之后离线复用缓存", icon='URL')
        geo = layout.box()
        geo.label(text="GIS / CRS / 投影配准", icon='WORLD')
        geo.prop(settings, 'geo_crs', text="CRS / EPSG")
        geo.prop(settings, 'geo_anchor_enabled', text="手工地理锚点", toggle=True)
        if settings.geo_anchor_enabled:
            row = geo.row(align=True)
            row.prop(settings, 'geo_anchor_lat')
            row.prop(settings, 'geo_anchor_lon')
            row = geo.row(align=True)
            row.prop(settings, 'geo_anchor_x')
            row.prop(settings, 'geo_anchor_y')
        row = geo.row(align=True)
        row.operator('cf.apply_georef', text="写入锚点", icon='CHECKMARK')
        row.operator('cf.clear_georef', text="清除配准", icon='X')
        geo.label(text=settings.geo_info, icon='INFO')
        geo.label(text="支持 EPSG:4326 与 WGS84 UTM 326xx / 327xx；GeoTIFF 自动读取 GeoKey", icon='INFO')
        if source in {'ASC', 'GEOTIFF', 'MESH'}:
            box.prop(settings, 'use_custom_size')
        if source == 'HEIGHTMAP' or settings.use_custom_size:
            row = box.row(align=True)
            row.prop(settings, 'width')
            row.prop(settings, 'depth')
        column = box.column(align=True)
        column.prop(settings, 'resolution')
        if source in {'HEIGHTMAP', 'GEOTIFF'}:
            column.prop(settings, 'geotiff_z_mode')
        if source in {'HEIGHTMAP', 'GEOTIFF'} and settings.geotiff_z_mode != 'RAW':
            column.prop(settings, 'max_elevation')
        column.prop(settings, 'z_scale')
        column.prop(settings, 'base_height')
        row = column.row(align=True)
        row.prop(settings, 'zero_base')
        row.prop(settings, 'invert')
        column.prop(settings, 'smooth')
        row = layout.row(align=True)
        row.scale_y = 1.5
        row.operator('cf.build_terrain', text="生成 / 替换地形", icon='WORLD')
        row = layout.row(align=True)
        row.operator('cf.select_terrain', text="查看", icon='VIEWZOOM')
        row.operator('cf.remove_terrain', text="移除", icon='TRASH')
        info = layout.box()
        info.label(text=settings.last_source_info or "尚未生成地形", icon='INFO')


class CF_PT_Conform(bpy.types.Panel):
    bl_idname = 'CF_PT_conform'
    bl_label = "地形跟随"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        state, target = conform.layout_conform_state(context, settings)
        box = layout.box()
        box.label(text="布局贴合（保留参数化）", icon='SNAP_ON')
        if state == 'engine':
            box.label(text=f"当前布局：{target.name}（引擎自动贴合）", icon='CHECKMARK')
            box.label(text="无需点击下方按钮，直接烘焙即可。", icon='INFO')
        elif state == 'none':
            box.label(text="尚未找到城市布局对象", icon='ERROR')
        else:
            box.label(text=f"当前布局：{target.name}", icon='SNAP_ON')
        box.prop(settings, 'target_object')
        box.prop(settings, 'conform_offset')
        row = box.row()
        row.enabled = state == 'mesh'
        row.scale_y = 1.35
        row.operator('cf.conform_base', text="贴合城市布局", icon='SNAP_ON')
        box = layout.box()
        box.label(text="烘焙跟随（实体化 + 地基）", icon='MOD_BUILD')
        box.prop(settings, 'bake_output_mode', text="输出模式")
        column = box.column(align=True)
        column.prop(settings, 'bake_buildings')
        column.prop(settings, 'bake_roads')
        column.prop(settings, 'bake_props')
        row = box.row(align=True)
        row.prop(settings, 'use_foundations')
        row.prop(settings, 'foundation_extra')
        row = box.row(align=True)
        row.prop(settings, 'building_min_height')
        row.prop(settings, 'building_min_area')
        column = box.column(align=True)
        column.label(text="道路/地面细分", icon='GRID')
        column.prop(settings, 'ground_target_length')
        row = column.row(align=True)
        row.prop(settings, 'ground_min_area')
        row.prop(settings, 'ground_max_faces')
        row = box.row()
        row.operator('cf.bake_preview', text="烘焙前预估", icon='INFO')
        row = box.row()
        row.scale_y = 1.45
        row.operator('cf.bake_city', text="烘焙城市跟随地形", icon='MOD_BUILD')
        row = box.row()
        row.operator('cf.restore_bake', text="还原烘焙", icon='LOOP_BACK')
        box.label(text="建筑保持竖直，整体落到足迹中位高度，底面与地形之间自动补地基。", icon='INFO')
        cat = layout.box()
        cat.prop(settings, 'use_custom_categories', text="自定义材质分类", toggle=True)
        if settings.use_custom_categories:
            cat.label(text="材质名命中关键词即归入该类；留空的类用内置规则", icon='INFO')
            cat.prop(settings, 'cat_keywords_building', text="建筑")
            cat.prop(settings, 'cat_keywords_ground', text="地面")
            cat.prop(settings, 'cat_keywords_prop', text="设施")
            cat.prop(settings, 'cat_keywords_veg', text="植被")


class CF_PT_Layout(bpy.types.Panel):
    bl_idname = 'CF_PT_layout'
    bl_label = "参考图布局"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        warning = layout_image.layout_extent_warning(context, settings)
        if warning:
            alert = layout.box()
            alert.alert = True
            alert.label(text=warning, icon='ERROR')
        box = layout.box()
        box.prop(settings, 'target_object', text="布局对象")
        box.prop(settings, 'layout_image_path', text="参考图")
        box.prop(settings, 'layout_subdiv_cuts')
        target = conform.find_layout_object(context, settings)
        if target is not None and target.type == 'MESH':
            cuts = int(settings.layout_subdiv_cuts)
            current = len(target.data.polygons)
            estimated = layout_image.estimate_subdivide_faces(target, cuts)
            row = box.row()
            row.label(
                text=f"当前 {current:,} 面 → 预计 {estimated:,} 面（细分 {cuts} 次）",
                icon='GRID',
            )
            if estimated > layout_image.MAX_SUBDIV_FACES:
                row = box.row()
                row.alert = True
                row.label(
                    text=f"超过安全上限 {layout_image.MAX_SUBDIV_FACES:,}，操作会被拒绝",
                    icon='ERROR',
                )
            elif estimated > 500_000:
                row = box.row()
                row.alert = True
                row.label(text="面数很大，细分可能耗时较长", icon='ERROR')
        row = box.row()
        row.operator('cf.subdivide_layout', text="细分布局网格", icon='GRID')
        backup, backup_faces = layout_image.subdivide_backup_info(target)
        if backup is not None:
            row = box.row(align=True)
            row.label(text=f"已有细分前备份（{backup_faces:,} 面）", icon='LOOP_BACK')
            row.operator('cf.restore_subdiv_layout', text="还原", icon='BACK')
        box.label(text="细分前会自动备份当前网格；ICity Base 细分可能改变城市尺度。", icon='ERROR')
        column = box.column(align=True)
        column.prop(settings, 'layout_invert_height')
        row = column.row(align=True)
        row.prop(settings, 'layout_height_min')
        row.prop(settings, 'layout_height_max')
        column.prop(settings, 'layout_modern_threshold')
        column.prop(settings, 'layout_park')
        row = box.row()
        row.scale_y = 1.35
        row.operator('cf.apply_layout_image', text="应用参考图布局", icon='IMAGE_DATA')
        box = layout.box()
        box.label(text="区域影像（参考图）", icon='URL')
        box.prop(settings, 'imagery_provider', text="来源")
        if settings.imagery_provider == 'CUSTOM_XYZ':
            prefs = get_prefs()
            if prefs is None or not prefs.map_custom_tiles.strip():
                row = box.row()
                row.alert = True
                row.label(text="请先在偏好设置填写自定义 XYZ 模板", icon='ERROR')
            else:
                box.label(text=f"自定义：{prefs.map_custom_tiles}", icon='CHECKMARK')
        row = box.row(align=True)
        row.prop(settings, 'imagery_requested_zoom')
        row.prop(settings, 'imagery_max_tiles')
        row.prop(settings, 'imagery_max_side')
        row = box.row()
        row.scale_y = 1.3
        row.operator('cf.import_region_image', text="下载选区卫星影像", icon='WORLD')
        job = region_image.active_job()
        if job is not None and not job.get('cancelled'):
            box.label(text=region_image._progress_text(job), icon='SORTTIME')
            box.operator('cf.cancel_region_image', text="取消下载", icon='X')
        else:
            row = box.row(align=True)
            row.operator('cf.retry_region_image', text="重试失败瓦片", icon='FILE_REFRESH')
        if settings.region_image_path:
            box.label(text="已导入：" + os.path.basename(settings.region_image_path), icon='CHECKMARK')
        box.label(text="影像会裁剪到选区；参考图应用到布局时按地形范围映射。", icon='INFO')
        box.label(text="地图选区发送时勾选“同时导入区域影像”也会自动下载。", icon='INFO')

        plan = layout.box()
        plan.label(text="参考图足迹建筑（楼房形状随图变化）", icon='HOME')
        plan.prop(settings, 'segmentation_backend', text="语义分割")
        if settings.segmentation_backend == 'MASK_FILES':
            plan.prop(settings, 'segmentation_mask_dir', text="掩膜目录")
            plan.label(
                text="文件名：building.png / road.png / park.png / water.png；同类也支持复数名",
                icon='FILE_IMAGE',
            )
        plan.prop(settings, 'plan_style', text="图纸类型")
        row = plan.row(align=True)
        if settings.plan_style == 'COLOR' and settings.segmentation_backend == 'THRESHOLD':
            row.prop(settings, 'plan_bg_threshold')
        elif settings.segmentation_backend == 'THRESHOLD':
            row.prop(settings, 'plan_fg_dark_threshold')
        if settings.segmentation_backend == 'THRESHOLD':
            row.operator('cf.auto_plan_threshold', text="自适应阈值", icon='FILE_REFRESH')
        column = plan.column(align=True)
        row = column.row(align=True)
        row.prop(settings, 'plan_height_min')
        row.prop(settings, 'plan_height_max')
        column.prop(settings, 'plan_height_mapping')
        row = column.row(align=True)
        row.prop(settings, 'plan_min_area')
        row.prop(settings, 'plan_simplify')
        column = plan.column(align=True)
        column.prop(settings, 'plan_massing_style')
        if settings.plan_massing_style != 'SIMPLE':
            row = column.row(align=True)
            row.prop(settings, 'plan_massing_inset')
            row.prop(settings, 'plan_massing_tiers')
        column.prop(settings, 'plan_seed')
        row = plan.row(align=True)
        row.prop(settings, 'plan_build_roads')
        row.prop(settings, 'plan_street_furniture')
        if settings.plan_build_roads:
            column = plan.column(align=True)
            row = column.row(align=True)
            row.prop(settings, 'plan_road_width')
            row.prop(settings, 'plan_sidewalk_width')
            column.prop(settings, 'plan_road_markings')
        if settings.plan_build_roads and settings.plan_street_furniture:
            row = plan.row(align=True)
            row.prop(settings, 'plan_streetlight_spacing')
            row.prop(settings, 'plan_streettree_spacing')
        graph = plan.box()
        graph.label(text="道路拓扑 / 交叉口 / 道路分级", icon='NODETREE')
        row = graph.row(align=True)
        row.prop(settings, 'road_graph_enabled')
        row.prop(settings, 'road_signal_enabled')
        if settings.road_graph_enabled:
            row = graph.row(align=True)
            row.prop(settings, 'road_graph_join_tolerance')
            row.prop(settings, 'road_signal_max')
            graph.label(text=settings.road_graph_info, icon='INFO')
            row = graph.row(align=True)
            row.operator('cf.rebuild_road_graph', text="重建拓扑", icon='FILE_REFRESH')
            row.operator('cf.clear_road_graph', text="清除拓扑", icon='TRASH')
            graph.label(text="主路 6 车道 / 次路 4 车道 / 本地路 2 车道；原路线曲线继续供车流使用。", icon='AUTO')
        scale = plan.box()
        scale.label(text="两点距离标定", icon='SNAP_ON')
        row = scale.row(align=True)
        row.prop(settings, 'plan_scale_measured')
        row.prop(settings, 'plan_scale_known')
        row = scale.row(align=True)
        row.operator('cf.pick_plan_scale', text="拾取两点", icon='SNAP_ON')
        row.operator('cf.apply_plan_scale', text="应用比例", icon='CHECKMARK')
        row.operator('cf.reset_plan_scale', text="重置", icon='LOOP_BACK')
        scale.prop(settings, 'plan_scale_factor')
        scale.label(text="比例改变参考图与矢量映射；已有规划需重新生成后生效", icon='INFO')
        preset = plan.box()
        preset.label(text="城市方案预设（保存在当前 .blend）", icon='FILE_TEXT')
        preset.prop(settings, 'plan_preset_name')
        row = preset.row(align=True)
        row.operator('cf.save_plan_preset', text="保存方案", icon='FILE_TEXT')
        row.operator('cf.load_plan_preset', text="载入方案", icon='IMPORT')
        row = plan.row(align=True)
        row.scale_y = 1.35
        row.operator('cf.build_plan_layout', text="生成足迹建筑", icon='MOD_BUILD')
        row.operator('cf.clear_plan_layout', text="清除", icon='TRASH')
        row = plan.row(align=True)
        row.operator('cf.import_plan_vector', text="导入 SVG / DXF", icon='IMPORT')
        row.operator('cf.import_osm_city', text="导入 OSM 选区", icon='WORLD')
        plan.label(text=settings.plan_info, icon='INFO')
        plan.label(text="亮处更高复用上方“亮处更高”开关；生成结果可直接“③ 烘焙跟随”。", icon='INFO')
        ab = plan.box()
        ab.label(text="Auto-Building 几何节点楼型（本机插件资产）", icon='NODETREE')
        ab.prop(settings, 'ab_category')
        ab.prop(settings, 'ab_shape_mode')
        ab.prop(settings, 'ab_asset_path')
        row = ab.row(align=True)
        row.scale_y = 1.3
        row.operator('cf.apply_plan_autobuilding', text="套用楼型库", icon='MOD_BUILD')
        row.operator('cf.clear_plan_autobuilding', text="清除楼型", icon='TRASH')
        ab.label(text=settings.ab_info, icon='INFO')
        ab.label(text="引用本机 Auto-Building 预设，不随插件打包；保留几何节点细节。", icon='INFO')


class CF_PT_Population(bpy.types.Panel):
    bl_idname = 'CF_PT_population'
    bl_label = "车辆与行人"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        box = layout.box()
        box.label(text="车辆（沿道路方向）", icon='AUTO')
        box.prop(settings, 'vehicle_count')
        row = box.row()
        row.scale_y = 1.3
        row.operator('cf.add_vehicles', text="添加车辆", icon='PLUS')
        box = layout.box()
        box.label(text="行人（人行道 / 广场 / 公园）", icon='USER')
        box.prop(settings, 'pedestrian_source')
        if settings.pedestrian_source == 'ASSET':
            box.prop(settings, 'pedestrian_asset_dir')
            row = box.row(align=True)
            row.operator('cf.scan_people_assets', text="扫描人物资产", icon='VIEWZOOM')
            box.label(text=settings.pedestrian_asset_info, icon='INFO')
        box.prop(settings, 'pedestrian_count')
        row = box.row()
        row.scale_y = 1.3
        row.operator('cf.add_pedestrians', text="添加行人", icon='PLUS')
        box = layout.box()
        column = box.column(align=True)
        column.prop(settings, 'population_seed')
        column.label(text=settings.population_info, icon='INFO')
        row = box.row()
        row.operator('cf.clear_population', text="清除车辆与行人", icon='TRASH')
        box.label(text="按城市材质自动分布；建议先“烘焙跟随地形”再添加。", icon='INFO')
        box = layout.box()
        box.label(text="动态车流（沿路线循环行驶）", icon='AUTO')
        box.prop(settings, 'traffic_count')
        row = box.row(align=True)
        row.prop(settings, 'traffic_speed_min')
        row.prop(settings, 'traffic_speed_max')
        row = box.row(align=True)
        row.prop(settings, 'traffic_lane_offset')
        row.prop(settings, 'traffic_reverse')
        box.prop(settings, 'traffic_seed')
        box.prop(settings, 'traffic_path_collection')
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator('cf.add_traffic', text="添加动态车流", icon='PLAY')
        row.operator('cf.clear_traffic', text="清除", icon='TRASH')
        box.label(text=settings.traffic_info, icon='INFO')
        box = layout.box()
        box.label(text="路径行人（沿路线循环行走）", icon='USER')
        box.prop(settings, 'path_ped_count')
        row = box.row(align=True)
        row.prop(settings, 'path_ped_speed_min')
        row.prop(settings, 'path_ped_speed_max')
        row = box.row(align=True)
        row.prop(settings, 'path_ped_scale_min')
        row.prop(settings, 'path_ped_scale_max')
        row = box.row(align=True)
        row.prop(settings, 'path_ped_lateral_spread')
        row.prop(settings, 'path_ped_reverse')
        box.prop(settings, 'path_ped_seed')
        box.prop(settings, 'traffic_path_collection', text="路线集合（可选）")
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator('cf.add_path_pedestrians', text="添加路径行人", icon='PLAY')
        row.operator('cf.clear_path_pedestrians', text="清除", icon='TRASH')
        box.label(text=settings.path_ped_info, icon='INFO')
        box.label(text="默认沿足迹道路中心线循环；用 Follow Path + 简单驱动表达式，无外部脚本。", icon='INFO')


class CF_PT_Engines(bpy.types.Panel):
    bl_idname = 'CF_PT_engines'
    bl_label = "城市引擎"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="CityGen 2.0（主引擎）", icon='NODETREE')
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator('cf.import_citygen', text="导入", icon='IMPORT')
        row.operator('cf.apply_citygen', text="应用修改器", icon='NODETREE')
        box.label(text="选中网格后点“应用修改器”；参数在同标签的 City Generator 面板。", icon='INFO')
        box = layout.box()
        box.label(text="ICity（资产与预设）", icon='HOME')
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator('cf.start_icity', text="启动 ICity", icon='HOME')
        row.operator('cf.refresh_icity', text="刷新资产", icon='FILE_REFRESH')
        errors = get_engine_errors()
        if errors:
            alert = layout.box()
            alert.alert = True
            alert.label(text="引擎加载失败，请查看控制台", icon='ERROR')
            for label, _details in errors:
                alert.label(text=label)


class CF_PT_Assets(bpy.types.Panel):
    bl_idname = 'CF_PT_assets'
    bl_label = "资产与偏好"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        prefs = get_prefs()
        box = layout.box()
        if prefs is None:
            box.label(text="偏好尚未加载", icon='ERROR')
        else:
            box.prop(prefs, 'sna_assets_path')
            custom = prefs.sna_assets_path.strip()
            if not custom:
                box.label(text="当前使用：内置 ICity 资产库", icon='CHECKMARK')
            elif os.path.isdir(custom):
                box.label(text="当前使用：自定义资产库", icon='CHECKMARK')
            else:
                row = box.row()
                row.alert = True
                row.label(text="自定义资产路径不存在", icon='ERROR')
            box.label(text="自定义须指向 Assets 层级（直接包含 Default 等主题）", icon='INFO')
        row = layout.row(align=True)
        row.operator('cf.refresh_icity', text="重新扫描资产", icon='FILE_REFRESH')
        row.operator('cf.open_prefs', text="打开偏好", icon='PREFERENCES')


class CF_PT_Adapters(bpy.types.Panel):
    bl_idname = 'CF_PT_adapters'
    bl_label = "外部工具联动"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        rows = adapters.scan_adapters()
        if not rows:
            layout.label(text="未检测到已安装的城市 / 地形外部插件", icon='INFO')
            return
        for group in ("城市", "地形"):
            group_rows = [row for row in rows if row['group'] == group]
            if not group_rows:
                continue
            box = layout.box()
            box.label(text=group, icon='PLUGIN')
            for item in group_rows:
                column = box.column(align=True)
                icon = 'CHECKBOX_HLT' if item['status'] == adapters.STATUS_ENABLED else 'CHECKBOX_DEHLT'
                op = column.operator('cf.toggle_adapter', text=item['label'], icon=icon, emboss=False)
                op.module = item['module']
                column.label(text=item['tip'])
        box = layout.box()
        box.label(text="点击名称可启用 / 禁用对应插件，CityForge 不修改这些插件文件", icon='INFO')


class CF_PT_Tools(bpy.types.Panel):
    bl_idname = 'CF_PT_tools'
    bl_label = "质量与工具"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = 'CF_PT_root'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.cf_terrain
        box = layout.box()
        box.label(text=settings.status, icon='INFO')
        qbox = layout.box()
        qbox.label(text="质量档位（选档位只写入参数）", icon='PREFERENCES')
        qbox.prop(settings, 'quality_preset', text="档位")
        qbox.label(text=quality_hint(settings.quality_preset), icon='INFO')
        qbox.label(text="选择档位不会重建已有地形/城市；需重新生成并烘焙后生效", icon='INFO')
        qbox.operator('cf.apply_quality_preset', text="重新应用所选档位", icon='FILE_REFRESH')
        perf = layout.box()
        perf.label(text="性能：分块 / 增量烘焙 / LOD", icon='MOD_DECIM')
        row = perf.row(align=True)
        row.prop(settings, 'perf_chunk_size')
        row.prop(settings, 'perf_max_chunks')
        row = perf.row(align=True)
        row.operator('cf.chunk_baked_city', text="空间分块", icon='MOD_ARRAY')
        row.operator('cf.clear_bake_chunks', text="恢复", icon='LOOP_BACK')
        perf.label(text=settings.chunk_info, icon='INFO')
        perf.prop(settings, 'perf_lod_ratios')
        row = perf.row(align=True)
        row.operator('cf.generate_lods', text="生成 LOD", icon='MOD_DECIM')
        row.operator('cf.clear_lods', text="清除 LOD", icon='TRASH')
        perf.label(text=settings.lod_info, icon='INFO')
        row = perf.row()
        row.operator('cf.incremental_bake', text="增量烘焙（KEEP 模式）", icon='FILE_REFRESH')
        perf.label(text="KEEP 烘焙仅重做源对象或地形指纹变化的项目。", icon='INFO')
        legal = layout.box()
        legal.label(text="第三方资产许可审计", icon='FILE_TEXT')
        legal.operator('cf.audit_licenses', text="只读扫描并生成报告", icon='VIEWZOOM')
        legal.label(text=settings.license_audit_info, icon='INFO')
        legal.label(text="未确认许可的外部资产不随 CityForge 打包。", icon='ERROR')
        box.operator('cf.report', text="统计当前场景", icon='INFO')
        box.operator('cf.select_terrain', text="查看地形", icon='VIEWZOOM')
        box.operator('cf.restore_bake', text="还原烘焙", icon='LOOP_BACK')
        box.operator('cf.remove_terrain', text="移除地形", icon='TRASH')
        box.operator('cf.open_prefs', text="打开 CityForge 偏好", icon='PREFERENCES')


CLASSES = (
    CF_PT_Root,
    CF_PT_Quick,
    CF_PT_Terrain,
    CF_PT_Conform,
    CF_PT_Layout,
    CF_PT_Population,
    CF_PT_Engines,
    CF_PT_Adapters,
    CF_PT_Assets,
    CF_PT_Tools,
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
