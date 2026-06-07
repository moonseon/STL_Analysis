from __future__ import annotations

import csv
import json
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from analyze_stl import read_stl, summarize_stl
from slice_stl import build_polylines, extract_segments, polyline_length, write_outputs


ROOT = Path(__file__).resolve().parent
STL_DIR = ROOT / "STL DATA"
RESULTS_DIR = ROOT / "results"


def safe_value(value: float) -> str:
    return f"{value:g}".replace("-", "m").replace(".", "p")


def list_stl_files() -> list[Path]:
    STL_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(STL_DIR.glob("*.stl"))


def bounds_for(triangles):
    points = [point for triangle in triangles for point in triangle]
    return {
        "x": [min(p[0] for p in points), max(p[0] for p in points)],
        "y": [min(p[1] for p in points), max(p[1] for p in points)],
        "z": [min(p[2] for p in points), max(p[2] for p in points)],
    }


@st.cache_data(show_spinner=False)
def load_triangles(path_text: str):
    path = Path(path_text)
    triangles = read_stl(path)
    return triangles, bounds_for(triangles)


def read_csv_bytes(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def mesh_viewer_html(triangles, bounds, axis: str, value: float, top_profile) -> str:
    mesh = [[coord for point in triangle for coord in point] for triangle in triangles]
    payload = json.dumps(
        {
            "mesh": mesh,
            "bounds": bounds,
            "axis": axis,
            "value": value,
            "topProfile": top_profile,
        }
    )
    return f"""
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{
      margin: 0;
      height: 100%;
      overflow: hidden;
      background: #eef2ec;
      font-family: Arial, sans-serif;
    }}
    canvas {{
      display: block;
      width: 100%;
      height: 100%;
      cursor: grab;
    }}
    canvas:active {{ cursor: grabbing; }}
    .hint {{
      position: absolute;
      left: 12px;
      bottom: 10px;
      padding: 7px 9px;
      border: 1px solid rgba(216, 222, 215, 0.86);
      border-radius: 6px;
      background: rgba(255,255,255,0.78);
      color: #43504a;
      font-size: 12px;
    }}
  </style>
</head>
<body>
  <canvas id="viewer"></canvas>
  <div class="hint">Drag to rotate. Wheel to zoom. Green plane is the cut position.</div>
  <script>
    const data = {payload};
    const canvas = document.getElementById("viewer");
    const ctx = canvas.getContext("2d");
    const state = {{
      rotX: -0.55,
      rotZ: 0.72,
      zoom: 1,
      dragging: false,
      lastX: 0,
      lastY: 0
    }};

    function center() {{
      const b = data.bounds;
      return [(b.x[0] + b.x[1]) / 2, (b.y[0] + b.y[1]) / 2, (b.z[0] + b.z[1]) / 2];
    }}

    function span() {{
      const b = data.bounds;
      return Math.max(b.x[1] - b.x[0], b.y[1] - b.y[0], b.z[1] - b.z[0], 1);
    }}

    function rotate(point) {{
      const c = center();
      let x = point[0] - c[0];
      let y = point[1] - c[1];
      let z = point[2] - c[2];
      const cz = Math.cos(state.rotZ);
      const sz = Math.sin(state.rotZ);
      const cx = Math.cos(state.rotX);
      const sx = Math.sin(state.rotX);
      const x1 = x * cz - y * sz;
      const y1 = x * sz + y * cz;
      const y2 = y1 * cx - z * sx;
      const z2 = y1 * sx + z * cx;
      return [x1, y2, z2];
    }}

    function project(point) {{
      const rect = canvas.getBoundingClientRect();
      const r = rotate(point);
      const scale = Math.min(rect.width, rect.height) * 0.78 * state.zoom / span();
      return [rect.width / 2 + r[0] * scale, rect.height / 2 - r[1] * scale, r[2]];
    }}

    function planeCorners() {{
      const b = data.bounds;
      const v = data.value;
      if (data.axis === "x") return [[v,b.y[0],b.z[0]],[v,b.y[1],b.z[0]],[v,b.y[1],b.z[1]],[v,b.y[0],b.z[1]]];
      if (data.axis === "y") return [[b.x[0],v,b.z[0]],[b.x[1],v,b.z[0]],[b.x[1],v,b.z[1]],[b.x[0],v,b.z[1]]];
      return [[b.x[0],b.y[0],v],[b.x[1],b.y[0],v],[b.x[1],b.y[1],v],[b.x[0],b.y[1],v]];
    }}

    function drawMesh() {{
      ctx.strokeStyle = "rgba(32,44,40,0.20)";
      ctx.lineWidth = 0.7;
      const stride = Math.max(1, Math.ceil(data.mesh.length / 5200));
      for (let i = 0; i < data.mesh.length; i += stride) {{
        const t = data.mesh[i];
        const a = project([t[0], t[1], t[2]]);
        const b = project([t[3], t[4], t[5]]);
        const c = project([t[6], t[7], t[8]]);
        ctx.beginPath();
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
        ctx.lineTo(c[0], c[1]);
        ctx.closePath();
        ctx.stroke();
      }}
    }}

    function drawPlane() {{
      const corners = planeCorners().map(project);
      ctx.beginPath();
      ctx.moveTo(corners[0][0], corners[0][1]);
      for (let i = 1; i < corners.length; i++) ctx.lineTo(corners[i][0], corners[i][1]);
      ctx.closePath();
      ctx.fillStyle = "rgba(15,118,110,0.18)";
      ctx.strokeStyle = "rgba(15,118,110,0.85)";
      ctx.lineWidth = 1.5;
      ctx.fill();
      ctx.stroke();
    }}

    function drawProfile() {{
      if (!data.topProfile || data.topProfile.length < 2) return;
      ctx.strokeStyle = "#b45309";
      ctx.lineWidth = 3;
      ctx.beginPath();
      data.topProfile.forEach((point, index) => {{
        const p = project(point);
        if (index === 0) ctx.moveTo(p[0], p[1]);
        else ctx.lineTo(p[0], p[1]);
      }});
      ctx.stroke();
    }}

    function resize() {{
      const rect = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(rect.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    }}

    function draw() {{
      const rect = canvas.getBoundingClientRect();
      ctx.clearRect(0, 0, rect.width, rect.height);
      drawMesh();
      drawPlane();
      drawProfile();
    }}

    canvas.addEventListener("pointerdown", (event) => {{
      state.dragging = true;
      state.lastX = event.clientX;
      state.lastY = event.clientY;
      canvas.setPointerCapture(event.pointerId);
    }});
    canvas.addEventListener("pointermove", (event) => {{
      if (!state.dragging) return;
      state.rotZ += (event.clientX - state.lastX) * 0.008;
      state.rotX += (event.clientY - state.lastY) * 0.008;
      state.lastX = event.clientX;
      state.lastY = event.clientY;
      draw();
    }});
    canvas.addEventListener("pointerup", () => state.dragging = false);
    canvas.addEventListener("wheel", (event) => {{
      event.preventDefault();
      state.zoom = Math.min(3.2, Math.max(0.35, state.zoom * (event.deltaY > 0 ? 0.9 : 1.1)));
      draw();
    }}, {{ passive: false }});
    window.addEventListener("resize", resize);
    resize();
  </script>
</body>
</html>
"""


st.set_page_config(page_title="STL Slice Analyzer", layout="wide")
st.title("STL Slice Analyzer")

uploaded = st.sidebar.file_uploader("Add STL file", type=["stl"])
if uploaded is not None:
    STL_DIR.mkdir(parents=True, exist_ok=True)
    destination = STL_DIR / Path(uploaded.name).name
    destination.write_bytes(uploaded.getbuffer())
    st.sidebar.success(f"Imported: {destination.name}")
    load_triangles.clear()

stl_files = list_stl_files()
if not stl_files:
    st.warning("Put .stl files into the STL DATA folder or upload one from the sidebar.")
    st.stop()

selected_name = st.sidebar.selectbox("STL file", [path.name for path in stl_files])
selected_path = STL_DIR / selected_name
triangles, bounds = load_triangles(str(selected_path))

axis = st.sidebar.radio("Cutting axis", ["x", "y", "z"], horizontal=True)
axis_min, axis_max = bounds[axis]
default_value = 0.0 if axis_min <= 0 <= axis_max else (axis_min + axis_max) / 2
value = st.sidebar.slider("Cutting distance", float(axis_min), float(axis_max), float(default_value))
tolerance = st.sidebar.number_input("Tolerance", min_value=0.000001, value=0.00001, step=0.00001, format="%.6f")

summary = summarize_stl(selected_path)
summary_cols = st.columns(4)
summary_cols[0].metric("Triangles", f"{summary['triangles']:,}")
summary_cols[1].metric("X size", f"{summary['width_x']:.4g}")
summary_cols[2].metric("Y size", f"{summary['depth_y']:.4g}")
summary_cols[3].metric("Z height", f"{summary['height_z']:.4g}")

top_profile_points = []
slice_result = None
if st.sidebar.button("Extract line", type="primary"):
    segments = extract_segments(triangles, axis, value, tolerance)
    polylines = build_polylines(segments, tolerance)
    output_prefix = RESULTS_DIR / f"{selected_path.stem}_cut_{axis}{safe_value(value)}"
    write_outputs(polylines, axis, value, output_prefix, tolerance)
    top_rows = read_csv_rows(output_prefix.with_name(output_prefix.name + "_top_profile.csv"))
    top_profile_points = [[float(row["x"]), float(row["y"]), float(row["z"])] for row in top_rows]
    slice_result = {
        "segments": len(segments),
        "lines": len(polylines),
        "length": polyline_length(polylines[0]) if polylines else 0,
        "prefix": output_prefix,
        "summary_rows": read_csv_rows(output_prefix.with_name(output_prefix.name + "_summary.csv")),
    }
    st.session_state["slice_result"] = slice_result
    st.session_state["top_profile_points"] = top_profile_points
else:
    slice_result = st.session_state.get("slice_result")
    top_profile_points = st.session_state.get("top_profile_points", [])

left, right = st.columns([2, 1])
with left:
    components.html(mesh_viewer_html(triangles, bounds, axis, value, top_profile_points), height=620)

with right:
    st.subheader("Selected STL")
    st.write(selected_name)
    st.write(f"X: {bounds['x'][0]:.4g} to {bounds['x'][1]:.4g}")
    st.write(f"Y: {bounds['y'][0]:.4g} to {bounds['y'][1]:.4g}")
    st.write(f"Z: {bounds['z'][0]:.4g} to {bounds['z'][1]:.4g}")

    if slice_result:
        st.subheader("Slice Result")
        st.metric("Segments", f"{slice_result['segments']:,}")
        st.metric("Lines", f"{slice_result['lines']:,}")
        st.metric("Longest line", f"{slice_result['length']:.4f}")
        if slice_result["summary_rows"]:
            st.table(slice_result["summary_rows"])

        prefix = Path(slice_result["prefix"])
        downloads = [
            ("Summary CSV", prefix.with_name(prefix.name + "_summary.csv")),
            ("Points CSV", prefix.with_name(prefix.name + "_points.csv")),
            ("Segments CSV", prefix.with_name(prefix.name + "_segments.csv")),
            ("Top Profile CSV", prefix.with_name(prefix.name + "_top_profile.csv")),
            ("SVG Preview", prefix.with_suffix(".svg")),
        ]
        for label, path in downloads:
            if path.exists():
                st.download_button(label, read_csv_bytes(path), file_name=path.name)
    else:
        st.info("Choose axis and distance, then click Extract line.")
