"""Read-only third-party asset and add-on license audit."""

import json
import os
import re

import addon_utils
import bpy

REPORT_TEXT = 'CF_License_Audit'
SHARED_ADDONS = r'D:\Blender_Plugins_Shared\scripts\addons'

KNOWN_ADDONS = {
    'CityLayoutStudio': ('CityLayoutStudio', 'CityLayoutStudio', 'city_layout_studio'),
    'autobuilding': ('autobuilding', 'Auto-Building', 'auto_building'),
    'concept_studio_osm': ('concept_studio_osm', 'Concept Studio OSM'),
    'CityGen': ('The_City_Generator', 'CityGen', 'citygen'),
    'ICity': ('Icity', 'ICity', 'icity'),
}

LICENSE_NAMES = ('LICENSE', 'LICENCE', 'COPYING', 'NOTICE', 'THIRD_PARTY', 'THIRD-PARTY')
LICENSE_DECLARATION = re.compile(
    r'(?:license|licence)\s*[:=]\s*["\']([^"\']+)["\']',
    re.IGNORECASE,
)


def _plugin_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _installed_addon_paths():
    result = {}
    try:
        for module in addon_utils.modules():
            path = os.path.dirname(os.path.abspath(module.__file__))
            result[module.__name__] = path
    except Exception:
        pass
    return result


def _license_files(path):
    found = []
    if not path or not os.path.isdir(path):
        return found
    try:
        entries = sorted(os.listdir(path))
    except OSError:
        return found
    for name in entries:
        upper = name.upper()
        full = os.path.join(path, name)
        if os.path.isfile(full) and any(upper.startswith(token) for token in LICENSE_NAMES):
            found.append(full)
    return found


def _declared_license(path):
    if not path or not os.path.isdir(path):
        return ''
    candidates = (
        'blender_manifest.toml',
        'blender_manifest.json',
        'manifest.toml',
        'package.json',
    )
    for filename in candidates:
        full = os.path.join(path, filename)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, encoding='utf-8', errors='ignore') as handle:
                text = handle.read(12000)
        except OSError:
            continue
        match = LICENSE_DECLARATION.search(text)
        if match:
            return match.group(1).strip()
    return ''


def _find_named_directory(roots, names):
    normalized = {name.lower().replace('_', '').replace('-', '') for name in names}
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        for entry in entries:
            full = os.path.join(root, entry)
            key = entry.lower().replace('_', '').replace('-', '')
            if os.path.isdir(full) and key in normalized:
                return full
    return ''


def _record(name, kind, path, source=''):
    licenses = _license_files(path)
    declared = _declared_license(path)
    if declared:
        status = '已声明'
    elif licenses:
        status = '许可证文件存在，需核对声明范围'
    elif path:
        status = '缺失许可证，需人工确认'
    else:
        status = '未安装或未找到，需人工确认'
    return {
        'name': name,
        'kind': kind,
        'path': path,
        'source': source,
        'declared_license': declared,
        'license_files': [os.path.basename(item) for item in licenses],
        'status': status,
    }


def collect_records(scan_roots=None):
    roots = []
    for root in scan_roots or ():
        if root and os.path.isdir(root) and root not in roots:
            roots.append(root)
    for root in (_plugin_root(), SHARED_ADDONS):
        if os.path.isdir(root) and root not in roots:
            roots.append(root)
    records = [
        _record('CityForge 本体', 'bundled-addon', _plugin_root(), '插件包'),
    ]
    installed = _installed_addon_paths()
    for label, names in KNOWN_ADDONS.items():
        path = next((installed[name] for name in names if name in installed), '')
        if not path:
            path = _find_named_directory(roots, names)
        records.append(_record(label, 'external-addon', path, '本机插件目录'))

    unique = {}
    for record in records:
        key = (record['name'], os.path.normcase(record['path']))
        unique[key] = record
    return list(unique.values())


def audit(scan_roots=None):
    records = collect_records(scan_roots)
    counts = {}
    for record in records:
        counts[record['status']] = counts.get(record['status'], 0) + 1
    unresolved = [
        record['name'] for record in records
        if record['status'] not in {'已声明'}
    ]
    return {
        'schema': 1,
        'roots': list(scan_roots or ()) + [SHARED_ADDONS, _plugin_root()],
        'records': records,
        'counts': counts,
        'unresolved': unresolved,
        'policy': (
            '只读取许可证与 manifest，不修改第三方插件；未明确声明的依赖不随 CityForge 打包，'
            '商业使用前需人工复核。'
        ),
    }


def write_report(result, settings=None, scene=None):
    text = bpy.data.texts.get(REPORT_TEXT) or bpy.data.texts.new(REPORT_TEXT)
    text.clear()
    text.write(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if settings is not None:
        settings.license_audit_info = (
            f'许可审计：{len(result["records"])} 项依赖，'
            f'{len(result["unresolved"])} 项需人工确认；报告见 Text: {REPORT_TEXT}'
        )
        settings.status = settings.license_audit_info
    print('[CityForge] ' + (settings.license_audit_info if settings is not None else '许可审计完成'))
    return text
