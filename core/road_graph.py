"""Road topology, junction classification and low-poly signal generation."""

import json
import math

import bpy
import numpy as np

from .project import ROLE_ROAD, mark_object, update_stage

GRAPH_DATA_OBJECT = 'CF_Road_Graph_Data'
SIGNAL_OBJECT = 'CF_Road_Signal_Heads'
GRAPH_TAG = 'cf_road_graph'
SIGNAL_TAG = 'cf_road_signals'
GRAPH_COLLECTION = 'CSS_Plan'

ROAD_CLASSES = {
    'PRIMARY': {'lanes': 6, 'width_scale': 1.65, 'speed': 50},
    'SECONDARY': {'lanes': 4, 'width_scale': 1.30, 'speed': 40},
    'LOCAL': {'lanes': 2, 'width_scale': 1.00, 'speed': 25},
}


def _segment_intersection(a, b, c, d):
    ab = b - a
    cd = d - c
    denominator = ab[0] * cd[1] - ab[1] * cd[0]
    if abs(denominator) < 1e-10:
        return None
    rel = c - a
    t = (rel[0] * cd[1] - rel[1] * cd[0]) / denominator
    u = (rel[0] * ab[1] - rel[1] * ab[0]) / denominator
    if t < 0.001 or t > 0.999 or u < 0.001 or u > 0.999:
        return None
    return a + ab * t, float(t), float(u)


def _add_route_point(route_points, segment_pairs, route_index, segment_index, t, point):
    route_points[route_index].append((segment_index, float(t), np.asarray(point, dtype=np.float64)))
    segment_pairs.append((route_index, segment_index))


def _insert_crossings(routes):
    route_points = [[(index, 0.0, np.asarray(point, dtype=np.float64))
                     for index, point in enumerate(route)] for route in routes]
    segment_pairs = []
    segment_refs = []
    for route_index, route in enumerate(routes):
        for segment_index in range(len(route) - 1):
            segment_refs.append((
                route_index, segment_index,
                np.asarray(route[segment_index], dtype=np.float64),
                np.asarray(route[segment_index + 1], dtype=np.float64),
            ))
            segment_pairs.append((route_index, segment_index))
    for left in range(len(segment_refs)):
        route_a, segment_a, a, b = segment_refs[left]
        for right in range(left + 1, len(segment_refs)):
            route_b, segment_b, c, d = segment_refs[right]
            if route_a == route_b:
                continue
            if (max(a[0], b[0]) < min(c[0], d[0])
                    or max(c[0], d[0]) < min(a[0], b[0])
                    or max(a[1], b[1]) < min(c[1], d[1])
                    or max(c[1], d[1]) < min(a[1], b[1])):
                continue
            hit = _segment_intersection(a, b, c, d)
            if hit is None:
                continue
            point, t_a, t_b = hit
            route_points[route_a].append((segment_a, t_a, point))
            route_points[route_b].append((segment_b, t_b, point))
    return route_points


def _node_cluster(points, tolerance):
    tolerance = max(float(tolerance), 0.05)
    buckets = {}
    nodes = []

    def node_for(point):
        bx, by = int(round(point[0] / tolerance)), int(round(point[1] / tolerance))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for index in buckets.get((bx + dx, by + dy), ()):
                    node = nodes[index]
                    if math.hypot(point[0] - node['x'], point[1] - node['y']) <= tolerance:
                        return index
        index = len(nodes)
        node = {
            'id': index,
            'x': float(point[0]),
            'y': float(point[1]),
            'degree': 0,
            'crossing': False,
        }
        nodes.append(node)
        buckets.setdefault((bx, by), []).append(index)
        return index

    return node_for


def build_graph(routes, tolerance=8.0, road_width=6.0):
    """Build a JSON-safe node/edge graph from polylines without breaking routes."""
    clean = [
        np.asarray(route, dtype=np.float64)
        for route in routes
        if len(route) >= 2
    ]
    if not clean:
        return {
            'nodes': [], 'edges': [], 'intersections': [],
            'stats': {'nodes': 0, 'edges': 0, 'intersections': 0, 'length': 0.0},
        }
    route_points = _insert_crossings(clean)
    node_for = _node_cluster(
        [point for route in route_points for _segment, _t, point in route],
        tolerance,
    )
    edges = []
    length_by_edge = []
    for route_index, points in enumerate(route_points):
        ordered = []
        for segment_index, t, point in sorted(points, key=lambda item: (item[0], item[1])):
            if ordered and np.linalg.norm(point - ordered[-1]) <= tolerance * 0.35:
                continue
            ordered.append(point)
        if len(ordered) < 2:
            continue
        node_ids = [node_for(point) for point in ordered]
        for index in range(len(node_ids) - 1):
            a, b = node_ids[index], node_ids[index + 1]
            if a == b:
                continue
            segment = np.asarray([ordered[index], ordered[index + 1]], dtype=np.float64)
            length = float(np.linalg.norm(segment[1] - segment[0]))
            edge = {
                'id': len(edges),
                'a': int(a),
                'b': int(b),
                'route': int(route_index),
                'points': [[float(segment[0, 0]), float(segment[0, 1]),
                            float(segment[1, 0]), float(segment[1, 1])]],
                'length': length,
                'road_class': 'LOCAL',
                'lanes': 2,
                'width': float(road_width),
            }
            edges.append(edge)
            length_by_edge.append(length)

    degree = {}
    for edge in edges:
        for node_id in (edge['a'], edge['b']):
            degree[int(node_id)] = degree.get(int(node_id), 0) + 1
    nodes = []
    route_crossings = {
        int(node_for(point))
        for points in route_points
        for segment_index, t, point in points
        if t > 0.001
    }
    # Keep node positions available through the closure-owned bucket list.
    node_positions = {}
    for points in route_points:
        for _segment, _t, point in points:
            node_id = int(node_for(point))
            node_positions.setdefault(node_id, (float(point[0]), float(point[1])))
    for node_id in sorted(degree):
        x, y = node_positions[node_id]
        nodes.append({
            'id': node_id,
            'x': x,
            'y': y,
            'degree': int(degree[node_id]),
            'crossing': node_id in route_crossings,
            'intersection': degree[node_id] >= 3 or node_id in route_crossings,
        })

    lengths = np.asarray(length_by_edge, dtype=np.float64)
    primary_cut = float(np.quantile(lengths, 0.72)) if lengths.size else 0.0
    secondary_cut = float(np.quantile(lengths, 0.35)) if lengths.size else 0.0
    for edge in edges:
        road_class = (
            'PRIMARY' if edge['length'] >= primary_cut
            else ('SECONDARY' if edge['length'] >= secondary_cut else 'LOCAL')
        )
        profile = ROAD_CLASSES[road_class]
        edge['road_class'] = road_class
        edge['lanes'] = int(profile['lanes'])
        edge['width'] = float(road_width) * float(profile['width_scale'])
    intersections = [
        node for node in nodes
        if node['intersection']
    ]
    return {
        'schema': 1,
        'tolerance': float(tolerance),
        'nodes': nodes,
        'edges': edges,
        'intersections': intersections,
        'stats': {
            'nodes': len(nodes),
            'edges': len(edges),
            'intersections': len(intersections),
            'length': float(lengths.sum()) if lengths.size else 0.0,
            'classes': {
                name: sum(1 for edge in edges if edge['road_class'] == name)
                for name in ROAD_CLASSES
            },
        },
    }


def _box(vertices, faces, material_indices, center, size, material_index):
    cx, cy, cz = center
    sx, sy, sz = size
    start = len(vertices)
    for x, y, z in (
        (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
        (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
    ):
        vertices.append((cx + x * sx / 2.0, cy + y * sy / 2.0, cz + z * sz / 2.0))
    for face in (
        (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
    ):
        faces.append(tuple(start + index for index in face))
        material_indices.append(material_index)


def _signal_mesh(nodes, sampler):
    vertices = []
    faces = []
    material_indices = []
    for node in nodes:
        base = np.asarray([node['x'], node['y']], dtype=np.float64)
        z = float(sampler(np.asarray([base]))) if sampler is not None else 0.0
        _box(vertices, faces, material_indices,
             (node['x'], node['y'], z + 2.9), (0.16, 0.16, 5.8), 0)
        _box(vertices, faces, material_indices,
             (node['x'], node['y'] + 0.8, z + 5.35), (2.1, 0.32, 0.52), 1)
        for offset, material in ((-0.62, 2), (0.0, 3), (0.62, 4)):
            _box(vertices, faces, material_indices,
                 (node['x'] + offset, node['y'] + 0.64, z + 5.35),
                 (0.36, 0.12, 0.36), material)
    return vertices, faces, material_indices


def _material(name, rgba, emission=0.0):
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.diffuse_color = tuple(rgba)
    shader = material.node_tree.nodes.get('Principled BSDF')
    if shader is not None:
        shader.inputs['Base Color'].default_value = tuple(rgba)
        if emission > 0.0:
            if 'Emission Color' in shader.inputs:
                shader.inputs['Emission Color'].default_value = tuple(rgba)
            if 'Emission Strength' in shader.inputs:
                shader.inputs['Emission Strength'].default_value = emission
    return material


def clear_road_graph():
    for obj in list(bpy.data.objects):
        if obj.get(GRAPH_TAG) or obj.get(SIGNAL_TAG):
            kind = obj.type
            data = obj.data if kind in {'MESH', 'CURVE'} else None
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and data.users == 0:
                if kind == 'MESH':
                    bpy.data.meshes.remove(data)
                elif kind == 'CURVE':
                    bpy.data.curves.remove(data)


def record_road_graph(scene, settings, routes, sampler=None):
    clear_road_graph()
    tolerance = float(getattr(settings, 'road_graph_join_tolerance', 8.0))
    graph = build_graph(routes, tolerance, float(settings.plan_road_width))
    collection = bpy.data.collections.get(GRAPH_COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(GRAPH_COLLECTION)
        scene.collection.children.link(collection)
    data_obj = bpy.data.objects.new(GRAPH_DATA_OBJECT, None)
    data_obj.empty_display_type = 'CIRCLE'
    data_obj.empty_display_size = max(tolerance, 1.0)
    data_obj[GRAPH_TAG] = True
    data_obj['cf_plan_layout'] = True
    data_obj['cf_road_graph_json'] = json.dumps(graph, ensure_ascii=False, sort_keys=True)
    data_obj['cf_plan_kind'] = 'road_graph'
    mark_object(data_obj, ROLE_ROAD, source_module='city_forge.road_graph', stage='layout')
    collection.objects.link(data_obj)
    signal_count = 0
    if getattr(settings, 'road_signal_enabled', True) and graph['intersections']:
        maximum = max(0, int(getattr(settings, 'road_signal_max', 128)))
        signal_nodes = graph['intersections'][:maximum]
        vertices, faces, indices = _signal_mesh(signal_nodes, sampler)
        if vertices:
            mesh = bpy.data.meshes.new(SIGNAL_OBJECT)
            mesh.from_pydata(vertices, [], faces)
            mesh.validate()
            mesh.update()
            for material in (
                _material('CF_Signal_Pole', (0.08, 0.09, 0.10, 1.0)),
                _material('CF_Signal_Housing', (0.03, 0.035, 0.04, 1.0)),
                _material('CF_Signal_Red', (0.75, 0.05, 0.03, 1.0), 2.0),
                _material('CF_Signal_Yellow', (0.85, 0.55, 0.03, 1.0), 1.0),
                _material('CF_Signal_Green', (0.04, 0.68, 0.18, 1.0), 2.0),
            ):
                mesh.materials.append(material)
            mesh.polygons.foreach_set('material_index', np.asarray(indices, dtype=np.int32))
            mesh.update()
            signal_obj = bpy.data.objects.new(SIGNAL_OBJECT, mesh)
            signal_obj[SIGNAL_TAG] = True
            signal_obj['cf_plan_layout'] = True
            signal_obj['cf_plan_kind'] = 'road_signal'
            mark_object(signal_obj, ROLE_ROAD,
                        source_module='city_forge.road_graph', stage='layout')
            collection.objects.link(signal_obj)
            signal_count = len(signal_nodes)
    settings.road_graph_info = (
        f"道路图：节点 {graph['stats']['nodes']}，边 {graph['stats']['edges']}，"
        f"交叉口 {graph['stats']['intersections']}，信号灯 {signal_count}"
    )
    update_stage(
        scene, 'roads',
        nodes=int(graph['stats']['nodes']),
        edges=int(graph['stats']['edges']),
        intersections=int(graph['stats']['intersections']),
        signals=int(signal_count),
    )
    return graph
