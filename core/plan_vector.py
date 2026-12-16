"""矢量布局图导入：SVG / DXF 平面图转足迹建筑、道路与行人路线。"""

import math
import os
import re
import xml.etree.ElementTree as ElementTree

import numpy as np

from . import plan_layout as plan

_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _numbers(text):
    return [float(item) for item in _NUMBER.findall(text or "")]


def _flatten_cubic(p0, p1, p2, p3, segments=10):
    points = []
    for index in range(1, segments + 1):
        t = index / segments
        mt = 1.0 - t
        x = (mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0]
             + 3 * mt * t * t * p2[0] + t ** 3 * p3[0])
        y = (mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1]
             + 3 * mt * t * t * p2[1] + t ** 3 * p3[1])
        points.append((x, y))
    return points


def _flatten_arc(p0, rx, ry, rotation, large_arc, sweep, p1, segments=16):
    if rx == 0 or ry == 0:
        return [p0, p1]
    phi = math.radians(rotation)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx = (p0[0] - p1[0]) * 0.5
    dy = (p0[1] - p1[1]) * 0.5
    x1 = cos_phi * dx + sin_phi * dy
    y1 = -sin_phi * dx + cos_phi * dy
    rx, ry = abs(rx), abs(ry)
    ratio = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if ratio > 1.0:
        scale = math.sqrt(ratio)
        rx *= scale
        ry *= scale
    numerator = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    denominator = rx * rx * y1 * y1 + ry * ry * x1 * x1
    factor = 0.0 if denominator == 0 else math.sqrt(max(numerator / denominator, 0.0))
    if large_arc == sweep:
        factor = -factor
    cx1 = factor * rx * y1 / ry if ry else 0.0
    cy1 = -factor * ry * x1 / rx if rx else 0.0
    cx = cos_phi * cx1 - sin_phi * cy1 + (p0[0] + p1[0]) * 0.5
    cy = sin_phi * cx1 + cos_phi * cy1 + (p0[1] + p1[1]) * 0.5

    def angle(ux, uy, vx, vy):
        dot = (ux * vx + uy * vy) / (math.hypot(ux, uy) * math.hypot(vx, vy) + 1e-12)
        value = math.acos(max(-1.0, min(1.0, dot)))
        if ux * vy - uy * vx < 0:
            value = -value
        return value

    start_angle = angle(1.0, 0.0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    end_angle = angle(
        (x1 - cx1) / rx, (y1 - cy1) / ry,
        (-x1 - cx1) / rx, (-y1 - cy1) / ry,
    )
    if not sweep and end_angle > 0:
        end_angle -= 2 * math.pi
    elif sweep and end_angle < 0:
        end_angle += 2 * math.pi
    points = []
    for index in range(1, segments + 1):
        theta = start_angle + (end_angle - start_angle) * index / segments
        x = cx + rx * math.cos(theta) * cos_phi - ry * math.sin(theta) * sin_phi
        y = cy + rx * math.cos(theta) * sin_phi + ry * math.sin(theta) * cos_phi
        points.append((x, y))
    return points


def _parse_path_d(text):
    tokens = re.findall(
        r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?",
        text or "",
    )
    subpaths = []
    current = []
    position = (0.0, 0.0)
    start = (0.0, 0.0)
    command = None
    index = 0

    def take(count):
        nonlocal index
        values = [float(item) for item in tokens[index:index + count]]
        index += count
        return values

    def is_command(token):
        return len(token) == 1 and token.isalpha()

    while index < len(tokens):
        token = tokens[index]
        if is_command(token):
            command = token
            index += 1
            if command in "Zz":
                if current:
                    subpaths.append((current, True))
                    current = []
                position = start
                continue
        if command is None:
            break
        try:
            if command in "Mm":
                x, y = take(2)
                if command == "m":
                    x += position[0]
                    y += position[1]
                if current:
                    subpaths.append((current, False))
                current = [(x, y)]
                position = start = (x, y)
                command = "L" if command == "M" else "l"
            elif command in "Ll":
                x, y = take(2)
                if command == "l":
                    x += position[0]
                    y += position[1]
                current.append((x, y))
                position = (x, y)
            elif command in "Hh":
                x = take(1)[0]
                if command == "h":
                    x += position[0]
                current.append((x, position[1]))
                position = (x, position[1])
            elif command in "Vv":
                y = take(1)[0]
                if command == "v":
                    y += position[1]
                current.append((position[0], y))
                position = (position[0], y)
            elif command in "Cc":
                values = take(6)
                if command == "c":
                    values = [
                        values[0] + position[0], values[1] + position[1],
                        values[2] + position[0], values[3] + position[1],
                        values[4] + position[0], values[5] + position[1],
                    ]
                p1 = (values[0], values[1])
                p2 = (values[2], values[3])
                p3 = (values[4], values[5])
                current.extend(_flatten_cubic(position, p1, p2, p3))
                position = p3
            elif command in "SsQq":
                values = take(4)
                if command in "sq":
                    values = [
                        values[0] + position[0], values[1] + position[1],
                        values[2] + position[0], values[3] + position[1],
                    ]
                p1 = (
                    position[0] * 2 - (current[-2][0] if len(current) > 1 else position[0]),
                    position[1] * 2 - (current[-2][1] if len(current) > 1 else position[1]),
                )
                p2 = (values[0], values[1])
                p3 = (values[2], values[3])
                current.extend(_flatten_cubic(position, p1, p2, p3))
                position = p3
            elif command in "Tt":
                x, y = take(2)
                if command == "t":
                    x += position[0]
                    y += position[1]
                current.append((x, y))
                position = (x, y)
            elif command in "Aa":
                values = take(7)
                end = (values[5], values[6])
                if command == "a":
                    end = (end[0] + position[0], end[1] + position[1])
                current.extend(_flatten_arc(
                    position, values[0], values[1], values[2],
                    bool(values[3]), bool(values[4]), end,
                ))
                position = end
        except (ValueError, IndexError):
            break
    if current:
        subpaths.append((current, False))
    return subpaths


def _element_points(element):
    tag = element.tag.split("}")[-1]
    if tag == "path":
        return _parse_path_d(element.get("d", ""))
    if tag == "polygon":
        values = _numbers(element.get("points", ""))
        points = list(zip(values[0::2], values[1::2]))
        return [(points, True)] if len(points) >= 3 else []
    if tag == "polyline":
        values = _numbers(element.get("points", ""))
        points = list(zip(values[0::2], values[1::2]))
        return [(points, False)] if len(points) >= 2 else []
    if tag == "line":
        try:
            x1 = float(element.get("x1", 0))
            y1 = float(element.get("y1", 0))
            x2 = float(element.get("x2", 0))
            y2 = float(element.get("y2", 0))
        except ValueError:
            return []
        return [([(x1, y1), (x2, y2)], False)]
    if tag == "rect":
        try:
            x = float(element.get("x", 0))
            y = float(element.get("y", 0))
            width = float(element.get("width", 0))
            height = float(element.get("height", 0))
        except ValueError:
            return []
        if width <= 0 or height <= 0:
            return []
        points = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
        return [(points, True)]
    if tag in {"circle", "ellipse"}:
        try:
            cx = float(element.get("cx", 0))
            cy = float(element.get("cy", 0))
            rx = float(element.get("r", element.get("rx", 0)))
            ry = float(element.get("r", element.get("ry", 0)))
        except ValueError:
            return []
        if rx <= 0 or ry <= 0:
            return []
        points = [
            (cx + rx * math.cos(angle * math.pi / 12),
             cy + ry * math.sin(angle * math.pi / 12))
            for angle in range(24)
        ]
        return [(points, True)]
    return []


def _svg_transform(text):
    matrix = np.eye(3, dtype=np.float64)
    for name, argument in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", text or ""):
        values = _numbers(argument)
        op = np.eye(3, dtype=np.float64)
        if name == "matrix" and len(values) == 6:
            a, b, c, d, e, f = values
            op = np.array([[a, c, e], [b, d, f], [0, 0, 1]], dtype=np.float64)
        elif name == "translate" and values:
            op[0, 2] = values[0]
            op[1, 2] = values[1] if len(values) > 1 else 0.0
        elif name == "scale" and values:
            op[0, 0] = values[0]
            op[1, 1] = values[1] if len(values) > 1 else values[0]
        elif name == "rotate" and values:
            angle = math.radians(values[0])
            rotation = np.array([
                [math.cos(angle), -math.sin(angle), 0.0],
                [math.sin(angle), math.cos(angle), 0.0],
                [0.0, 0.0, 1.0],
            ])
            if len(values) >= 3:
                cx, cy = values[1:3]
                before = np.eye(3)
                after = np.eye(3)
                before[:2, 2] = (cx, cy)
                after[:2, 2] = (-cx, -cy)
                op = before @ rotation @ after
            else:
                op = rotation
        matrix = matrix @ op
    return matrix


def parse_svg(path):
    tree = ElementTree.parse(path)
    root = tree.getroot()
    subpaths = []

    def visit(element, parent_matrix):
        matrix = parent_matrix @ _svg_transform(element.get("transform", ""))
        for points, closed in _element_points(element):
            transformed = []
            for x, y in points:
                point = matrix @ np.array([x, y, 1.0])
                transformed.append((float(point[0]), float(point[1])))
            subpaths.append((transformed, closed))
        for child in element:
            visit(child, matrix)

    visit(root, np.eye(3, dtype=np.float64))
    return subpaths


def parse_dxf(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as handle:
        lines = [line.strip() for line in handle]
    pairs = []
    for index in range(0, len(lines) - 1, 2):
        pairs.append((lines[index], lines[index + 1]))
    entities = []
    active = None
    current = None
    for code, value in pairs:
        if code == "0":
            if current is not None:
                entities.append(current)
                current = None
            name = value.upper()
            if name == "SECTION":
                active = "SECTION_HEADER"
            elif name == "ENDSEC":
                active = None
            elif name in {"LWPOLYLINE", "POLYLINE", "LINE", "CIRCLE", "VERTEX", "SEQEND"}:
                current = {"type": name, "pairs": []}
            else:
                current = None if active != "ENTITIES" else {"type": name, "pairs": []}
            continue
        if code == "2" and value.upper() == "ENTITIES":
            active = "ENTITIES"
            continue
        if current is not None:
            current["pairs"].append((code, value))
    if current is not None:
        entities.append(current)

    subpaths = []
    polyline = None
    polyline_closed = False
    for entity in entities:
        kind = entity["type"]
        try:
            if kind == "LWPOLYLINE":
                points = []
                xs = []
                closed = False
                for code, value in entity["pairs"]:
                    if code == "10":
                        xs.append((float(value), None))
                    elif code == "20" and xs:
                        x, _ = xs.pop()
                        points.append((x, float(value)))
                    elif code == "70":
                        closed = bool(int(float(value)) & 1)
                if len(points) >= 2:
                    subpaths.append((points, closed and len(points) >= 3))
            elif kind == "POLYLINE":
                polyline = []
                for code, value in entity["pairs"]:
                    if code == "70":
                        polyline_closed = bool(int(float(value)) & 1)
            elif kind == "VERTEX" and polyline is not None:
                x = y = None
                for code, value in entity["pairs"]:
                    if code == "10":
                        x = float(value)
                    elif code == "20":
                        y = float(value)
                if x is not None and y is not None:
                    polyline.append((x, y))
            elif kind == "SEQEND" and polyline:
                if len(polyline) >= 2:
                    subpaths.append((polyline, polyline_closed and len(polyline) >= 3))
                polyline = None
            elif kind == "LINE":
                x1 = y1 = x2 = y2 = 0.0
                for code, value in entity["pairs"]:
                    if code == "10":
                        x1 = float(value)
                    elif code == "20":
                        y1 = float(value)
                    elif code == "11":
                        x2 = float(value)
                    elif code == "21":
                        y2 = float(value)
                subpaths.append(([(x1, y1), (x2, y2)], False))
            elif kind == "CIRCLE":
                cx = cy = radius = 0.0
                for code, value in entity["pairs"]:
                    if code == "10":
                        cx = float(value)
                    elif code == "20":
                        cy = float(value)
                    elif code == "40":
                        radius = float(value)
                if radius > 0:
                    points = [
                        (cx + radius * math.cos(angle * math.pi / 12),
                         cy + radius * math.sin(angle * math.pi / 12))
                        for angle in range(24)
                    ]
                    subpaths.append((points, True))
        except ValueError:
            continue
    if polyline and len(polyline) >= 2:
        subpaths.append((polyline, False))
    return subpaths


def parse_file(path):
    if path.lower().endswith('.svg'):
        return parse_svg(path)
    if path.lower().endswith('.dxf'):
        return parse_dxf(path)
    raise ValueError("仅支持 .svg 与 .dxf 文件")


def _transform(subpaths, fit_bounds=None, flip_y=True, offset=(0.0, 0.0)):
    all_points = [point for points, _ in subpaths for point in points]
    if not all_points:
        return []
    array = np.asarray(all_points, dtype=np.float64)
    low = array.min(axis=0)
    high = array.max(axis=0)
    scale = 1.0
    if fit_bounds is not None:
        target_w, target_h = fit_bounds
        span = np.maximum(high - low, 1e-9)
        scale = min(target_w * 0.96 / span[0], target_h * 0.96 / span[1])
    center = (low + high) * 0.5
    result = []
    for points, closed in subpaths:
        converted = []
        for x, y in points:
            px = (x - center[0]) * scale + offset[0]
            py = (y - center[1]) * scale + offset[1]
            if flip_y:
                py = -py
            converted.append((px, py))
        result.append((converted, closed))
    return result


def build_from_vector(context, settings, path):
    """读取 SVG/DXF 并在当前映射范围内生成足迹建筑、路线与道路。"""
    path = bpy_path(path)
    if not path or not os.path.isfile(path):
        raise ValueError(f"矢量文件不存在：{path or '未选择'}")
    if settings.plan_height_max < settings.plan_height_min:
        raise ValueError("最高楼高不能小于最低楼高")
    try:
        raw = parse_file(path)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"解析失败：{exc}") from exc
    if not raw:
        raise ValueError("文件中未发现可用的路径 / 轮廓元素")

    sampler, terrain_data = plan._terrain_sampler(settings)
    terrain_obj = plan._terrain_object(settings) if terrain_data is not None else None
    bounds, clip_bounds = plan.plan_bounds(context, settings, terrain_obj, terrain_data)
    xmin, xmax, ymin, ymax = bounds
    world_w = xmax - xmin
    world_h = ymax - ymin
    is_svg = path.lower().endswith('.svg')
    subpaths = _transform(
        raw,
        fit_bounds=(world_w, world_h),
        flip_y=is_svg,
        offset=((xmin + xmax) * 0.5, (ymin + ymax) * 0.5),
    )
    if not subpaths:
        raise ValueError("矢量坐标为空")

    polygons = [
        np.asarray(points, dtype=np.float64)
        for points, closed in subpaths
        if closed and len(points) >= 3
        and abs(plan._signed_area(np.asarray(points, dtype=np.float64))) > 4.0
    ]
    stretches = [
        np.asarray(points, dtype=np.float64)
        for points, closed in subpaths
        if not closed and len(points) >= 2
    ]
    low = float(settings.plan_height_min)
    high = float(settings.plan_height_max)
    rng = np.random.default_rng(int(settings.plan_seed) + 53)
    minimum_area = float(settings.plan_min_area)
    buildings = []
    skipped_outside = 0
    for polygon in polygons:
        if abs(plan._signed_area(polygon)) < minimum_area:
            continue
        if clip_bounds is not None:
            center = (float(polygon[:, 0].mean()), float(polygon[:, 1].mean()))
            if not plan._inside_bounds(center, clip_bounds, 0.5):
                skipped_outside += 1
                continue
        ground = float(sampler(polygon).min()) if sampler is not None else 0.0
        height = low + (high - low) * (0.35 + 0.4 * float(rng.random()))
        buildings.append({
            'poly': polygon,
            'height': height,
            'ground_z': ground,
        })
    clipped = []
    for line in stretches:
        if clip_bounds is not None:
            clipped.extend(plan._clip_polyline(line, clip_bounds, 0.5))
        else:
            clipped.append(line)
    chained = plan.chain_routes(clipped, max(world_w, world_h) * 0.012)
    routes = [route for route in chained if plan._route_length(route) > 5.0]
    routes.sort(key=plan._route_length, reverse=True)
    routes = routes[:60]

    scene = context.scene
    result = plan.build_plan_objects(scene, settings, buildings, routes, sampler)
    result['skipped_outside'] = skipped_outside
    info = (
        f"矢量布局（{os.path.basename(path)}）：建筑 {result['buildings']} 栋，"
        f"路线 {result['routes']} 条"
        + (f"，路灯 {result['lights']} 盏" if result['lights'] else '')
        + (f"，行道树 {result['trees']} 棵" if result['trees'] else '')
        + (f"，交叉口 {result['road_graph']['intersections']} 个"
           if result.get('road_graph') else '')
        + (f"；超出地形跳过 {skipped_outside} 栋" if skipped_outside else '')
    )
    settings.plan_info = info
    settings.status = f"矢量导入完成：{info}；可继续“③ 烘焙跟随”"
    plan.update_stage(
        scene, 'layout', source='vector', buildings=int(result['buildings']),
        routes=int(result['routes']), lights=int(result['lights']),
        trees=int(result['trees']), scale_factor=plan.plan_scale_factor(settings),
        intersections=int(result['road_graph']['intersections'])
        if result.get('road_graph') else 0,
    )
    print(f"[CityForge] {settings.status}")
    return result


def bpy_path(path):
    import bpy
    return bpy.path.abspath(path) if path else ''
