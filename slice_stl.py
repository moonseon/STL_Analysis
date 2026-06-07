#!/usr/bin/env python
"""Extract STL cross-section lines from an axis-aligned cutting plane.

Example:

    python slice_stl.py "STL DATA/bread_wireframe_STL_matched.stl" --axis x --value 0
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path

from analyze_stl import read_stl

Point = tuple[float, float, float]
Segment = tuple[Point, Point]


AXIS_INDEX = {"x": 0, "y": 1, "z": 2}
PROJECT_AXES = {
    "x": ("y", "z", 1, 2),
    "y": ("x", "z", 0, 2),
    "z": ("x", "y", 0, 1),
}


def interpolate(a: Point, b: Point, da: float, db: float) -> Point:
    t = da / (da - db)
    return (
        a[0] + t * (b[0] - a[0]),
        a[1] + t * (b[1] - a[1]),
        a[2] + t * (b[2] - a[2]),
    )


def point_key(point: Point, tolerance: float) -> tuple[int, int, int]:
    return tuple(round(coord / tolerance) for coord in point)


def unique_points(points: list[Point], tolerance: float) -> list[Point]:
    seen: dict[tuple[int, int, int], Point] = {}
    for point in points:
        seen.setdefault(point_key(point, tolerance), point)
    return list(seen.values())


def triangle_plane_segment(
    triangle: tuple[Point, Point, Point],
    axis: str,
    value: float,
    tolerance: float,
) -> Segment | None:
    idx = AXIS_INDEX[axis]
    points = list(triangle)
    distances = [point[idx] - value for point in points]
    hits: list[Point] = []

    for i in range(3):
        a = points[i]
        b = points[(i + 1) % 3]
        da = distances[i]
        db = distances[(i + 1) % 3]

        if abs(da) <= tolerance and abs(db) <= tolerance:
            hits.extend([a, b])
        elif abs(da) <= tolerance:
            hits.append(a)
        elif abs(db) <= tolerance:
            hits.append(b)
        elif da * db < 0:
            hits.append(interpolate(a, b, da, db))

    hits = unique_points(hits, tolerance)
    if len(hits) < 2:
        return None
    if len(hits) > 2:
        # Coplanar or nearly coplanar triangles can produce more than two hits.
        # Keep the longest pair so the section remains usable for line analysis.
        pairs = [(hits[i], hits[j]) for i in range(len(hits)) for j in range(i + 1, len(hits))]
        return max(pairs, key=lambda pair: distance(pair[0], pair[1]))
    if distance(hits[0], hits[1]) <= tolerance:
        return None
    return (hits[0], hits[1])


def distance(a: Point, b: Point) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def extract_segments(
    triangles: list[tuple[Point, Point, Point]],
    axis: str,
    value: float,
    tolerance: float,
) -> list[Segment]:
    segments: list[Segment] = []
    seen: set[tuple[tuple[int, int, int], tuple[int, int, int]]] = set()
    for triangle in triangles:
        segment = triangle_plane_segment(triangle, axis, value, tolerance)
        if not segment:
            continue
        a_key = point_key(segment[0], tolerance)
        b_key = point_key(segment[1], tolerance)
        segment_key = tuple(sorted((a_key, b_key)))
        if a_key == b_key or segment_key in seen:
            continue
        seen.add(segment_key)
        segments.append(segment)
    return segments


def build_polylines(segments: list[Segment], tolerance: float) -> list[list[Point]]:
    key_to_point: dict[tuple[int, int, int], Point] = {}
    adjacency: dict[tuple[int, int, int], list[tuple[int, int, int]]] = defaultdict(list)

    for a, b in segments:
        a_key = point_key(a, tolerance)
        b_key = point_key(b, tolerance)
        key_to_point.setdefault(a_key, a)
        key_to_point.setdefault(b_key, b)
        adjacency[a_key].append(b_key)
        adjacency[b_key].append(a_key)

    visited_edges: set[tuple[tuple[int, int, int], tuple[int, int, int]]] = set()
    polylines: list[list[Point]] = []

    def edge_key(a_key: tuple[int, int, int], b_key: tuple[int, int, int]):
        return tuple(sorted((a_key, b_key)))

    def walk(start_key: tuple[int, int, int]) -> list[Point]:
        line_keys = [start_key]
        current_key = start_key
        previous_key = None
        while True:
            next_key = None
            for candidate_key in adjacency[current_key]:
                candidate_edge = edge_key(current_key, candidate_key)
                if candidate_edge not in visited_edges and candidate_key != previous_key:
                    next_key = candidate_key
                    break
            if next_key is None:
                break
            visited_edges.add(edge_key(current_key, next_key))
            line_keys.append(next_key)
            previous_key, current_key = current_key, next_key
            if current_key == start_key:
                break
        return [key_to_point[key] for key in line_keys]

    endpoint_keys = [key for key, neighbors in adjacency.items() if len(neighbors) == 1]
    for start_key in endpoint_keys:
        if any(edge_key(start_key, neighbor) not in visited_edges for neighbor in adjacency[start_key]):
            line = walk(start_key)
            if len(line) >= 2:
                polylines.append(line)

    for start_key in adjacency:
        if any(edge_key(start_key, neighbor) not in visited_edges for neighbor in adjacency[start_key]):
            line = walk(start_key)
            if len(line) >= 2:
                polylines.append(line)

    return sorted(polylines, key=polyline_length, reverse=True)


def polyline_length(polyline: list[Point]) -> float:
    return sum(distance(polyline[i], polyline[i + 1]) for i in range(len(polyline) - 1))


def is_closed(polyline: list[Point], tolerance: float) -> bool:
    return len(polyline) > 2 and distance(polyline[0], polyline[-1]) <= tolerance


def write_outputs(
    polylines: list[list[Point]],
    axis: str,
    value: float,
    output_prefix: Path,
    tolerance: float,
) -> None:
    output_prefix.parent.mkdir(parents=True, exist_ok=True)
    u_name, v_name, u_idx, v_idx = PROJECT_AXES[axis]

    points_path = output_prefix.with_name(output_prefix.name + "_points.csv")
    segments_path = output_prefix.with_name(output_prefix.name + "_segments.csv")
    summary_path = output_prefix.with_name(output_prefix.name + "_summary.csv")
    top_profile_path = output_prefix.with_name(output_prefix.name + "_top_profile.csv")
    svg_path = output_prefix.with_suffix(".svg")

    with points_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["line_id", "point_index", "x", "y", "z", "section_u_axis", "section_u", "section_v_axis", "section_v"])
        for line_id, polyline in enumerate(polylines, start=1):
            for point_index, point in enumerate(polyline):
                writer.writerow([line_id, point_index, *point, u_name, point[u_idx], v_name, point[v_idx]])

    with segments_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["line_id", "segment_index", "x1", "y1", "z1", "x2", "y2", "z2", "length"])
        for line_id, polyline in enumerate(polylines, start=1):
            for segment_index in range(len(polyline) - 1):
                a = polyline[segment_index]
                b = polyline[segment_index + 1]
                writer.writerow([line_id, segment_index, *a, *b, distance(a, b)])

    with summary_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "line_id",
                "axis",
                "cut_value",
                "points",
                "segments",
                "length",
                "closed",
                "x_min",
                "x_max",
                "y_min",
                "y_max",
                "z_min",
                "z_max",
            ]
        )
        for line_id, polyline in enumerate(polylines, start=1):
            xs = [point[0] for point in polyline]
            ys = [point[1] for point in polyline]
            zs = [point[2] for point in polyline]
            writer.writerow(
                [
                    line_id,
                    axis,
                    value,
                    len(polyline),
                    max(0, len(polyline) - 1),
                    polyline_length(polyline),
                    is_closed(polyline, tolerance),
                    min(xs),
                    max(xs),
                    min(ys),
                    max(ys),
                    min(zs),
                    max(zs),
                ]
            )

    top_profile = build_top_profile(polylines, axis)
    with top_profile_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["point_index", "x", "y", "z", "section_u_axis", "section_u", "profile_length"])
        profile_length = polyline_length(top_profile) if len(top_profile) >= 2 else 0.0
        for point_index, point in enumerate(top_profile):
            writer.writerow([point_index, *point, u_name, point[u_idx], profile_length])

    write_svg(polylines, axis, value, svg_path)

    print(f"Wrote points:   {points_path.resolve()}")
    print(f"Wrote segments: {segments_path.resolve()}")
    print(f"Wrote summary:  {summary_path.resolve()}")
    print(f"Wrote top line: {top_profile_path.resolve()}")
    print(f"Wrote preview:  {svg_path.resolve()}")


def build_top_profile(polylines: list[list[Point]], axis: str, tolerance: float = 1e-5) -> list[Point]:
    if axis == "z":
        return []

    _, _, u_idx, _ = PROJECT_AXES[axis]
    best_by_u: dict[int, Point] = {}
    for point in (point for polyline in polylines for point in polyline):
        key = round(point[u_idx] / tolerance)
        current = best_by_u.get(key)
        if current is None or point[2] > current[2]:
            best_by_u[key] = point

    return [best_by_u[key] for key in sorted(best_by_u)]


def write_svg(polylines: list[list[Point]], axis: str, value: float, svg_path: Path) -> None:
    width = 1000
    height = 700
    margin = 40
    _, _, u_idx, v_idx = PROJECT_AXES[axis]
    points = [point for polyline in polylines for point in polyline]
    if not points:
        return

    u_values = [point[u_idx] for point in points]
    v_values = [point[v_idx] for point in points]
    u_min, u_max = min(u_values), max(u_values)
    v_min, v_max = min(v_values), max(v_values)
    u_span = u_max - u_min or 1.0
    v_span = v_max - v_min or 1.0
    scale = min((width - 2 * margin) / u_span, (height - 2 * margin) / v_span)

    def map_point(point: Point) -> tuple[float, float]:
        x = margin + (point[u_idx] - u_min) * scale
        y = height - margin - (point[v_idx] - v_min) * scale
        return x, y

    colors = ["#0f766e", "#2563eb", "#c2410c", "#7c3aed", "#be123c", "#4d7c0f"]
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{margin}" y="24" font-family="Arial" font-size="16" fill="#111827">cut {axis}={value}</text>',
    ]

    for line_id, polyline in enumerate(polylines, start=1):
        coords = " ".join(f"{x:.3f},{y:.3f}" for x, y in (map_point(point) for point in polyline))
        color = colors[(line_id - 1) % len(colors)]
        stroke_width = 2.2 if line_id == 1 else 1.2
        lines.append(
            f'<polyline points="{coords}" fill="none" stroke="{color}" '
            f'stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    lines.append("</svg>")
    svg_path.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cut an STL with an axis-aligned plane and extract line CSVs.")
    parser.add_argument("input", help="Input STL file.")
    parser.add_argument("--axis", choices=["x", "y", "z"], default="x", help="Cutting plane axis. Default: x")
    parser.add_argument("--value", type=float, default=0.0, help="Cutting plane value. Default: 0")
    parser.add_argument(
        "--tolerance",
        type=float,
        default=1e-5,
        help="Point merge tolerance. Increase slightly if lines are fragmented.",
    )
    parser.add_argument(
        "--output-prefix",
        default=None,
        help="Output prefix. Defaults to results/<stl_stem>_cut_<axis><value>.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    stl_path = Path(args.input)
    triangles = read_stl(stl_path)
    segments = extract_segments(triangles, args.axis, args.value, args.tolerance)
    polylines = build_polylines(segments, args.tolerance)

    if args.output_prefix:
        output_prefix = Path(args.output_prefix)
    else:
        safe_value = str(args.value).replace("-", "m").replace(".", "p")
        output_prefix = Path("results") / f"{stl_path.stem}_cut_{args.axis}{safe_value}"

    print(f"Triangles: {len(triangles)}")
    print(f"Segments:  {len(segments)}")
    print(f"Lines:     {len(polylines)}")
    write_outputs(polylines, args.axis, args.value, output_prefix, args.tolerance)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
