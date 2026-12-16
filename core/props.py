import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup

SOURCE_ITEMS = [
    ('HEIGHTMAP', "高度图", "PNG / JPG / EXR / TIFF 高度图"),
    ('ASC', "ASC DEM", "ASCII Grid DEM 高程文件"),
    ('GEOTIFF', "GeoTIFF", "带地理标签的 GeoTIFF 高程"),
    ('MESH', "现有网格", "从场景中的网格采样地形"),
    ('SRTM', "经纬度 SRTM", "按经纬度下载并缓存 SRTM 高程"),
]

Z_MODE_ITEMS = [
    ('AUTO', "自动", "0-2 范围按归一化处理，其余按原始高程"),
    ('NORMALIZED', "0-1 归一化", "把数值映射到最大高程"),
    ('RAW', "原始高程", "数值直接作为米"),
]

IMAGERY_ITEMS = [
    ('AMAP_IMG', "高德卫星", "高德卫星瓦片，国内网络可用，自动做 GCJ-02 纠偏"),
    ('TDT_IMG', "天地图影像", "天地图影像，需在偏好设置填写 tk"),
    ('GOOGLE_IMG', "谷歌卫星", "谷歌卫星瓦片，本机网络可能需要代理"),
    ('OSM_IMG', "OpenStreetMap", "OpenStreetMap 标准 XYZ 瓦片，WGS-84 坐标系"),
    ('OVITAL', "奥维卫星", "奥维 PC 端 WEB 瓦片服务的卫星图"),
    ('CUSTOM_XYZ', "自定义 XYZ", "使用偏好设置中的自定义 XYZ 瓦片模板"),
]

PED_SOURCE_ITEMS = [
    ('PROCEDURAL', "程序化人偶", "插件内置的低面数行人，完全离线"),
    ('ASSET', "资产库人物", "从本机 .blend 资产库加载真实 3D 人物模型"),
]

SEGMENTATION_ITEMS = [
    ('THRESHOLD', "RGB 阈值 / Otsu", "内置颜色阈值与 Otsu 自适应校正"),
    ('MASK_FILES', "外部语义掩膜", "读取目录内 building / road / park / water 掩膜"),
]

BAKE_OUTPUT_ITEMS = [
    ('MERGED', "合并为一个对象", "实体化后合并为单个城市网格，兼容旧版工作流"),
    ('SPLIT', "按建筑/道路/设施分组", "烘焙后拆分为建筑、道路、设施等独立对象"),
    ('KEEP', "仅实体化不合并", "逐对象实体化和落位，不执行 join，降低大场景内存峰值"),
]

PLAN_STYLE_ITEMS = [
    ('COLOR', "彩色总平面图", "浅色背景 + 深色建筑 + 灰色道路 + 绿地 / 水体，自动区分道路"),
    ('FIGURE', "黑白肌理图", "白底黑块（图底关系图），深色区域即建筑体量"),
]

MASSING_ITEMS = [
    ('MIXED', "混合（推荐）", "按图纸亮度自动混合退台 / 裙楼 / 简单盒子"),
    ('SETBACK', "退台楼", "逐级内缩的高层退台体量"),
    ('PODIUM', "裙楼 + 塔楼", "下部裙楼 + 上部内缩塔楼"),
    ('SIMPLE', "简单盒子", "按轮廓直接挤出"),
]

AB_CATEGORY_ITEMS = [
    ('MIXED', "自动混搭", "按楼高自动混用小住宅与高层预设"),
    ('MEDIEVAL', "中世纪房屋", "中世纪木筋墙房屋预设"),
    ('VENICE', "威尼斯", "威尼斯房屋与宫殿预设"),
    ('TATOOINE', "塔图因", "沙漠土坯风格房屋预设"),
    ('WASTELAND', "荒地", "荒地废土房屋与塔楼预设"),
    ('SCIFI', "科幻", "科幻风格建筑预设"),
    ('CASTLE', "城堡", "城堡与城墙住宅预设"),
    ('OLD', "旧房子", "破旧老房屋预设"),
    ('JAPANESE', "老日式", "老式日式民居预设"),
    ('NEOCLASSICAL', "新古典主义", "新古典主义公共建筑预设"),
    ('SKYSCRAPER', "摩天大楼", "现代摩天大楼预设"),
    ('HAUNTED', "幽灵公馆", "哥特式幽灵公馆预设"),
    ('ASIAN', "亚洲区块", "亚洲风格街区建筑预设"),
    ('STYLIZED', "风格化房屋", "卡通风格化房屋预设"),
]

AB_SHAPE_ITEMS = [
    ('FOLLOW', "跟随参考图轮廓", "直接用参考图足迹多边形生成底座，保留几何节点细节且不执行布尔运算"),
    ('BBOX', "仅适配包围盒", "按足迹包围盒缩放预设；复杂平面会变成矩形轮廓"),
]

# ---- 质量档位预设 ----
# 只纳入真正影响质量/性能的参数；不改用户意图类参数（来源、高度、阈值等）。
QUALITY_ITEMS = [
    ('LOW', "低 · 草图", "快速预览：地形 128、无地基、人口稀疏"),
    ('MEDIUM', "中 · 均衡", "默认档：地形 256、自动地基、标准人口"),
    ('HIGH', "高 · 成品", "高精度：地形 512、细分更多、人口更密"),
    ('CUSTOM', "自定义", "手动调整过参数，档位仅作参考"),
]

QUALITY_PRESETS = {
    'LOW': {
        'resolution': 128,
        'smooth': 0,
        'layout_subdiv_cuts': 4,
        'use_foundations': False,
        'ground_target_length': 8.0,
        'ground_min_area': 50.0,
        'ground_max_faces': 100,
        'vehicle_count': 20,
        'pedestrian_count': 40,
    },
    'MEDIUM': {
        'resolution': 256,
        'smooth': 1,
        'layout_subdiv_cuts': 7,
        'use_foundations': True,
        'ground_target_length': 4.0,
        'ground_min_area': 50.0,
        'ground_max_faces': 300,
        'vehicle_count': 60,
        'pedestrian_count': 120,
    },
    'HIGH': {
        'resolution': 512,
        'smooth': 2,
        'layout_subdiv_cuts': 10,
        'use_foundations': True,
        'ground_target_length': 2.0,
        'ground_min_area': 25.0,
        'ground_max_faces': 800,
        'vehicle_count': 120,
        'pedestrian_count': 240,
    },
}

QUALITY_HINTS = {
    'LOW': "草图档：地形 128 / 无地基 / 细分 4 / 车 20 人 40",
    'MEDIUM': "均衡档：地形 256 / 自动地基 / 细分 7 / 车 60 人 120",
    'HIGH': "成品档：地形 512 / 自动地基 / 细分 10 / 车 120 人 240",
    'CUSTOM': "已手动改过参数；选一个档位可一键恢复该档默认值",
}

# 档位驱动赋值时抑制“标记自定义”回调，避免刚应用的档位被改成 CUSTOM。
_applying_quality = False


def apply_quality_preset(settings):
    """把 settings.quality_preset 对应档位的参数写入 settings；CUSTOM 不写入。"""
    global _applying_quality
    values = QUALITY_PRESETS.get(settings.quality_preset)
    if values is None:
        return False
    _applying_quality = True
    try:
        for key, value in values.items():
            setattr(settings, key, value)
    finally:
        _applying_quality = False
    return True


def _quality_preset_changed(settings, _context):
    """下拉切换档位时立即应用；应用过程内部不会二次触发。"""
    apply_quality_preset(settings)


def _mark_quality_custom(settings, _context):
    """任一质量参数被手动改动，档位降级为 CUSTOM。"""
    if _applying_quality or settings.quality_preset == 'CUSTOM':
        return
    settings.quality_preset = 'CUSTOM'
    # 上面赋值会触发 _quality_preset_changed，但 CUSTOM 无预设值，不会反向改回参数


def quality_hint(name):
    values = QUALITY_PRESETS.get(name)
    if values is None:
        return "已手动改过参数；选择档位可一键恢复该档默认值"
    return (
        f"地形{values['resolution']} / 地面{values['ground_target_length']:g}m / "
        f"最多{values['ground_max_faces']}面 / "
        f"{'自动地基' if values['use_foundations'] else '无地基'}"
    )


class CF_TerrainSettings(PropertyGroup):
    quality_preset: EnumProperty(
        name="质量档位",
        items=QUALITY_ITEMS,
        default='MEDIUM',
        description="切换档位立即应用参数；手动改下列参数会自动变为自定义",
        update=_quality_preset_changed,
    )

    source: EnumProperty(name="地形来源", items=SOURCE_ITEMS, default='HEIGHTMAP')
    source_path: StringProperty(name="数据文件", subtype='FILE_PATH', default='')
    mesh_object: PointerProperty(name="源网格", type=bpy.types.Object, poll=lambda self, ob: ob.type == 'MESH')

    width: FloatProperty(name="X 尺寸 (m)", default=1000.0, min=1.0)
    depth: FloatProperty(name="Y 尺寸 (m)", default=1000.0, min=1.0)
    use_custom_size: BoolProperty(name="使用自定义尺寸", description="ASC / GeoTIFF 默认使用文件自带的地理尺寸", default=False)
    resolution: IntProperty(name="网格分辨率", default=256, min=8, max=1024,
                            update=_mark_quality_custom)
    max_elevation: FloatProperty(name="最大高程 (m)", default=100.0, min=0.0)
    geotiff_z_mode: EnumProperty(name="高程模式", items=Z_MODE_ITEMS, default='AUTO')
    z_scale: FloatProperty(name="高程缩放", default=1.0, min=0.0, max=100.0)
    base_height: FloatProperty(name="基准高度 (m)", default=0.0)
    zero_base: BoolProperty(name="最低点归零", default=True)
    invert: BoolProperty(name="反转高度", default=False)
    smooth: IntProperty(name="平滑迭代", default=1, min=0, max=20,
                        update=_mark_quality_custom)

    lat: FloatProperty(name="纬度", default=39.9042, min=-56.0, max=60.0)
    lon: FloatProperty(name="经度", default=116.4074, min=-180.0, max=180.0)
    span_x: FloatProperty(name="东西跨度 (m)", default=2000.0, min=50.0)
    span_y: FloatProperty(name="南北跨度 (m)", default=2000.0, min=50.0)
    geo_crs: StringProperty(
        name="CRS / EPSG",
        description="支持 EPSG:4326 与 WGS84 UTM EPSG:326xx / 327xx",
        default='EPSG:4326',
    )
    geo_anchor_enabled: BoolProperty(
        name="使用手工地理锚点",
        description="生成地形时用经纬度、场景位置和 CRS 覆盖自动地理标签",
        default=False,
    )
    geo_anchor_lat: FloatProperty(name="锚点纬度", default=39.9042, min=-80.0, max=84.0)
    geo_anchor_lon: FloatProperty(name="锚点经度", default=116.4074, min=-180.0, max=180.0)
    geo_anchor_x: FloatProperty(name="场景锚点 X (m)", default=0.0)
    geo_anchor_y: FloatProperty(name="场景锚点 Y (m)", default=0.0)
    geo_info: StringProperty(name="GIS 配准信息", default="未配置地理配准")
    map_url: StringProperty(name="地图地址", default='', options={'SKIP_SAVE'})
    selection_polygon: StringProperty(name="轮廓选区", description="地图轮廓选区顶点（WGS84 经纬度 JSON）", default='')

    terrain_object: PointerProperty(name="地形对象", type=bpy.types.Object)
    target_object: PointerProperty(name="布局对象", type=bpy.types.Object, poll=lambda self, ob: ob.type == 'MESH')
    conform_offset: FloatProperty(name="贴合偏移 (m)", default=0.0)

    bake_output_mode: EnumProperty(
        name="烘焙输出",
        items=BAKE_OUTPUT_ITEMS,
        default='MERGED',
    )
    bake_buildings: BoolProperty(name="建筑整体落位", default=True)
    bake_props: BoolProperty(name="设施整体落位", default=True)
    bake_roads: BoolProperty(name="道路逐点贴合", default=True)
    use_foundations: BoolProperty(name="自动地基", default=True,
                                  update=_mark_quality_custom)
    foundation_extra: FloatProperty(name="地基额外深度 (m)", default=0.5, min=0.0, max=20.0)
    ground_target_length: FloatProperty(
        name="地面目标边长 (m)",
        description="烘焙道路/地面贴合时，大地面细分后的目标边长",
        default=4.0, min=0.25, max=50.0,
        update=_mark_quality_custom,
    )
    ground_min_area: FloatProperty(
        name="地面细分最小面积 (m²)",
        description="只有面积不小于该值的地面多边形才会细分",
        default=50.0, min=1.0, max=10000.0,
        update=_mark_quality_custom,
    )
    ground_max_faces: IntProperty(
        name="地面细分最大面数",
        description="一次烘焙最多处理多少个大面积地面多边形",
        default=300, min=0, max=5000,
        update=_mark_quality_custom,
    )
    building_min_area: FloatProperty(name="建筑最小占地 (m²)", default=20.0, min=0.5, max=500.0)
    building_min_height: FloatProperty(name="建筑最小高度 (m)", default=2.5, min=0.5, max=100.0)

    # 材质分类：内置规则已含中英文，自定义关键词用于覆盖冷门/非标准命名
    use_custom_categories: BoolProperty(
        name="自定义材质分类",
        description="启用后，下方关键词追加到内置规则，材质名命中任一关键词即归入对应类别",
        default=False,
    )
    cat_keywords_veg: StringProperty(name="植被关键词", description="多个词用逗号或分号分隔", default="")
    cat_keywords_prop: StringProperty(name="设施关键词", description="多个词用逗号或分号分隔", default="")
    cat_keywords_building: StringProperty(name="建筑关键词", description="多个词用逗号或分号分隔", default="")
    cat_keywords_ground: StringProperty(name="地面关键词", description="多个词用逗号或分号分隔", default="")

    layout_image_path: StringProperty(name="参考图", subtype='FILE_PATH', default='')
    layout_subdiv_cuts: IntProperty(name="细分次数", default=7, min=1, max=32,
                                    update=_mark_quality_custom)
    layout_invert_height: BoolProperty(name="亮处更高", default=True)
    layout_height_min: IntProperty(name="最低楼层", default=1, min=0, max=100)
    layout_height_max: IntProperty(name="最高楼层", default=30, min=1, max=300)
    layout_modern_threshold: FloatProperty(name="现代楼亮度阈值", default=0.72, min=0.0, max=1.0)
    layout_park: BoolProperty(name="绿色区域设为公园", default=True)

    # 参考图足迹规划（楼房形状随参考图变化）
    plan_style: EnumProperty(name="图纸类型", items=PLAN_STYLE_ITEMS, default='COLOR')
    segmentation_backend: EnumProperty(
        name="语义分割后端",
        items=SEGMENTATION_ITEMS,
        default='THRESHOLD',
    )
    segmentation_mask_dir: StringProperty(
        name="外部掩膜目录",
        description="目录内放置 building / road / park / water 掩膜；白或 Alpha 区视为有效",
        subtype='DIR_PATH',
        default='',
    )
    plan_bg_threshold: FloatProperty(
        name="背景亮度阈值", description="彩色图纸中亮度高于该值且低饱和度的区域视为空地", default=0.86, min=0.5, max=0.98,
    )
    plan_fg_dark_threshold: FloatProperty(
        name="深色阈值", description="黑白图纸中亮度低于该值的区域视为建筑", default=0.38, min=0.1, max=0.9,
    )
    plan_height_min: FloatProperty(
        name="最低楼高 (m)", description="参考图中最暗建筑对应的楼高", default=6.0, min=0.5, max=500.0,
    )
    plan_height_max: FloatProperty(
        name="最高楼高 (m)", description="参考图中最亮建筑对应的楼高", default=40.0, min=1.0, max=1000.0,
    )
    plan_height_mapping: FloatProperty(
        name="亮度高度映射", description="建筑亮度偏离 0.5 时对楼高区间的影响强度", default=0.55, min=0.05, max=2.0,
    )
    plan_min_area: FloatProperty(
        name="最小建筑占地 (m²)", description="小于该面积的足迹不生成建筑", default=30.0, min=1.0, max=5000.0,
    )
    plan_simplify: FloatProperty(
        name="轮廓简化 (m)", description="建筑轮廓 RDP 简化容差，越大轮廓越简洁", default=0.6, min=0.02, max=20.0,
    )
    plan_massing_style: EnumProperty(name="体量样式", items=MASSING_ITEMS, default='MIXED')
    plan_massing_inset: FloatProperty(
        name="退台 / 裙楼内缩 (m)", description="退台或塔楼相对下部的收进距离", default=2.5, min=0.2, max=30.0,
    )
    plan_massing_tiers: IntProperty(name="最多退台层数", default=3, min=2, max=6)
    plan_seed: IntProperty(name="随机种子", description="决定体量样式分配、设施与树的位置", default=12, min=0)
    plan_build_roads: BoolProperty(
        name="生成道路路面", description="沿识别出的道路中心线生成路面、人行道与路缘", default=True,
    )
    plan_road_width: FloatProperty(name="路面宽度 (m)", default=6.0, min=1.0, max=40.0)
    plan_sidewalk_width: FloatProperty(name="人行道宽度 (m)", default=2.0, min=0.0, max=15.0)
    road_graph_enabled: BoolProperty(
        name="生成道路拓扑图",
        description="把道路中心线转为节点、边、交叉口、车道与分级数据，不替换现有路线曲线",
        default=True,
    )
    road_graph_join_tolerance: FloatProperty(
        name="节点合并容差 (m)", default=8.0, min=0.25, max=100.0,
    )
    road_signal_enabled: BoolProperty(name="生成低模信号灯", default=True)
    road_signal_max: IntProperty(name="信号灯上限", default=128, min=0, max=1000)
    road_graph_info: StringProperty(name="道路图信息", default="尚未生成道路拓扑图")
    plan_road_markings: BoolProperty(name="道路中心虚线", default=True)
    plan_street_furniture: BoolProperty(
        name="沿街路灯与行道树", description="在人行道外缘生成路灯和行道树", default=True,
    )
    plan_streetlight_spacing: FloatProperty(name="路灯间距 (m)", default=24.0, min=4.0, max=200.0)
    plan_streettree_spacing: FloatProperty(name="行道树间距 (m)", default=9.0, min=2.0, max=100.0)
    plan_info: StringProperty(name="足迹规划信息", default="尚未生成足迹建筑")
    plan_scale_measured: FloatProperty(name="拾取距离 (m)", default=0.0, min=0.0, precision=2)
    plan_scale_known: FloatProperty(name="已知距离 (m)", default=100.0, min=0.01, max=100000.0)
    plan_scale_factor: FloatProperty(name="图纸比例", default=1.0, min=0.0001, max=10000.0)
    plan_preset_name: StringProperty(name="城市方案名称", default="默认方案", maxlen=64)

    ab_category: EnumProperty(name="楼型风格", items=AB_CATEGORY_ITEMS, default='MIXED')
    ab_shape_mode: EnumProperty(
        name="轮廓适配",
        description="决定 Auto-Building 预设按参考图建筑多边形还是包围盒适配",
        items=AB_SHAPE_ITEMS,
        default='FOLLOW',
    )
    ab_asset_path: StringProperty(
        name="Auto-Building 资产库",
        description="Auto-Building 插件的 Presets .blend 路径；留空自动在本机插件目录查找",
        subtype='FILE_PATH', default='',
    )
    ab_info: StringProperty(name="Auto-Building 信息", default="尚未套用 Auto-Building 楼型")

    imagery_provider: EnumProperty(name="影像来源", items=IMAGERY_ITEMS, default='AMAP_IMG')
    region_image_path: StringProperty(name="区域影像", subtype='FILE_PATH', default='')
    imagery_requested_zoom: IntProperty(
        name="请求瓦片级别",
        description="0 表示由插件根据选区自动选择；实际级别会在状态中显示",
        default=0, min=0, max=20,
    )
    imagery_max_tiles: IntProperty(
        name="瓦片上限",
        description="一次下载允许使用的最大瓦片数量",
        default=100, min=1, max=400,
    )
    imagery_max_side: IntProperty(
        name="单边长边上限",
        description="选区在 X 或 Y 方向允许占用的最大瓦片数",
        default=12, min=1, max=25,
    )
    last_region_job: StringProperty(name="上次区域影像任务", default='')
    region_image_meta: StringProperty(name="区域影像地理信息", default='')

    vehicle_count: IntProperty(name="车辆数量", default=60, min=0, max=500,
                               update=_mark_quality_custom)
    pedestrian_count: IntProperty(name="行人数量", default=120, min=0, max=1000,
                                  update=_mark_quality_custom)
    pedestrian_source: EnumProperty(name="人物来源", items=PED_SOURCE_ITEMS, default='PROCEDURAL')
    pedestrian_asset_dir: StringProperty(
        name="人物资产目录",
        description="包含人物 .blend 的目录；留空时自动在 Blender 资产库中查找",
        subtype='DIR_PATH', default='',
    )
    pedestrian_asset_cache: StringProperty(name="人物资产缓存", default='', options={'SKIP_SAVE'})
    pedestrian_asset_info: StringProperty(name="人物资产信息", default="尚未扫描")
    population_seed: IntProperty(name="随机种子", description="0 表示每次随机；固定数字可复现分布", default=0, min=0)
    population_info: StringProperty(name="分布信息", default="尚未添加")

    traffic_count: IntProperty(name="动态车流数量", default=20, min=1, max=400)
    traffic_speed_min: FloatProperty(name="最低速度 (m/s)", default=7.0, min=0.5, max=40.0)
    traffic_speed_max: FloatProperty(name="最高速度 (m/s)", default=12.0, min=0.5, max=60.0)
    traffic_lane_offset: FloatProperty(name="车道偏移 (m)", default=1.6, min=0.0, max=12.0)
    traffic_reverse: BoolProperty(name="双向车道", description="随机一半车辆反向行驶", default=True)
    traffic_seed: IntProperty(name="随机种子", description="0 表示每次随机", default=0, min=0)
    traffic_path_collection: PointerProperty(
        name="路线集合", type=bpy.types.Collection,
        description="留空使用足迹道路中心线；指定集合后取集合内全部曲线作为路线",
    )
    traffic_info: StringProperty(name="动态车流信息", default="尚未添加动态车流")

    path_ped_count: IntProperty(name="路径行人数量", default=30, min=1, max=500)
    path_ped_speed_min: FloatProperty(name="最低速度 (m/s)", default=1.1, min=0.1, max=10.0)
    path_ped_speed_max: FloatProperty(name="最高速度 (m/s)", default=1.8, min=0.1, max=12.0)
    path_ped_scale_min: FloatProperty(name="最小体型", default=0.92, min=0.4, max=2.0)
    path_ped_scale_max: FloatProperty(name="最大体型", default=1.08, min=0.4, max=2.5)
    path_ped_lateral_spread: FloatProperty(name="横向散布 (m)", default=0.35, min=0.0, max=5.0)
    path_ped_reverse: BoolProperty(name="双向行走", description="随机一半行人反向行走", default=True)
    path_ped_seed: IntProperty(name="随机种子", description="0 表示每次随机", default=0, min=0)
    path_ped_info: StringProperty(name="路径行人信息", default="尚未添加路径行人")

    workflow_step: IntProperty(name="生产阶段", default=0, min=0, max=5)
    workflow_info: StringProperty(name="向导信息", default="当前阶段：地形数据")

    perf_chunk_size: FloatProperty(
        name="分块边长 (m)",
        description="按烘焙网格面的 XY 中心划分空间块",
        default=250.0, min=10.0, max=10000.0,
    )
    perf_max_chunks: IntProperty(name="分块上限", default=512, min=1, max=10000)
    perf_lod_ratios: StringProperty(
        name="LOD 简化比例",
        description="逗号分隔，例如 0.5,0.25,0.1",
        default='0.5,0.25',
    )
    chunk_info: StringProperty(name="分块信息", default="尚未生成空间分块")
    lod_info: StringProperty(name="LOD 信息", default="尚未生成 LOD")
    license_audit_info: StringProperty(name="许可审计信息", default="尚未执行许可审计")

    status: StringProperty(name="状态", default="尚未生成地形")
    last_source_info: StringProperty(name="数据信息", default="")
    baked_originals: StringProperty(name="烘焙前的对象", default='[]')


def register():
    bpy.utils.register_class(CF_TerrainSettings)
    bpy.types.Scene.cf_terrain = PointerProperty(type=CF_TerrainSettings)
    apply_preference_defaults()
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.depsgraph_update_post):
        if _apply_defaults_on_change not in handlers:
            handlers.append(_apply_defaults_on_change)


def unregister():
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.depsgraph_update_post):
        while _apply_defaults_on_change in handlers:
            handlers.remove(_apply_defaults_on_change)
    try:
        del bpy.types.Scene.cf_terrain
    except Exception:
        pass
    bpy.utils.unregister_class(CF_TerrainSettings)


def _apply_scene_defaults(scene, prefs):
    global _applying_quality
    settings = getattr(scene, 'cf_terrain', None)
    if settings is None:
        return
    try:
        if scene.get('cf_prefs_defaults_applied'):
            return
        # 只覆盖仍保持内置默认值的场景，避免加载旧 .blend 时改写用户设置。
        if abs(float(settings.resolution) - 256.0) > 1e-6 or abs(float(settings.max_elevation) - 100.0) > 1e-6:
            scene['cf_prefs_defaults_applied'] = True
            return
        scene['cf_prefs_defaults_applied'] = True
        old_applying = _applying_quality
        _applying_quality = True
        try:
            settings.resolution = max(8, min(1024, int(prefs.default_resolution)))
        finally:
            _applying_quality = old_applying
        settings.max_elevation = float(prefs.default_max_elevation)
    except Exception:
        pass


def apply_preference_defaults(_dummy=None, _context=None):
    from .prefs import get_prefs

    try:
        prefs = get_prefs()
        if prefs is None:
            return None
        scene = getattr(bpy.context, 'scene', None)
        scenes = (scene,) if scene is not None else bpy.data.scenes
    except (AttributeError, TypeError):
        return None
    for scene in scenes:
        _apply_scene_defaults(scene, prefs)
    return None


@persistent
def _apply_defaults_on_change(scene=None, depsgraph=None):
    """Apply preference defaults to a scene when it is created/activated."""
    from .prefs import get_prefs

    target = None
    try:
        if scene is not None and hasattr(scene, 'cf_terrain'):
            target = scene
    except Exception:
        target = None
    if target is not None:
        try:
            prefs = get_prefs()
        except Exception:
            prefs = None
        if prefs is not None:
            _apply_scene_defaults(target, prefs)
        return None
    apply_preference_defaults()
    return None
