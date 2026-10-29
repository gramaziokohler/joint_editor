from __future__ import annotations

from joint_editor.warm import warm


def test_warming_runs_the_starter_through_to_geometry():
    """Geometry is what loads OCCT, the bulk of a fresh environment's first-Run cost.

    A warm-up that stopped short of it would leave that cost where it was.
    """
    result = warm()

    assert result.load_failure is None
    assert result.beams
    assert all(beam.live and beam.mesh is not None for beam in result.beams)
