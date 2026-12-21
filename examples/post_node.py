"""A composite joint: one post, four beams, a dozen processings.

Where `starter_t_butt.py` is the smallest joint that runs, this is what a
bigger one can look like - one `Joint` that owns a whole node and drives the
BTLx processing catalog directly, instead of four pairwise joints that know
nothing of each other. Open it with `post_node.fixture.json`: a 280 x 280
post, three 140 x 240 beams meeting it at one level, and a 140 x 160 brace
climbing into it from below.

Each face of the post gets a different connection, and the post itself gets
two more processings at its ends:

- east: a `Tenon` into a `Mortise`, pinned by a `Drilling` through both.
- west: a `DovetailTenon` slid sideways into a `DovetailMortise`.
- north: a shallow `Pocket` housing with a `JackRafterCut` beam end, and a
  steel knife plate - a `Slot` in the beam, a thin `Pocket` in the post,
  `Drilling`s for its dowels.
- south: the brace's `StepJoint` into a `StepJointNotch`, each with a small
  tenon and mortise to keep it in plane.
- foot: a `Slot` for a base shoe's plate, and dowel `Drilling`s across it.
- top: a `DoubleCut` that weathers the post's end grain into a ridge.

The cross sections are what make room for all of it: the east mortise, the
west socket and the north housing and plate share the post's section at
z=1600 without meeting, and the brace lands far enough below them that its
notch stays clear.

Things worth trying:

- Untick "Reference sides" in the viewport's panel: with five beams, their
  thirty labels sit right on the node.
- Raise `tenon_depth` past 135 and the east mortise breaks into the knife
  plate's pocket - nothing here checks that two processings stay apart.
- The amber marks are `debug.show()` calls: the peg's axis and one of the
  cap's planes. Add your own anywhere in `add_features()`.
- Drop `west_beam` to z=1400 in the Fixture and watch its dovetail and the
  socket in the post follow it.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from compas.geometry import Box
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.geometry import intersection_line_plane
from compas_brep import Brep
from compas_timber.connections import Joint
from compas_timber.connections.solver import JointTopology
from compas_timber.connections.utilities import beam_ref_side_incidence
from compas_timber.connections.utilities import beam_ref_side_incidence_with_vector
from compas_timber.connections.utilities import point_centerline_towards_joint
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import DoubleCut
from compas_timber.fabrication import DovetailMortise
from compas_timber.fabrication import DovetailTenon
from compas_timber.fabrication import Drilling
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import Mortise
from compas_timber.fabrication import Pocket
from compas_timber.fabrication import Slot
from compas_timber.fabrication import StepJoint
from compas_timber.fabrication import StepJointNotch
from compas_timber.fabrication import Tenon
from compas_timber.geometry import brep_union_first

import debug

if TYPE_CHECKING:
    from compas_timber.elements import Beam


class LocalTenon(Tenon):
    """`Tenon`, with its volume trimmed in the beam's own coordinates.

    shortcut: compas_timber 3.0.2 moves the tenon volume into the
    beam's local space and then trims it with `beam.ref_sides`, which are
    still in model space - so on any beam away from the origin the tenon is
    trimmed to nothing and only the shoulder cut is left. Square tenons only
    (no fillet). Use `Tenon` again once upstream localizes those frames.
    """

    def apply(self, geometry: Brep, beam: Beam) -> Brep:
        to_local = beam.transformation_to_local()
        geometry.trim(Plane.from_frame(self.frame_from_params_and_beam(beam)).transformed(to_local))
        volume = self.volume_from_params_and_beam(beam).transformed(to_local)
        for side in beam.ref_sides[:4]:
            try:
                volume = volume.trimmed(side.transformed(to_local))
            except Exception:  # noqa: BLE001 - as upstream: a side the tenon doesn't reach has nothing to trim
                pass
        return brep_union_first(geometry, volume)


def facing_side(beam: Beam, other: Beam) -> int:
    """The index of `other`'s long side that faces `beam`."""
    incidence = beam_ref_side_incidence(beam, other, ignore_ends=True)
    return min(incidence, key=incidence.get)


class PostNodeJoint(Joint):
    """Joins four beams to the four faces of a post, each a different way.

    Deliberately written for this Fixture's arrangement - beams square to the
    post's faces, the brace in the plane of one - rather than for every
    node. It omits `restore_elements_from_keys()` and
    `_set_unset_attributes()`, which a joint needs to survive serialization
    but not to run in the live loop.
    """

    SUPPORTED_TOPOLOGY = JointTopology.TOPO_UNKNOWN

    @property
    def __data__(self) -> dict:
        data = super().__data__
        data.update(
            tenon_depth=self.tenon_depth,
            peg_diameter=self.peg_diameter,
            housing_depth=self.housing_depth,
            plate_thickness=self.plate_thickness,
            plate_depth=self.plate_depth,
            dowel_diameter=self.dowel_diameter,
            step_depth=self.step_depth,
            cap_pitch=self.cap_pitch,
        )
        return data

    def __init__(
        self,
        post: Beam | None = None,
        east_beam: Beam | None = None,
        west_beam: Beam | None = None,
        north_beam: Beam | None = None,
        south_brace: Beam | None = None,
        tenon_depth: float = 100.0,
        peg_diameter: float = 24.0,
        housing_depth: float = 20.0,
        plate_thickness: float = 12.0,
        plate_depth: float = 160.0,
        dowel_diameter: float = 16.0,
        step_depth: float = 40.0,
        cap_pitch: float = 30.0,
        **kwargs: object,
    ) -> None:
        super().__init__(elements=(post, east_beam, west_beam, north_beam, south_brace), **kwargs)
        self.tenon_depth = tenon_depth
        self.peg_diameter = peg_diameter
        self.housing_depth = housing_depth
        self.plate_thickness = plate_thickness
        self.plate_depth = plate_depth
        self.dowel_diameter = dowel_diameter
        self.step_depth = step_depth
        self.cap_pitch = cap_pitch

    @property
    def post(self) -> Beam:
        return self.elements[0]

    @property
    def east_beam(self) -> Beam:
        return self.elements[1]

    @property
    def west_beam(self) -> Beam:
        return self.elements[2]

    @property
    def north_beam(self) -> Beam:
        return self.elements[3]

    @property
    def south_brace(self) -> Beam:
        return self.elements[4]

    def add_extensions(self) -> None:
        """Run the brace's blank through the post, so the `StepJoint` has material to shape.

        The three level beams already start on the post's axis, which is
        further in than any of their processings reach.
        """
        far_side = self.post.opp_side(facing_side(self.south_brace, self.post))
        start, end = self.south_brace.extension_to_plane(far_side)
        self.south_brace.add_blank_extension(start, end, self.guid)

    def add_features(self) -> None:
        """Every processing of the node, one connection at a time."""
        self._tenon_and_pinned_mortise()
        self._dovetail()
        self._housing_and_knife_plate()
        self._step_joint()
        self._base_shoe()
        self._weathered_top()

    def _add(self, beam: Beam, *features: object) -> None:
        beam.add_features(list(features))
        self.features.extend(features)

    # -- east ---------------------------------------------------------------

    def _tenon_and_pinned_mortise(self) -> None:
        """A tenon `tenon_depth` long into a mortise, with a peg across both."""
        beam, post = self.east_beam, self.post
        post_side = facing_side(beam, post)
        beam_side = facing_side(post, beam)
        width, height = beam.get_dimensions_relative_to_side(beam_side)

        tenon = LocalTenon.from_plane_and_beam(
            plane=post.ref_sides[post_side],
            beam=beam,
            length=height,
            width=width / 2,
            height=self.tenon_depth,
            # Square: `LocalTenon` does no fillet (and compas_occ cannot fillet one in this pin).
            shape="square",
            ref_side_index=beam_side,
        )
        mortise = Mortise.from_frame_and_beam(
            frame=tenon.frame_from_params_and_beam(beam),
            beam=post,
            length=tenon.length,
            width=tenon.width,
            depth=tenon.height,
            shape=tenon.shape,
            ref_side_index=post_side,
        )

        # Halfway along the tenon, square across it: one hole, bored through post and tenon alike.
        face = post.ref_sides[post_side]
        middle = Point(*intersection_line_plane(beam.centerline, Plane.from_frame(face))) - face.normal * (
            self.tenon_depth / 2
        )
        across = beam.frame.yaxis * post.width
        peg = Line(middle - across, middle + across)
        debug.show(peg, label="east: peg")

        self._add(beam, tenon, Drilling.from_line_and_element(peg, beam, self.peg_diameter))
        self._add(post, mortise, Drilling.from_line_and_element(peg, post, self.peg_diameter))

    # -- west ---------------------------------------------------------------

    def _dovetail(self) -> None:
        """A dovetail sized for a 15 degree cutter, slid in from the post's south edge.

        The tool arithmetic is compas_timber's own `TDovetailJoint`'s: the
        cutter's angle and height set the flank and depth, its top radius the
        rounding.
        """
        beam, post = self.west_beam, self.post
        post_side = facing_side(beam, post)
        # The dovetail's length runs along the post face's y-axis, pointing the way the beam does.
        toward = point_centerline_towards_joint(beam, post)
        along = post.ref_sides[post_side].yaxis
        if toward.dot(along) < 0:
            along = -along
        incidence = beam_ref_side_incidence_with_vector(beam, along, ignore_ends=True)
        beam_side = min(incidence, key=incidence.get)
        width, height = beam.get_dimensions_relative_to_side(beam_side)

        tool_angle, tool_diameter, tool_height = 15.0, width / 3, width / 3
        top_radius = tool_diameter / 2 - tool_height * math.tan(math.radians(tool_angle))

        tenon = DovetailTenon.from_plane_and_beam(
            plane=post.ref_sides[post_side],
            beam=beam,
            length=height / 2,
            width=width / 3,
            height=tool_height,
            cone_angle=10.0,
            flank_angle=tool_angle,
            shape="radius",
            shape_radius=top_radius,
            ref_side_index=beam_side,
        )
        mortise = DovetailMortise.from_frame_and_beam(
            frame=tenon.frame_from_params_and_beam(beam),
            beam=post,
            length=tenon.length,
            width=tenon.width,
            depth=tenon.height,
            cone_angle=tenon.cone_angle,
            flank_angle=tenon.flank_angle,
            shape=tenon.shape,
            shape_radius=tenon.shape_radius,
            ref_side_index=post_side,
        )
        self._add(beam, tenon)
        self._add(post, mortise)

    # -- north --------------------------------------------------------------

    def _housing_and_knife_plate(self) -> None:
        """The beam sits in a `housing_depth` housing, held by a hidden steel plate.

        The plate is `plate_depth` deep on either side of the housing's
        floor: a `Slot` in the beam's end, a thin `Pocket` in the post - a
        pocket is a slot that need not start at an end - and two dowels
        through the beam.
        """
        beam, post = self.north_beam, self.post
        face = post.ref_sides[facing_side(beam, post)]
        entry = Point(*intersection_line_plane(beam.centerline, Plane.from_frame(face)))
        inward = -face.normal
        floor = entry + inward * self.housing_depth

        housing_center = entry + inward * (self.housing_depth / 2)
        housing = self._box_along(beam, housing_center, beam.width, beam.height, self.housing_depth)
        end_cut = JackRafterCut.from_plane_and_beam(Plane(floor, inward), beam)

        plate_height = beam.height / 2
        plate_in_post = self._box_along(
            beam, floor + inward * (self.plate_depth / 2), self.plate_thickness, plate_height, self.plate_depth
        )
        # A Slot is measured from the end of the blank, which starts on the post's axis.
        slot_depth = beam.centerline.start.distance_to_point(floor) + self.plate_depth
        plate = Plane(beam.centerline.start, beam.frame.yaxis)
        slot = Slot.from_plane_and_beam(plate, beam, slot_depth, self.plate_thickness)

        dowels = []
        for along in (self.plate_depth / 3, 2 * self.plate_depth / 3):
            center = floor - inward * along
            dowel = Line(center - beam.frame.yaxis * beam.width, center + beam.frame.yaxis * beam.width)
            dowels.append(Drilling.from_line_and_element(dowel, beam, self.dowel_diameter))

        self._add(beam, end_cut, slot, *dowels)
        self._add(
            post,
            Pocket.from_volume_and_element(housing.to_polyhedron(), post),
            Pocket.from_volume_and_element(plate_in_post.to_polyhedron(), post),
        )

    @staticmethod
    def _box_along(beam: Beam, center: Point, across: float, up: float, deep: float) -> Box:
        """A box square to `beam`: `across` its width, `up` its height, `deep` along its axis."""
        return Box(across, up, deep, Frame(center, beam.frame.yaxis, beam.frame.zaxis))

    # -- south --------------------------------------------------------------

    def _step_joint(self) -> None:
        """The brace bears on a `step_depth` step, a small tenon keeping it in plane.

        Indices and the notch's arithmetic follow compas_timber's own
        `TStepJoint`.
        """
        brace, post = self.south_brace, self.post
        post_side = facing_side(brace, post)
        face = post.ref_sides[post_side]
        incidence = beam_ref_side_incidence_with_vector(brace, face.normal, ignore_ends=True)
        brace_side = max(incidence, key=incidence.get)
        brace_width, brace_height = brace.get_dimensions_relative_to_side(brace_side)
        post_width, _ = post.get_dimensions_relative_to_side(post_side)

        step = StepJoint.from_plane_and_beam(
            face, brace, step_depth=self.step_depth, heel_depth=0.0, ref_side_index=brace_side
        )
        notch = StepJointNotch.from_plane_and_beam(
            brace.ref_sides[brace_side],
            post,
            start_y=(post_width - brace_width) / 2,
            notch_width=brace_width,
            step_depth=self.step_depth,
            heel_depth=0.0,
            strut_height=brace_height,
            ref_side_index=post_side,
        )
        step.add_tenon(brace_width / 4, self.step_depth)
        notch.add_mortise(brace_width / 4, self.step_depth)
        self._add(brace, step)
        self._add(post, notch)

    # -- the post's own ends --------------------------------------------------

    def _base_shoe(self) -> None:
        """A slot up the post's foot for a base shoe's plate, and two dowels across it."""
        post = self.post
        foot = post.centerline.start
        # Normal along the post's local y: along its local z, Slot reads the plane as inclination 0 and refuses it.
        plate = Plane(foot, post.frame.yaxis)
        self._add(post, Slot.from_plane_and_beam(plate, post, self.plate_depth * 2, self.plate_thickness))
        for height in (self.plate_depth * 0.6, self.plate_depth * 1.4):
            center = foot + post.frame.xaxis * height
            dowel = Line(center - plate.normal * post.width, center + plate.normal * post.width)
            self._add(post, Drilling.from_line_and_element(dowel, post, self.dowel_diameter))

    @property
    def cap_planes(self) -> list[Plane]:
        """Two planes meeting in a ridge across the post's top, `cap_pitch` off level each.

        Normals point down and in, into the timber the cut keeps - the
        opposite of a `JackRafterCut`'s plane.
        """
        post = self.post
        up = post.frame.xaxis
        # A hair below the end: a ridge riding the top edge never crosses the post, and DoubleCut refuses it.
        ridge = post.centerline.end - up * 1.0
        pitch = math.radians(self.cap_pitch)
        planes = []
        for side in (1, -1):
            normal = -(up * math.cos(pitch) + post.frame.zaxis * (side * math.sin(pitch)))
            planes.append(Plane(ridge, Vector(*normal)))
        debug.show(planes[0], label="cap: plane")
        return planes

    def _weathered_top(self) -> None:
        """The post's end grain cut to a ridge, so rain runs off rather than in."""
        self._add(self.post, DoubleCut.from_planes_and_beam(self.cap_planes, self.post))
