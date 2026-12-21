"""StarterTButtJoint: begun from the T-butt Starter, the smallest joint that genuinely runs.

Open this file in VS Code with the Joint Editor extension loaded and start
typing - every time you pause, the joint below is re-run against the Fixture
beside it and the beams redraw in the viewport.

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
  added to this file - and on the `facing_index = ...` line above it, the
  index reads out as a plain number. A variable whose value only a Run can
  say gets watched rather than dragged.
- Break something on purpose - misspell `cutting_plane`, or `raise` inside
  `add_features()`. The error lands as a red squiggle, and the last good
  geometry greys out rather than vanishing.

From here on this file is yours: rename things, replace the cut, and keep the
Fixture beside it - it is this module's test situation. Delete it and the
module still runs, against the stock T the extension ships instead.
"""

# `debug` is harmless to leave in: outside a Run it is a no-op (ADR-0003), so
# the import - and any `debug.show()` call below - can stay in the file you
# ship. Your editor may flag it as unresolved unless the interpreter selected
# is one that has joint_editor installed.
from __future__ import annotations

from typing import TYPE_CHECKING

from compas.geometry import Plane
from compas_timber.connections import Joint
from compas_timber.connections.solver import JointTopology
from compas_timber.connections.utilities import beam_ref_side_incidence
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import JackRafterCut

import debug  # noqa: F401 - for the commented-out debug.show() in add_features()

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
        return data

    # `setback` is annotated because that is what makes it settable from the
    # Fixture: `joint-editor params` reports an unannotated parameter as not
    # editable and leaves it at its default (ADR-0011).
    def __init__(
        self,
        main_beam: Beam | None = None,
        cross_beam: Beam | None = None,
        setback: float = 0.0,
        **kwargs: object,
    ) -> None:
        super().__init__(elements=(main_beam, cross_beam), **kwargs)
        self.setback = setback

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
        face = self.cross_beam.ref_sides[facing_index]
        return Plane(face.point + face.normal * self.setback, -face.normal)

    def add_extensions(self) -> None:
        """Lengthen the main beam's blank so it reaches the cutting plane.

        Runs before `add_features()`, for every joint in the model. Without
        it the beam would be cut where it already ends, which is a no-op.
        """
        assert self.main_beam
        assert self.cross_beam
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
        """Apply this joint's single cut to the main beam."""
        assert self.main_beam
        assert self.cross_beam
        cut = JackRafterCut.from_plane_and_beam(self.cutting_plane, self.main_beam)
        self.main_beam.add_features(cut)
        self.features.append(cut)

        # debug.show(self.cutting_plane, "cutting-plane")
