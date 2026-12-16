"""Spatial chunks, LOD generation and incremental bake for CityForge."""

import hashlib
import json
import math

import bpy
import numpy as np

CHUNK_COLLECTION = 'CSS_City_Baked_Chunks'
LOD_COLLECTION = 'CSS_City_LOD'


def _digest(payload):
    return hashlib.sha256(repr(payload).encode('utf-8')).hexdigest()[:20]


def source_fingerprint(obj, context=None):
    context = context or bpy.context
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = None
    try:
        mesh = evaluated.to_mesh()
        if mesh is None:
            return _digest((obj.name, 'empty'))
        count = len(mesh.vertices)
        sample = []
        if count:
            raw = np.empty(count * 3, dtype=np.float64)
            mesh.vertices.foreach_get('co', raw)
            coords = raw.reshape(-1, 3)
            step = max(1, count // 96)
            sample = np.round(coords[::step][:128], 4).tolist()
        payload = {
            'name': obj.name,
            'type': obj.type,
            'matrix': [round(value, 5) for row in obj.matrix_world for value in row],
            'vertices': count,
            'polygons': len(mesh.polygons),
            'sample': sample,
            'materials': [material.name if material else '' for material in mesh.materials],
            'modifiers': [
                (modifier.name, modifier.type,
                 getattr(getattr(modifier, 'node_group', None), 'name', ''))
                for modifier in obj.modifiers
            ],
        }
        return _digest(payload)
    finally:
        if mesh is not None:
            evaluated.to_mesh_clear()


def terrain_fingerprint(settings):
    from .terrain import TERRAIN_OBJECT

    obj = getattr(settings, 'terrain_object', None) or bpy.data.objects.get(TERRAIN_OBJECT)
    if obj is None:
        return ''
    return _digest({
        'name': obj.name,
        'stats': obj.get('cf_stats', ''),
        'geo': obj.get('cf_geo', ''),
        'matrix': [round(value, 5) for row in obj.matrix_world for value in row],
        'vertices': len(obj.data.vertices) if obj.type == 'MESH' else 0,
        'polygons': len(obj.data.polygons) if obj.type == 'MESH' else 0,
    })


def _bake_collection():
    from .conform import BAKE_COLLECTION

    return bpy.data.collections.get(BAKE_COLLECTION)


def _baked_sources(context, settings):
    try:
        records = json.loads(settings.baked_originals or '[]')
    except (TypeError, ValueError):
        records = []
    sources = []
    seen = set()
    for record in records:
        obj = bpy.data.objects.get(str(record.get('name', '')))
        if obj is None or obj.name in seen or obj.type != 'MESH' or obj.get('cf_baked'):
            continue
        seen.add(obj.name)
        sources.append(obj)
    if not sources:
        from .conform import _city_objects
        sources = _city_objects(context, settings)
    return sources


def plan_incremental_bake(context, settings):
    if getattr(settings, 'bake_output_mode', '') != 'KEEP':
        raise ValueError('增量烘焙仅支持输出模式“仅实体化不合并（KEEP）”')
    collection = _bake_collection()
    if collection is None:
        raise ValueError('尚无完整烘焙结果，请先执行一次全量 KEEP 烘焙')
    sources = _baked_sources(context, settings)
    current = {source.name: source_fingerprint(source, context) for source in sources}
    terrain_key = terrain_fingerprint(settings)
    baked = {}
    for obj in collection.objects:
        if not obj.get('cf_baked') or obj.get('cf_foundation'):
            continue
        source_name = str(obj.get('cf_source_name', ''))
        if source_name:
            baked[source_name] = obj
    changed = []
    unchanged = []
    for source in sources:
        old = baked.get(source.name)
        same = (
            old is not None
            and str(old.get('cf_source_key', '')) == current[source.name]
            and str(old.get('cf_terrain_key', '')) == terrain_key
        )
        (unchanged if same else changed).append(source)
    stale = [
        obj for source_name, obj in baked.items()
        if source_name not in current
    ]
    return {
        'changed': changed,
        'unchanged': unchanged,
        'stale': stale,
        'source_keys': current,
        'terrain_key': terrain_key,
    }


def _remove_baked_object(obj):
    data = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if data is not None and data.users == 0:
        bpy.data.meshes.remove(data)


def incremental_bake_steps(context, settings):
    from . import conform

    plan = plan_incremental_bake(context, settings)
    changed = plan['changed']
    unchanged = plan['unchanged']
    stale = plan['stale']
    collection = _bake_collection()
    for obj in stale:
        _remove_baked_object(obj)
    for source in changed:
        older = next(
            (
                obj for obj in collection.objects
                if obj.get('cf_baked') and str(obj.get('cf_source_name', '')) == source.name
            ),
            None,
        )
        if older is not None:
            _remove_baked_object(older)
    if not changed:
        settings.status = f'增量烘焙：{len(unchanged)} 个对象无变化，无需重烘焙'
        yield (1.0, settings.status)
        return None

    terrain = conform.get_terrain_data(settings)
    foundations = {'verts': [], 'faces': [], 'count': 0}
    created = []
    total = {'buildings': 0, 'props': 0, 'grounds': 0, 'others': 0,
             'components': 0, 'ground_vertices': 0}
    for index, source in enumerate(changed):
        yield (
            0.05 + 0.82 * index / max(1, len(changed)),
            f'增量烘焙 {index + 1}/{len(changed)}：{source.name}',
        )
        baked = conform._evaluated_copy(context, source, collection)
        if baked is None:
            continue
        conform._apply_object_transform(context, baked)
        result = yield from conform._conform_prepared_mesh_steps(
            settings, baked.data, terrain, foundations=foundations,
            stage_origin=0.12 + 0.78 * index / max(1, len(changed)),
            stage_span=0.78 / max(1, len(changed)),
        )
        for key in total:
            total[key] += int(result['stats'].get(key, 0))
        baked.name = source.name + '_Baked'
        baked['cf_baked'] = True
        baked['cf_bake_mode'] = 'KEEP'
        baked['cf_bake_incremental'] = True
        baked['cf_source_name'] = source.name
        baked['cf_source_key'] = plan['source_keys'][source.name]
        baked['cf_terrain_key'] = plan['terrain_key']
        baked['cf_bake_stats'] = json.dumps(result['stats'], ensure_ascii=False)
        conform.mark_object(
            baked, conform.ROLE_BAKED, source_module='city_forge.conform',
            stage='bake', bake_mode='KEEP',
        )
        created.append(baked)

    if foundations['verts']:
        suffix = _digest((len(bpy.data.objects), len(foundations['verts'])))
        mesh = bpy.data.meshes.new(f'CF_Foundations_Incremental_{suffix}')
        mesh.from_pydata(foundations['verts'], [], foundations['faces'])
        mesh.validate()
        mesh.update()
        mesh.materials.append(conform._foundation_material())
        obj = bpy.data.objects.new(f'CF_Foundations_Incremental_{suffix}', mesh)
        obj['cf_foundation'] = True
        collection.objects.link(obj)
    try:
        records = json.loads(settings.baked_originals or '[]')
    except (TypeError, ValueError):
        records = []
    for record in records:
        source = bpy.data.objects.get(str(record.get('name', '')))
        if source is None:
            continue
        source.hide_viewport = True
        source.hide_render = True
        try:
            source.hide_set(True)
        except Exception:
            pass
    settings.status = (
        f'增量烘焙完成：重烘焙 {len(created)} 个，复用 {len(unchanged)} 个，'
        f'清理 {len(stale)} 个过期结果'
    )
    conform.update_stage(
        context.scene, 'bake_incremental',
        changed=len(created), reused=len(unchanged), stale=len(stale),
    )
    yield (0.98, settings.status)
    return created[0] if created else None


def _clear_collection(name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        return 0
    removed = 0
    for obj in list(collection.objects):
        data = obj.data if obj.type == 'MESH' else None
        bpy.data.objects.remove(obj, do_unlink=True)
        removed += 1
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    bpy.data.collections.remove(collection)
    return removed


def _chunk_faces(obj, buckets):
    mesh = obj.data
    if len(mesh.polygons) == 0:
        return
    loop_count = len(mesh.loops)
    loop_starts = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get('loop_start', loop_starts)
    loops = np.empty(loop_count, dtype=np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    vertex_count = len(mesh.vertices)
    coords = np.empty(vertex_count * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', coords)
    coords = coords.reshape(-1, 3)
    material_indices = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get('material_index', material_indices)
    centers = np.empty(len(mesh.polygons) * 3, dtype=np.float64)
    mesh.polygons.foreach_get('center', centers)
    centers = centers.reshape(-1, 3)
    face_vertices = []
    for index in range(len(mesh.polygons)):
        start = int(loop_starts[index])
        end = int(loop_starts[index + 1]) if index + 1 < len(mesh.polygons) else loop_count
        face_vertices.append(loops[start:end])
    for bucket_key, selected in buckets.items():
        used = sorted({int(vertex) for index in selected for vertex in face_vertices[index]})
        remap = {old: new for new, old in enumerate(used)}
        new_vertices = [tuple(coords[index]) for index in used]
        new_faces = [
            tuple(remap[int(vertex)] for vertex in face_vertices[index])
            for index in selected
        ]
        name = f'CF_Chunk_{obj.name[:18]}_{bucket_key[0]}_{bucket_key[1]}'
        new_mesh = bpy.data.meshes.new(name)
        new_mesh.from_pydata(new_vertices, [], new_faces)
        new_mesh.validate()
        new_mesh.update()
        for material in mesh.materials:
            new_mesh.materials.append(material)
        if len(new_mesh.polygons) == len(selected):
            new_mesh.polygons.foreach_set(
                'material_index', material_indices[np.asarray(selected, dtype=np.int64)],
            )
            new_mesh.update()
        yield name, new_mesh, bucket_key, selected


def spatial_chunk_baked(context, settings):
    clear_spatial_chunks()
    source_collection = _bake_collection()
    if source_collection is None:
        raise ValueError('尚无烘焙结果，请先烘焙城市')
    sources = [
        obj for obj in source_collection.objects
        if obj.get('cf_baked') and not obj.get('cf_foundation') and obj.type == 'MESH'
    ]
    if not sources:
        raise ValueError('烘焙集合中没有可分块的网格')
    size = max(1.0, float(getattr(settings, 'perf_chunk_size', 250.0)))
    chunk_collection = bpy.data.collections.new(CHUNK_COLLECTION)
    context.scene.collection.children.link(chunk_collection)
    planned = {}
    for obj in sources:
        buckets = {}
        centers = np.empty(len(obj.data.polygons) * 3, dtype=np.float64)
        obj.data.polygons.foreach_get('center', centers)
        centers = centers.reshape(-1, 3)
        for polygon_index, center in enumerate(centers):
            key = (
                int(math.floor(float(center[0]) / size)),
                int(math.floor(float(center[1]) / size)),
            )
            buckets.setdefault(key, []).append(polygon_index)
        planned[obj] = buckets
    chunk_count = sum(len(buckets) for buckets in planned.values())
    maximum = max(1, int(getattr(settings, 'perf_max_chunks', 512)))
    if chunk_count > maximum:
        bpy.data.collections.remove(chunk_collection)
        raise ValueError(f'预计生成 {chunk_count} 个分块，超过上限 {maximum}')
    created = []
    for source, buckets in planned.items():
        for name, mesh, bucket_key, selected in _chunk_faces(source, buckets):
            obj = bpy.data.objects.new(name, mesh)
            obj['cf_baked'] = True
            obj['cf_chunked'] = True
            obj['cf_chunk_source'] = source.name
            obj['cf_chunk_size'] = size
            obj['cf_chunk_x'] = int(bucket_key[0])
            obj['cf_chunk_y'] = int(bucket_key[1])
            obj['cf_chunk_faces'] = len(selected)
            chunk_collection.objects.link(obj)
            created.append(obj)
        source.hide_viewport = True
        source.hide_render = True
        source['cf_chunk_source_hidden'] = True
    settings.chunk_info = f'空间分块：{len(created)} 个对象，块边长 {size:g} m'
    settings.status = settings.chunk_info
    return {'objects': len(created), 'sources': len(sources), 'size': size}


def clear_spatial_chunks():
    restored = 0
    for obj in bpy.data.objects:
        if obj.get('cf_chunk_source_hidden'):
            obj.hide_viewport = False
            obj.hide_render = False
            del obj['cf_chunk_source_hidden']
            restored += 1
    removed = _clear_collection(CHUNK_COLLECTION)
    return {'removed': removed, 'restored': restored}


def _lod_ratios(settings):
    raw = str(getattr(settings, 'perf_lod_ratios', '0.5,0.25') or '')
    ratios = []
    for part in raw.replace('，', ',').split(','):
        try:
            ratio = float(part.strip())
        except ValueError:
            continue
        if 0.05 <= ratio < 1.0:
            ratios.append(ratio)
    return ratios or [0.5, 0.25]


def clear_lods():
    return _clear_collection(LOD_COLLECTION)


def generate_lods(context, settings):
    clear_lods()
    source_collection = _bake_collection()
    if source_collection is None:
        raise ValueError('尚无烘焙结果，请先烘焙城市')
    sources = [
        obj for obj in source_collection.objects
        if obj.get('cf_baked') and not obj.get('cf_foundation') and obj.type == 'MESH'
    ]
    if not sources:
        raise ValueError('烘焙集合中没有可生成 LOD 的网格')
    ratios = _lod_ratios(settings)
    collection = bpy.data.collections.new(LOD_COLLECTION)
    context.scene.collection.children.link(collection)
    created = []
    for source in sources:
        for level, ratio in enumerate(ratios, 1):
            lod = source.copy()
            lod.data = source.data.copy()
            lod.name = f'{source.name}_LOD{level}'
            lod['cf_lod'] = True
            lod['cf_lod_level'] = level
            lod['cf_lod_ratio'] = ratio
            lod['cf_lod_source'] = source.name
            lod.hide_viewport = True
            lod.hide_render = True
            modifier = lod.modifiers.new(f'CF_LOD_Decimate_{level}', 'DECIMATE')
            modifier.ratio = ratio
            modifier.use_collapse_triangulate = True
            collection.objects.link(lod)
            created.append(lod)
    settings.lod_info = (
        f'LOD 已生成：{len(created)} 个对象，比例 '
        + ', '.join(f'{ratio:g}' for ratio in ratios)
    )
    settings.status = settings.lod_info
    return {'objects': len(created), 'sources': len(sources), 'ratios': ratios}
