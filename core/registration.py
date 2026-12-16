import importlib
import traceback

import bpy

from . import map_picker, ops, project, props, state, ui
from .prefs import CityForgePreferences, apply_panel_category, get_prefs

ADDON_PACKAGE = __package__.rpartition('.')[0]
_ENGINES = (
    ("CityGen", "citygen"),
    ("ICity", "icity"),
)

def _register_engines():
    state.ENGINE_ERRORS.clear()
    for label, name in _ENGINES:
        try:
            module = importlib.import_module(f"{ADDON_PACKAGE}.engines.{name}")
            module.register()
            print(f"[CityForge] 引擎已注册：{label}")
        except Exception:
            state.ENGINE_ERRORS.append((label, traceback.format_exc()))
            print(f"[CityForge] 引擎注册失败：{label}")
            traceback.print_exc()


def _unregister_engines():
    for label, name in reversed(_ENGINES):
        try:
            module = importlib.import_module(f"{ADDON_PACKAGE}.engines.{name}")
            module.unregister()
            print(f"[CityForge] 引擎已注销：{label}")
        except Exception:
            print(f"[CityForge] 引擎注销失败：{label}")
            traceback.print_exc()


def _initialize_scene_projects():
    try:
        scenes = bpy.data.scenes
    except AttributeError:
        return 0.05
    try:
        for scene in scenes:
            project.ensure_project(scene)
    except Exception:
        traceback.print_exc()
    return None


def register():
    if not bpy.app.timers.is_registered(_initialize_scene_projects):
        bpy.app.timers.register(_initialize_scene_projects, first_interval=0.0, persistent=True)
    bpy.utils.register_class(CityForgePreferences)
    props.register()
    ops.register()
    ui.register()
    _register_engines()
    try:
        prefs = get_prefs()
        if prefs is not None:
            apply_panel_category(prefs.C)
    except Exception:
        traceback.print_exc()


def unregister():
    if bpy.app.timers.is_registered(_initialize_scene_projects):
        bpy.app.timers.unregister(_initialize_scene_projects)
    try:
        map_picker.shutdown()
    except Exception:
        pass
    try:
        from . import region_image
        region_image.shutdown()
    except Exception:
        pass
    _unregister_engines()
    ui.unregister()
    ops.unregister()
    props.unregister()
    try:
        bpy.utils.unregister_class(CityForgePreferences)
    except Exception:
        pass
