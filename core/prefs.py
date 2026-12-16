import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences

ADDON_KEY = __package__.split('.')[0]


def get_prefs():
    addon = bpy.context.preferences.addons.get(ADDON_KEY)
    return addon.preferences if addon else None


def _update_language(self, context):
    try:
        from ..engines.citygen.G import UPL
        UPL(self, context)
    except Exception as exc:
        print("[CityForge] 语言切换失败:", exc)


def _update_category(self, context):
    try:
        apply_panel_category(self.C)
    except Exception as exc:
        print("[CityForge] 面板分类切换失败:", exc)


def _panel_subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _panel_subclasses(sub)


def apply_panel_category(category=None):
    """Relabel every CityForge/CityGen/ICity sidebar panel to one category.

    CityGen panels use their own historical tab (城市创建).  They are
    unregistered child-first, relabelled, then registered parent-first so the
    whole suite really shares one sidebar tab.
    """
    category = (category or '🏠️').strip() or '🏠️'
    prefix = ADDON_KEY + '.'
    panels = [
        cls for cls in _panel_subclasses(bpy.types.Panel)
        if getattr(cls, '__module__', '').startswith(prefix)
        and getattr(cls, 'bl_region_type', '') == 'UI'
        and getattr(cls, 'bl_idname', '')
    ]
    if not panels:
        return 0
    if all(getattr(cls, 'bl_category', '') == category for cls in panels):
        return len(panels)
    ids = {cls.bl_idname for cls in panels}
    ordered = []
    remaining = list(panels)
    while remaining:
        progressed = False
        for cls in list(remaining):
            parent = getattr(cls, 'bl_parent_id', '')
            if not parent or parent not in ids or any(o.bl_idname == parent for o in ordered):
                ordered.append(cls)
                remaining.remove(cls)
                progressed = True
        if not progressed:
            ordered.extend(remaining)
            break
    for cls in reversed(ordered):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    for cls in ordered:
        try:
            cls.bl_category = category
        except Exception:
            pass
    for cls in ordered:
        try:
            bpy.utils.register_class(cls)
        except Exception as exc:
            print("[CityForge] 面板重新注册失败:", getattr(cls, 'bl_idname', cls), exc)
    return len(ordered)


class CityForgePreferences(AddonPreferences):
    bl_idname = ADDON_KEY

    V: BoolProperty(name="确认版本兼容", default=True)
    Y: EnumProperty(
        name="CityGen 标签语言",
        description="仅切换 CityGen 引擎面板标签，不修改 Blender 全局界面语言",
        items=[('A', "English", ""), ('B', "中文", ""), ('C', "中英对照", ""), ('D', "英中对照", "")],
        default='B',
        update=_update_language,
    )
    C: StringProperty(name="面板分类", description="所有城市工坊面板所在的侧栏标签", default='🏠️', update=_update_category)
    sna_assets_path: StringProperty(
        name="ICity 资产路径",
        description="留空使用内置资产库；自定义路径须直接包含 Default 等主题文件夹，并会完全替换内置库",
        default='',
        subtype='DIR_PATH',
    )

    default_resolution: IntProperty(name="默认地形分辨率", default=256, min=8, max=1024)
    default_max_elevation: FloatProperty(name="默认最大高程 (m)", default=100.0, min=0.0)
    srtm_cache_dir: StringProperty(name="SRTM 缓存目录", description="留空使用 Blender 缓存目录", default='', subtype='DIR_PATH')
    srtm_mirror: StringProperty(
        name="SRTM 下载源",
        description="瓦片下载地址模板，{folder} 与 {name} 会被自动替换",
        default='https://s3.amazonaws.com/elevation-tiles-prod/skadi/{folder}/{name}.hgt.gz',
    )
    elevation_api_url: StringProperty(
        name="在线高程备用源",
        description="SRTM 下载失败时使用的经纬度高程 API",
        default='https://api.open-meteo.com/v1/elevation',
    )

    tdt_key: StringProperty(
        name="天地图 tk",
        description="天地图 WMTS 密钥，用于地图选区中的天地图图层",
        default='',
    )
    ovital_tile_url: StringProperty(
        name="奥维瓦片模板",
        description="奥维 PC 端“发布WEB瓦片服务”的取图地址，支持 {z}/{x}/{y} 或 {$z}/{$x}/{$y}",
        default='http://127.0.0.1:9999/getomap_202_{z}_{x}_{y}_0_0.png',
    )
    map_custom_tiles: StringProperty(
        name="自定义瓦片模板",
        description="地图选区中“自定义 XYZ 瓦片”的地址模板，需包含 {z}/{x}/{y}",
        default='',
    )
    map_custom_gcj: BoolProperty(
        name="自定义源使用 GCJ-02 纠偏",
        description="高德/腾讯等火星坐标源开启；OSM、Google、天地图等 WGS-84 源关闭",
        default=False,
    )
    map_custom_max_zoom: IntProperty(
        name="自定义源最大级别",
        description="自定义 XYZ 瓦片服务支持的最大原生 zoom",
        default=19, min=1, max=25,
    )
    map_tile_cache: BoolProperty(
        name="启用瓦片缓存",
        description="成功下载的瓦片保存到 Blender 数据目录，重复下载时直接复用",
        default=True,
    )
    map_tile_workers: IntProperty(
        name="下载并发数",
        default=8, min=1, max=16,
    )
    map_tile_timeout: FloatProperty(
        name="单张超时(秒)",
        default=15.0, min=3.0, max=120.0,
    )
    map_tile_attempts: IntProperty(
        name="单张重试次数",
        default=2, min=1, max=6,
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="CityForge 城市工坊", icon='HOME')
        box = layout.box()
        box.label(text="界面", icon='PREFERENCES')
        box.prop(self, 'C')
        box.label(text="以上分类同时作用于 CityForge、CityGen 与 ICity 面板", icon='INFO')
        box.prop(self, 'Y')
        box.label(text="语言仅作用于 CityGen 标签，不改变 Blender 全局语言", icon='INFO')
        box = layout.box()
        box.label(text="ICity 资产", icon='ASSET_MANAGER')
        box.prop(self, 'sna_assets_path')
        box.label(text="留空使用内置资产库；自定义路径须指向 Assets 层级", icon='INFO')
        box.label(text="（直接包含 Default 等主题文件夹），将整体替换内置库", icon='BLANK1')
        box = layout.box()
        box.label(text="地形默认值", icon='WORLD')
        box.prop(self, 'default_resolution')
        box.prop(self, 'default_max_elevation')
        box.prop(self, 'srtm_cache_dir')
        box.prop(self, 'srtm_mirror')
        box.prop(self, 'elevation_api_url')
        box = layout.box()
        box.label(text="地图选区", icon='WORLD')
        box.prop(self, 'tdt_key')
        box.prop(self, 'ovital_tile_url')
        box.prop(self, 'map_custom_tiles')
        row = box.row(align=True)
        row.prop(self, 'map_custom_gcj')
        row.prop(self, 'map_custom_max_zoom')
        box.prop(self, 'map_tile_cache')
        row = box.row(align=True)
        row.prop(self, 'map_tile_workers')
        row.prop(self, 'map_tile_timeout')
        row.prop(self, 'map_tile_attempts')
        box.label(text="天地图需自行申请 tk；奥维需在奥维 PC 端开启 WEB 瓦片服务", icon='INFO')
        layout.label(text="仅限本机个人离线使用，请勿二次分发内置商业资产。", icon='ERROR')
