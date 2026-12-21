"""What the designer shows: beams with their features, feature volumes, planes and sides.

The design is in millimetres; the viewer shows metres, so everything is scaled by `SCALE`.
"""
from __future__ import annotations

from compas.datastructures import Mesh
from compas.geometry import Point
from compas.geometry import Scale
from compas_brep import Brep  # what compas_timber builds its beams with
from compas_timber.errors import FeatureApplicationError

#: Design units (mm) to viewer units (m)
SCALE = 0.001

#: Each beam's colour, by its position (the first role, the second)
BEAM_COLORS = ["#e1bc6a", "#8fb8de", "#9fcf8a", "#d9a0c8", "#c9a37e", "#8fd0c9"]
POINT_COLOR = "#7e57c2"
DIMENSION_COLOR = "#7e57c2"

#: Each kind of feature's colour: kind -> (label, hex)
FEATURE_COLORS = {
    "JackRafterCut": ("Cut", "#e34982"),
    "Lap": ("Lap", "#35a853"),
    "Pocket": ("Pocket", "#1fb5c9"),
}

PLANE_COLOR = "#2a78d6"

#: A quad's faces, both ways round: seen from either side
TWO_SIDED = [[0, 1, 2, 3], [3, 2, 1, 0]]
SELECTED_COLOR = "#eb6834"
SIDE_COLOR = "#eda100"
HOVER_COLOR = "#00a5c8"


def to_viewer(geometry):
    """A copy of `geometry` (a Mesh) in viewer units."""
    return geometry.transformed(Scale.from_factors([SCALE] * 3))


def feature_kind(feature):
    name = type(feature).__name__
    if name in ("JackRafterCut", "JackRafterCutProxy"):
        return "JackRafterCut"
    return getattr(feature, "PROCESSING_NAME", name)


def beam_mesh(beam, step_of=None):
    """A beam with its features applied, as a Mesh in viewer units, and the features that
    failed to apply: ``(mesh, [(feature, message)])``.

    The features are applied one by one (as ``Beam.compute_elementgeometry``), so a feature
    that fails is known.
    """
    failed = []
    geometry = Brep.from_box(beam.blank.transformed(beam.transformation_to_local()))
    for feature in beam.features:
        try:
            geometry = feature.apply(geometry, beam)
        except FeatureApplicationError as error:
            failed.append((feature, getattr(error, "message", str(error))))
        except Exception as error:
            failed.append((feature, str(error) or type(error).__name__))
    geometry = geometry.transformed(beam.modeltransformation)
    mesh = geometry.to_viewmesh()
    if isinstance(mesh, tuple):
        mesh = mesh[0]
    return to_viewer(mesh), failed


def feature_mesh(feature, beam):
    """The volume a feature removes (a cut: its plane), as a Mesh in viewer units, or None."""
    kind = feature_kind(feature)
    try:
        if kind == "JackRafterCut":
            plane = feature.plane_from_params_and_beam(beam)
            size = max(beam.width, beam.height) * 1.6
            return plane_mesh(plane, size)
        if kind == "Lap":
            volume = feature.volume_from_params_and_beam(beam)
        elif kind == "Pocket":
            volume = feature.volume_from_params_and_element(beam)
        else:
            return None
    except Exception:
        return None
    vertices, faces = volume.to_vertices_and_faces()
    return to_viewer(Mesh.from_vertices_and_faces([Point(*v) for v in vertices], faces))


def plane_mesh(plane, size, around=None):
    """A square of `size` (mm) on `plane`, in viewer units: around the point of the plane
    closest to `around` (e.g. the joint), or its own point."""
    from compas.geometry import Frame
    from compas.geometry import Plane

    frame = Frame.from_plane(plane)
    if around is not None:
        frame.point = Plane(plane.point, plane.normal).closest_point(around)
    half = size / 2
    corners = [frame.point + frame.xaxis * x + frame.yaxis * y for x, y in ((-half, -half), (half, -half), (half, half), (-half, half))]
    return to_viewer(Mesh.from_vertices_and_faces(corners, TWO_SIDED))


def side_mesh(beam, index):
    """A beam's side (0-5, as ``ref_sides``) as a Mesh in viewer units, lifted off the beam."""
    surface = beam.side_as_surface(index)
    frame = surface.frame
    lift = frame.normal * 0.5  # mm, so it doesn't z-fight the beam
    corners = [
        frame.point + lift,
        frame.point + frame.xaxis * surface.xsize + lift,
        frame.point + frame.xaxis * surface.xsize + frame.yaxis * surface.ysize + lift,
        frame.point + frame.yaxis * surface.ysize + lift,
    ]
    return to_viewer(Mesh.from_vertices_and_faces(corners, TWO_SIDED))


def plane_arrow(plane, size, around=None):
    """A line from the plane's square (as `plane_mesh`) along its normal, in viewer units."""
    from compas.geometry import Line
    from compas.geometry import Plane

    center = Plane(plane.point, plane.normal).closest_point(around) if around is not None else plane.point
    tip = center + plane.normal.unitized() * (size * 0.4)
    return Line(Point(*center).scaled(SCALE), Point(*tip).scaled(SCALE))


def axis_arrow(joint, beam):
    """A line along `beam`'s centerline, ending at the joint's end: its axis toward the joint."""
    from compas.geometry import Line

    try:
        end, _ = beam.endpoint_closest_to_point(joint.location)
    except Exception:
        return None
    line = beam.centerline
    start, stop = (line.start, line.end) if end == "end" else (line.end, line.start)
    return Line(Point(*start).scaled(SCALE), Point(*stop).scaled(SCALE))


def point_mesh(point, radius):
    """A small ball at `point` (mm), as a Mesh in viewer units."""
    from compas.geometry import Sphere

    vertices, faces = Sphere(radius, point=point).to_vertices_and_faces(u=12, v=8)
    return to_viewer(Mesh.from_vertices_and_faces(vertices, faces))


#: Fastener anchors and fasteners
ANCHOR_COLOR = "#0f9d8a"
FASTENER_COLOR = "#5f6b7a"


def anchor_glyphs(anchor, size):
    """How a fastener anchor is drawn, in viewer units: ``[(geometry, what)]``, what being
    "face", "axis", "point" or "x" (the frame's x-axis, which a fastener's pattern follows).

    A FACE anchor: a square on its frame, lifted off the face. An AXIS anchor: a line from
    where it enters, into the wood (the fastener's way) and a little out. A POINT anchor: a
    ball. Each with a short line along the frame's x-axis.
    """
    from compas.geometry import Line

    frame = anchor.frame
    kind = getattr(anchor.kind, "name", str(anchor.kind))
    origin = frame.point + frame.zaxis * 0.6
    result = []
    if kind == "FACE":
        half = size / 2
        corners = [origin + frame.xaxis * x + frame.yaxis * y for x, y in ((-half, -half), (half, -half), (half, half), (-half, half))]
        result.append((to_viewer(Mesh.from_vertices_and_faces(corners, TWO_SIDED)), "face"))
        result.append((Line(origin, origin + frame.zaxis * size * 0.5).scaled(SCALE), "axis"))
    elif kind == "AXIS":
        result.append((Line(frame.point - frame.zaxis * size * 1.5, frame.point + frame.zaxis * size * 0.5).scaled(SCALE), "axis"))
        result.append((point_mesh(frame.point, size * 0.08), "point"))
    else:
        result.append((point_mesh(frame.point, size * 0.12), "point"))
    result.append((Line(origin, origin + frame.xaxis * size * 0.6).scaled(SCALE), "x"))
    return result


def part_mesh(part):
    """A fastener part (a screw, a dowel, a plate) as a Mesh in viewer units, or None."""
    try:
        geometry = part.geometry
    except Exception:
        return None
    if geometry is None:
        return None
    try:
        mesh = geometry.to_viewmesh()
    except AttributeError:
        mesh = Brep.from_mesh(geometry).to_viewmesh() if isinstance(geometry, Mesh) else None
    if isinstance(mesh, tuple):
        mesh = mesh[0]
    return None if mesh is None else to_viewer(mesh)
