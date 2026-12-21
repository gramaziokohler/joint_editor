"""A Starter Joint Module: the smallest T-butt joint that genuinely runs.

Open this file in VS Code with the Joint Editor extension loaded and start
typing - every time you pause, the joint below is re-run against
`starter_t_butt.fixture.json` and the beams redraw in the browser.

Things worth trying, in rough order of interest:

- Change `setback` in the Fixture and save. The main beam's cut slides.
- Uncomment the `debug.show()` line in `add_features()`. The cutting plane
  appears in the viewport as a labelled square patch. `debug.show()` draws
  *geometry*; marking a plain value (an int, a string) reports it in the
  Problems panel instead, since drawing values is `debug.value()` and that
  is v2.
- Add a number of your own - `TAPER = 4.0` at the top of the file, or
  `self.taper = 4.0` in `__init__` - and put the cursor on it. A slider
  appears in the viewport, and dragging it rewrites that number here while the
  beams follow. A trailing comment sets its range: `TAPER = 4.0  # [0.0..12.0]`.
- Put the cursor on the `face = ...` line in `cutting_plane` instead. That
  frame is drawn in the viewport for as long as you stand there, with nothing
  added to this file - and the line above it reads out `facing_index` as a
  plain number. A variable whose value only a Run can say gets watched rather
  than dragged.
- Break something on purpose - misspell `cutting_plane`, or `raise` inside
  `add_features()`. The error lands as a red squiggle, and the last good
  geometry greys out rather than vanishing.

To make this your own joint: copy the file (and its fixture) somewhere else,
rename the class, and keep going.
"""

# `debug` is harmless to leave in: outside a Run it is a no-op (ADR-0003), so
# the import - and any `debug.show()` call below - can stay in the file you
# ship. Your editor may flag it as unresolved unless the interpreter selected
# is one that has joint_editor installed.
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from compas.geometry import Box
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import intersection_line_plane
from compas_timber.connections import Joint
from compas_timber.connections.solver import JointTopology
from compas_timber.connections.utilities import beam_ref_side_incidence
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import Pocket

import debug

if TYPE_CHECKING:
    from compas_timber.elements import Beam


class StarterTButtJoint(Joint):
    """Butts the end of `main_beam` against the face of `cross_beam`.

    Deliberately minimal: one cut, one parameter. It omits
    `restore_elements_from_keys()` and `_set_unset_attributes()`, which a
    joint needs to survive serialization but not to run in the live loop.
    """

    SUPPORTED_TOPOLOGY = JointTopology.TOPO_T

    @property
    def __data__(self) -> dict:
        data = super().__data__
        data["setback"] = self.setback
        data["pocket_depth"] = self.pocket_depth
        return data

    # `setback` is annotated because that is what makes it settable from the
    # Fixture: `joint-editor params` reports an unannotated parameter as not
    # editable and leaves it at its default (ADR-0011).
    def __init__(
        self,
        main_beam: Beam | None = None,
        cross_beam: Beam | None = None,
        setback: float = 0.0,
        pocket_depth: float = 20.0,
        **kwargs: object,
    ) -> None:
        super().__init__(elements=(main_beam, cross_beam), **kwargs)
        self.setback = setback
        self.pocket_depth = pocket_depth

    @property
    def main_beam(self) -> Beam:
        return self.element_a

    @property
    def cross_beam(self) -> Beam:
        return self.element_b

    @property
    def cutting_plane(self) -> Plane:
        """The cross beam's face pointing at the main beam, offset by `setback`.

        `ignore_ends=True` keeps the two end faces out of the running, so the
        winner is always one of the four long sides.

        A reference side's normal points *out* of its beam, and a
        `JackRafterCut` keeps the material behind its plane's normal - so the
        normal is flipped here, or the cut would discard the main beam and
        leave the offcut. `setback` moves the plane along the outward normal,
        away from the cross beam, opening a gap.
        """
        assert self.main_beam
        assert self.cross_beam
        incidence = beam_ref_side_incidence(self.main_beam, self.cross_beam, ignore_ends=True)
        facing_index = min(incidence, key=lambda i: incidence[i])
        face = self.cross_beam.ref_sides[facing_index].copy()
        self.setback += 5  # [-10..15]
        rotation = 0  # [0..360]
        face.rotate(math.radians(rotation), face.point)
        return Plane(face.point + face.normal * self.setback, -face.normal)

    @property
    def pocket_volume(self) -> Box:
        """The box the cross beam loses: the main beam's section, sunk `pocket_depth` into the facing face.

        Built in four steps, each drawn in the viewport so you can watch the
        `Pocket` input take shape:

        1. the cross beam's face that points at the main beam,
        2. where the main beam's centerline pierces that face,
        3. a frame there, aligned with the main beam's section and pointing
           into the cross beam,
        4. a box `pocket_depth` deep and the main beam's width x height,
           whose back face sits flush on the cross beam's face.

        shortcut: the box is square to the main beam, so it only lies flush on
        the face when the beams meet at 90 degrees; skew Ts need a sheared volume.
        """
        assert self.main_beam
        assert self.cross_beam
        incidence = beam_ref_side_incidence(self.main_beam, self.cross_beam, ignore_ends=True)
        facing_index = min(incidence, key=lambda i: incidence[i])
        face = self.cross_beam.ref_sides[facing_index]
        debug.show(face, label="pocket: facing face")

        hit = intersection_line_plane(self.main_beam.centerline, Plane.from_frame(face))
        if hit is None:
            raise BeamJoiningError(
                beams=self.elements,
                joint=self,
                debug_info="main beam centerline is parallel to the cross beam's facing face",
            )
        entry = Point(*hit)
        # debug.show(entry, label="pocket: entry point")

        # The main beam's centerline may point either way; flip it to point into the cross beam.
        inward = self.main_beam.frame.xaxis.copy()
        if inward.dot(face.normal) > 0:
            inward = -inward
        # debug.show(Line(entry, entry + inward * self.pocket_depth), label="pocket: depth")

        center = entry + inward * (self.pocket_depth / 2)
        frame = Frame(center, self.main_beam.frame.yaxis, self.main_beam.frame.zaxis)
        # debug.show(frame, label="pocket: box frame")

        # Box sizes follow `frame`: x = main beam width, y = main beam height, z = depth along `inward`.
        box = Box(self.main_beam.width, self.main_beam.height, self.pocket_depth, frame)
        # debug.show(box.to_mesh(), label="pocket: volume")
        return box

    def add_extensions(self) -> None:
        """Lengthen the main beam's blank so it reaches the cutting plane.

        Runs before `add_features()`, for every joint in the model. Without
        it the beam would be cut where it already ends, which is a no-op.
        """
        assert self.main_beam
        assert self.cross_beam
        # debug.show(self.cutting_plane, label="cutting plane")
        try:
            start, end = self.main_beam.extension_to_plane(self.cutting_plane)
        except Exception as exc:
            raise BeamJoiningError(
                beams=self.elements,
                joint=self,
                debug_info=str(exc),
                debug_geometries=[self.cutting_plane],
            ) from exc
        self.main_beam.add_blank_extension(start, end, self.guid)

    def add_features(self) -> None:
        """Cut the main beam to the plane and sink a pocket into the cross beam."""
        assert self.main_beam
        assert self.cross_beam
        cut = JackRafterCut.from_plane_and_beam(self.cutting_plane, self.main_beam)
        self.main_beam.add_features(cut)
        self.features.append(cut)

        pocket = Pocket.from_volume_and_element(self.pocket_volume.to_polyhedron(), self.cross_beam)
        self.cross_beam.add_features(pocket)
        self.features.append(pocket)
