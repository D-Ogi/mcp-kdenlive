"""GeoJSON-based geo computation utilities for map animation MCP tools.

Provides country bounding-box lookup from Natural Earth GeoJSON, web-mercator
zoom calculation, and smooth camera-flight arc interpolation between locations.

Uses only the Python standard library (json, math, os).  Natural Earth data
is loaded from the bundled GeoJSON shipped with the mapclip MLT filter.
"""

from __future__ import annotations

import json
import math
import os
from typing import Optional

# ---------------------------------------------------------------------------
# Module-level caches (populated on first load_ne_features call)
# ---------------------------------------------------------------------------
_ne_cache: dict[str, dict[str, dict]] = {}  # resolution → {ISO_A2 → feature}


# ---------------------------------------------------------------------------
# Path discovery
# ---------------------------------------------------------------------------

def _find_data_dir() -> str | None:
    """Auto-discover the directory containing Natural Earth GeoJSON files.

    Search order:
      1. MLT_DATA env var  -> {MLT_DATA}/mapclip/data/
      2. Craft install -> {CRAFT_ROOT}/share/mlt/mapclip/data/ (default F:/CraftRoot)
      3. Repo source tree   -> fork/mlt/src/modules/mapclip/data/
         (relative to this file's assumed workspace location)
    """
    # 1. MLT_DATA environment variable
    mlt_data = os.environ.get("MLT_DATA")
    if mlt_data:
        candidate = os.path.join(mlt_data, "mapclip", "data")
        if os.path.isdir(candidate):
            return candidate

    # 2. Craft install: CRAFT_ROOT, else the build this project uses (F:\CraftRoot)
    craft = os.path.join(os.environ.get("CRAFT_ROOT") or r"F:\CraftRoot", "share", "mlt", "mapclip", "data")
    if os.path.isdir(craft):
        return craft

    # 3. Repo source tree (walk up from this file to workspace root)
    here = os.path.dirname(os.path.abspath(__file__))
    # Expected: <workspace>/mcp-kdenlive/mcp_kdenlive/tools/geo_utils.py
    workspace = os.path.normpath(os.path.join(here, "..", "..", "..", ".."))
    repo_path = os.path.join(workspace, "fork", "mlt", "src", "modules",
                             "mapclip", "data")
    if os.path.isdir(repo_path):
        return repo_path

    return None


def _geojson_path(resolution: str = "110m",
                  data_dir: str | None = None) -> str:
    """Return full path to the Natural Earth GeoJSON file."""
    if data_dir is None:
        data_dir = _find_data_dir()
    if data_dir is None:
        raise FileNotFoundError(
            "Cannot locate Natural Earth GeoJSON data.  Set MLT_DATA env var "
            "or pass data_dir explicitly."
        )
    filename = f"ne_{resolution}_admin_0.geojson"
    path = os.path.join(data_dir, filename)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"GeoJSON not found: {path}")
    return path


# ---------------------------------------------------------------------------
# Feature loading
# ---------------------------------------------------------------------------

def load_ne_features(resolution: str = "110m",
                     data_dir: str | None = None) -> dict[str, dict]:
    """Load Natural Earth features from bundled GeoJSON.

    Returns a dict mapping ISO_A2 code (e.g. ``"PL"``, ``"US"``) to the full
    GeoJSON feature dict.  Caches the result in a module-level variable so
    subsequent calls are free.

    Parameters
    ----------
    resolution : str
        ``"110m"`` (coarse, 177 features) or ``"50m"`` (detailed, 242 features).
    data_dir : str, optional
        Explicit path to the directory containing the GeoJSON files.
        If *None*, auto-discovered via :func:`_find_data_dir`.
    """
    global _ne_cache
    cache_key = f"{resolution}:{data_dir or ''}"
    if cache_key in _ne_cache:
        return _ne_cache[cache_key]

    path = _geojson_path(resolution, data_dir)
    with open(path, "r", encoding="utf-8") as f:
        collection = json.load(f)

    features: dict[str, dict] = {}
    for feat in collection.get("features", []):
        props = feat.get("properties", {})
        iso = props.get("ISO_A2", "")
        # Skip disputed/unrecognised territories with "-99" placeholder
        if not iso or iso == "-99":
            continue
        features[iso] = feat

    _ne_cache[cache_key] = features
    return features


# ---------------------------------------------------------------------------
# Bounding-box helpers
# ---------------------------------------------------------------------------

def _geometry_bbox(geometry: dict) -> tuple[float, float, float, float]:
    """Compute (min_lon, min_lat, max_lon, max_lat) from a GeoJSON geometry.

    Handles both ``Polygon`` and ``MultiPolygon`` types.
    """
    min_lon = float("inf")
    min_lat = float("inf")
    max_lon = float("-inf")
    max_lat = float("-inf")

    geo_type = geometry["type"]
    coords = geometry["coordinates"]

    if geo_type == "Polygon":
        polygons = [coords]
    elif geo_type == "MultiPolygon":
        polygons = coords
    else:
        raise ValueError(f"Unsupported geometry type: {geo_type}")

    for polygon in polygons:
        for ring in polygon:
            for lon, lat, *_ in ring:
                if lon < min_lon:
                    min_lon = lon
                if lon > max_lon:
                    max_lon = lon
                if lat < min_lat:
                    min_lat = lat
                if lat > max_lat:
                    max_lat = lat

    return (min_lon, min_lat, max_lon, max_lat)


def get_feature_bbox(iso_code: str, resolution: str = "110m",
                     data_dir: str | None = None
                     ) -> Optional[tuple[float, float, float, float]]:
    """Get bounding box for a country by ISO 3166-1 alpha-2 code.

    Returns ``(min_lon, min_lat, max_lon, max_lat)`` or *None* if the code
    is not found.
    """
    features = load_ne_features(resolution, data_dir)
    feat = features.get(iso_code.upper())
    if feat is None:
        return None
    return _geometry_bbox(feat["geometry"])


def get_feature_center(iso_code: str, resolution: str = "110m",
                       data_dir: str | None = None
                       ) -> Optional[tuple[float, float]]:
    """Get the centre point (lon, lat) of a country's bounding box.

    Returns *None* if the ISO code is not found.
    """
    bbox = get_feature_bbox(iso_code, resolution, data_dir)
    if bbox is None:
        return None
    min_lon, min_lat, max_lon, max_lat = bbox
    return ((min_lon + max_lon) / 2.0, (min_lat + max_lat) / 2.0)


# ---------------------------------------------------------------------------
# Zoom calculation
# ---------------------------------------------------------------------------

def bbox_to_zoom(bbox: tuple[float, float, float, float],
                 width_px: int, height_px: int,
                 padding: float = 0.15) -> float:
    """Compute optimal web-mercator zoom level to fit *bbox* into a viewport.

    The standard tile-mapping formula is used::

        zoom_lon = log2(360 * width_px / (256 * lon_span))
        zoom_lat = log2(180 * height_px / (256 * lat_span))  # simplified

    The minimum of the two is taken so both axes fit.  *padding* (default
    0.15 = 15 %) is applied by expanding the span before computing zoom.
    Result is clamped to ``[1.0, 18.0]``.
    """
    min_lon, min_lat, max_lon, max_lat = bbox

    lon_span = max(abs(max_lon - min_lon), 1e-6)
    lat_span = max(abs(max_lat - min_lat), 1e-6)

    # Apply padding: expand span by padding fraction on each side
    lon_span *= (1.0 + 2.0 * padding)
    lat_span *= (1.0 + 2.0 * padding)

    # Longitude-derived zoom
    zoom_lon = math.log2(360.0 * width_px / (256.0 * lon_span))

    # Latitude-derived zoom (mercator projection stretches toward poles,
    # but for a simple approximation we use 180 degrees for the full Y range)
    zoom_lat = math.log2(180.0 * height_px / (256.0 * lat_span))

    zoom = min(zoom_lon, zoom_lat)
    return max(1.0, min(18.0, zoom))


# ---------------------------------------------------------------------------
# Haversine distance
# ---------------------------------------------------------------------------

_EARTH_RADIUS_KM = 6371.0


def haversine_distance(lat1: float, lon1: float,
                       lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres between two points on Earth."""
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = (math.sin(dlat / 2.0) ** 2
         + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2.0) ** 2)
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_KM * c


# ---------------------------------------------------------------------------
# Flight arc (zoom-out-then-zoom-in between two locations)
# ---------------------------------------------------------------------------

def compute_flight_arc(
    start_lat: float, start_lon: float, start_zoom: float,
    end_lat: float, end_lon: float, end_zoom: float,
    width_px: int = 1920, height_px: int = 1080,
    arc_strength: float = 1.0,
) -> list[dict]:
    """Compute a 3-keyframe zoom arc for a camera flight between two positions.

    Returns a list of three dicts, each with keys ``lat``, ``lon``, ``zoom``,
    ``t``::

        [0] start position   (t = 0.0)
        [1] midpoint          (t = 0.5)  -- zoomed out to show both locations
        [2] end position      (t = 1.0)

    Midpoint zoom is calculated by fitting a combined bounding box of both
    positions and then pulling back further by ``arc_strength``.
    """
    # Midpoint lat/lon (simple average)
    mid_lat = (start_lat + end_lat) / 2.0
    mid_lon = (start_lon + end_lon) / 2.0

    # Combined bounding box containing both endpoints
    combined_bbox = (
        min(start_lon, end_lon),
        min(start_lat, end_lat),
        max(start_lon, end_lon),
        max(start_lat, end_lat),
    )

    fit_zoom = bbox_to_zoom(combined_bbox, width_px, height_px)
    mid_zoom = max(1.0, fit_zoom - 0.5 * arc_strength)

    return [
        {"lat": start_lat, "lon": start_lon, "zoom": start_zoom, "t": 0.0},
        {"lat": mid_lat,   "lon": mid_lon,   "zoom": mid_zoom,   "t": 0.5},
        {"lat": end_lat,   "lon": end_lon,   "zoom": end_zoom,   "t": 1.0},
    ]


def interpolate_arc(arc: list[dict], t: float) -> dict:
    """Interpolate lat/lon/zoom at arbitrary *t* (0.0 -- 1.0) along the arc.

    Uses Hermite smooth-step for a cinematic ease-in/ease-out feel::

        t_smooth = t * t * (3 - 2 * t)

    For ``t < 0.5`` the interpolation runs between ``arc[0]`` and ``arc[1]``;
    for ``t >= 0.5`` between ``arc[1]`` and ``arc[2]``.  *t* is remapped to a
    local ``[0, 1]`` range within each half.
    """
    # Clamp
    t = max(0.0, min(1.0, t))

    # Apply smooth-step to global t
    t_smooth = t * t * (3.0 - 2.0 * t)

    if t_smooth < 0.5:
        # First half: arc[0] -> arc[1]
        local_t = t_smooth / 0.5  # remap to 0..1
        a, b = arc[0], arc[1]
    else:
        # Second half: arc[1] -> arc[2]
        local_t = (t_smooth - 0.5) / 0.5  # remap to 0..1
        a, b = arc[1], arc[2]

    return {
        "lat":  a["lat"]  + (b["lat"]  - a["lat"])  * local_t,
        "lon":  a["lon"]  + (b["lon"]  - a["lon"])  * local_t,
        "zoom": a["zoom"] + (b["zoom"] - a["zoom"]) * local_t,
        "t":    t,
    }


# ---------------------------------------------------------------------------
# Country listing
# ---------------------------------------------------------------------------

def list_available_countries(resolution: str = "110m",
                             data_dir: str | None = None) -> list[dict]:
    """Return a list of available countries with ISO code, name, and bbox.

    Each entry is a dict with keys ``iso``, ``name``, ``bbox``.  The list is
    sorted alphabetically by name.
    """
    features = load_ne_features(resolution, data_dir)
    result: list[dict] = []
    for iso, feat in features.items():
        props = feat.get("properties", {})
        name = props.get("NAME", iso)
        bbox = _geometry_bbox(feat["geometry"])
        result.append({"iso": iso, "name": name, "bbox": bbox})
    result.sort(key=lambda c: c["name"])
    return result
