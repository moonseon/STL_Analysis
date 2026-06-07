#!/usr/bin/env python
"""Batch STL geometry summary.

Place .stl files in this folder or in ./data, then run:

    python analyze_stl.py

Results are written to ./results/stl_summary.csv.
"""

from __future__ import annotations

import argparse
import csv
import math
import struct
from pathlib import Path


def _is_binary_stl(path: Path) -> bool:
    size = path.stat().st_size
    if size < 84:
        return False
    with path.open("rb") as f:
        f.seek(80)
        triangle_count = struct.unpack("<I", f.read(4))[0]
    return 84 + triangle_count * 50 == size


def _read_binary_stl(path: Path) -> list[tuple[tuple[float, float, float], ...]]:
    triangles: list[tuple[tuple[float, float, float], ...]] = []
    with path.open("rb") as f:
        f.seek(80)
        triangle_count = struct.unpack("<I", f.read(4))[0]
        for _ in range(triangle_count):
            record = f.read(50)
            if len(record) != 50:
                raise ValueError("Unexpected end of binary STL record")
            values = struct.unpack("<12fH", record)
            triangles.append(
                (
                    (values[3], values[4], values[5]),
                    (values[6], values[7], values[8]),
                    (values[9], values[10], values[11]),
                )
            )
    return triangles


def _read_ascii_stl(path: Path) -> list[tuple[tuple[float, float, float], ...]]:
    triangles: list[tuple[tuple[float, float, float], ...]] = []
    current: list[tuple[float, float, float]] = []
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) == 4 and parts[0].lower() == "vertex":
                current.append((float(parts[1]), float(parts[2]), float(parts[3])))
                if len(current) == 3:
                    triangles.append((current[0], current[1], current[2]))
                    current = []
    return triangles


def read_stl(path: Path) -> list[tuple[tuple[float, float, float], ...]]:
    if _is_binary_stl(path):
        return _read_binary_stl(path)
    return _read_ascii_stl(path)


def _sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a: tuple[float, float, float]) -> float:
    return math.sqrt(_dot(a, a))


def summarize_stl(path: Path) -> dict[str, float | int | str]:
    triangles = read_stl(path)
    if not triangles:
        raise ValueError("No triangles found")

    points = [point for triangle in triangles for point in triangle]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    zs = [p[2] for p in points]

    surface_area = 0.0
    signed_volume = 0.0
    for a, b, c in triangles:
        surface_area += 0.5 * _norm(_cross(_sub(b, a), _sub(c, a)))
        signed_volume += _dot(a, _cross(b, c)) / 6.0

    z_mean = sum(zs) / len(zs)
    z_variance = sum((z - z_mean) ** 2 for z in zs) / len(zs)

    return {
        "file": path.name,
        "triangles": len(triangles),
        "vertices_counted": len(points),
        "x_min": min(xs),
        "x_max": max(xs),
        "y_min": min(ys),
        "y_max": max(ys),
        "z_min": min(zs),
        "z_max": max(zs),
        "width_x": max(xs) - min(xs),
        "depth_y": max(ys) - min(ys),
        "height_z": max(zs) - min(zs),
        "surface_area": surface_area,
        "signed_volume": signed_volume,
        "absolute_volume": abs(signed_volume),
        "z_mean": z_mean,
        "z_std": math.sqrt(z_variance),
    }


def find_stl_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    return sorted(input_path.rglob("*.stl"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize STL geometry into a CSV file.")
    parser.add_argument(
        "input",
        nargs="?",
        default=".",
        help="STL file or folder to scan. Defaults to the current folder.",
    )
    parser.add_argument(
        "--output",
        default="results/stl_summary.csv",
        help="Output CSV path. Defaults to results/stl_summary.csv.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    stl_files = find_stl_files(input_path)

    if not stl_files:
        print(f"No .stl files found under: {input_path.resolve()}")
        return 1

    rows = []
    for stl_file in stl_files:
        try:
            rows.append(summarize_stl(stl_file))
            print(f"OK  {stl_file}")
        except Exception as exc:
            print(f"ERR {stl_file}: {exc}")

    if not rows:
        return 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with output_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} row(s) to {output_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
