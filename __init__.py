bl_info = {
    "name": "🏙 城市工坊 (CityForge)",
    "author": "CityForge",
    "version": (1, 7, 1),
    "blender": (4, 5, 0),
    "location": "View3D > 侧栏 > 🏠️",
    "description": "六阶段城市生产向导 + GIS/UTM 配准 + 道路拓扑与分级 + 可替换语义分割 + 空间分块/LOD/增量烘焙 + 第三方许可审计",
    "category": "Object",
}

import bpy
from .core.registration import register, unregister
