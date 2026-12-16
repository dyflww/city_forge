import addon_utils
import bpy

STATUS_ENABLED = 'enabled'
STATUS_DISABLED = 'disabled'
STATUS_MISSING = 'missing'

CITY_TOOLS = (
    ("Citigen-Ultimate", "Citigen Ultimate",
     "街区级程序化城市；生成后执行“③ 烘焙跟随”即可整体贴地。"),
    ("CityLayoutStudio", "City Layout Studio",
     "参考图 + City Generator 布局工具；其严格布局建筑/道路已整合进“参考图足迹建筑”，"
     "路径行人/车流已整合进“车辆与行人”。"),
    ("BuildIt", "BuildIt",
     "手动搭建建筑；建议先生成地形，再在地形表面放置建筑。"),
    ("concept_studio_osm", "Concept Studio OSM",
     "导入真实 OSM / SRTM 城市；本插件“参考图足迹建筑”可一键按当前选区调用它导入。"),
    ("autobuilding", "自动建筑 Auto-Building",
     "几何节点楼型库；本插件“参考图足迹建筑 → 套用楼型库”可直接引用其预设并随足迹缩放。"),
    ("BuildingTools", "建筑速成 Building Tools",
     "手动绘制楼房体量；适合在烘焙后的城市里补楼。"),
    ("road_draw_", "公路绘制 Road Draw",
     "在地表绘制并生成道路；本插件的参考图足迹建筑已支持按图自动生成路面/标线/路灯。"),
    ("home_builder_4", "家装建筑 Home Builder 4",
     "室内外建筑构件建模；不作为城市生成来源。"),
    ("io_vector", "矢量导入（AI / PDF / SVG）",
     "导入 AI/PDF/SVG 矢量；本插件足迹建筑已内置 SVG/DXF 平面图导入。"),
)

TERRAIN_TOOLS = (
    ("AutoTerrainGenerator", "Auto Terrainer 自动地形",
     "程序化地形工具；生成后在地形来源选“现有网格”即可导入。"),
    ("True-Terrain PRO", "True Terrain PRO",
     "雕刻地形工具；同样通过“现有网格”来源导入。"),
)

CONFLICT_TOOLS = {
    "Icity": "CityForge 已内置 ICity 引擎，同时启用会产生重复面板与算子",
    "The_City_Generator": "CityForge 已内置 CityGen 2.0 引擎，同时启用会产生重复面板与算子",
    "CityLayoutStudio": "CityForge 已内置 CityLayoutStudio；同时启用会产生重复面板与算子",
}


_INSTALLED_CACHE = None


def _enabled_modules():
    return set(bpy.context.preferences.addons.keys())


def _installed_modules():
    global _INSTALLED_CACHE
    if _INSTALLED_CACHE is None:
        names = set()
        try:
            for module in addon_utils.modules():
                names.add(module.__name__)
        except Exception:
            pass
        _INSTALLED_CACHE = names
    return _INSTALLED_CACHE


def refresh_scan_cache():
    global _INSTALLED_CACHE
    _INSTALLED_CACHE = None


def _status(module_name, enabled, installed):
    if module_name in enabled:
        return STATUS_ENABLED
    if module_name in installed:
        return STATUS_DISABLED
    return STATUS_MISSING


def scan_adapters():
    enabled = _enabled_modules()
    installed = _installed_modules()
    rows = []
    for group, tools in (("城市", CITY_TOOLS), ("地形", TERRAIN_TOOLS)):
        for module_name, label, tip in tools:
            status = _status(module_name, enabled, installed)
            if status == STATUS_MISSING:
                continue
            rows.append({
                'group': group,
                'module': module_name,
                'label': label,
                'tip': tip,
                'status': status,
            })
    return rows


def active_conflicts():
    enabled = _enabled_modules()
    return [
        (module_name, reason)
        for module_name, reason in CONFLICT_TOOLS.items()
        if module_name in enabled
    ]
