"""Which Fixture a Run uses, when the Joint Module has none of its own (ADR-0015).

A Fixture beside the module wins. Without one, the module runs against the
**Stock Fixture** for its class's `SUPPORTED_TOPOLOGY` - one per topology,
shipped in `stock_fixtures/` - and its Role Bindings are left out, to be
guessed from the class once a Run has loaded it (`joint_editor.params`).
A stock Fixture cannot know what the class under edit calls its beams.

Decided here rather than inside the Run because a Run is a pure function of
(source, Fixture) (ADR-0002): which Fixture is an input to it, chosen before
it starts. That is why the topology is read from the source
(`joint_editor.outline`) rather than from the loaded class, with one
exception - a class that inherits its topology from an imported
`compas_timber` joint, which only `compas_timber` itself can answer for.

There is more than one Stock Fixture per topology (ADR-0019): the joint is
drawn against one and tried against all of them, along with the module's own
(`fixtures_for`). The first is the one a module with none of its own opens on.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING

from joint_editor.fixture import Fixture
from joint_editor.fixture_file import only_timeline
from joint_editor.fixture_file import own_fixtures
from joint_editor.outline import outline
from joint_editor.presets import preset_fixtures

if TYPE_CHECKING:
    from joint_editor.fixture import NamedFixture

# The topologies that have Stock Fixtures, and the file each one's are in.
STOCK_FIXTURES = {
    "TOPO_L": "l.fixture.json",
    "TOPO_T": "t.fixture.json",
    "TOPO_X": "x.fixture.json",
}

UNKNOWN = "TOPO_UNKNOWN"

# A Fixture with no beams. What a module that does not parse is run against
# when there is nothing better: the Run stops at the syntax error before it
# needs any beams, and the syntax error is the diagnostic worth having.
NO_BEAMS = Fixture(beams=(), role_bindings={})


@dataclass(frozen=True)
class FixtureChoice:
    """The Fixture a Run is to use, and how the Panel should name it.

    Attributes
    ----------
    fixture
        The Fixture, or `None` when there is none to run against.
    label
        What the Panel says: the paired file's name, or `stock T`.
    problem
        Why `fixture` is `None`, phrased for the developer.
    """

    fixture: Fixture | None
    label: str
    problem: str | None = None

    @property
    def stock(self) -> bool:
        """Whether this is a Stock Fixture rather than the module's own."""
        return self.label.startswith("stock ")


def stock_fixtures(topology: str) -> tuple[NamedFixture, ...]:
    """The Stock Fixtures for `topology` (e.g. `"TOPO_T"`), the default one first; none if it has none."""
    filename = STOCK_FIXTURES.get(topology)
    if filename is None:
        return ()
    with resources.as_file(resources.files("joint_editor") / "stock_fixtures" / filename) as path:
        return tuple(replace(named, own=False) for named in own_fixtures(path))


def stock_fixture(topology: str) -> Fixture | None:
    """The Stock Fixture a joint of `topology` opens on, or `None` if there is none."""
    found = stock_fixtures(topology)
    return found[0].fixture if found else None


def _short(topology: str) -> str:
    return topology.removeprefix("TOPO_")


def _imported_topology(base: str) -> str | None:
    """`SUPPORTED_TOPOLOGY` of the `compas_timber` joint named `base`, if it is one.

    Imported only here, and only when needed: a module that declares its own
    topology never pays for it.
    """
    try:
        from compas_timber import connections  # noqa: PLC0415
        from compas_timber.connections.solver import JointTopology  # noqa: PLC0415
    except ImportError:
        return None
    value = getattr(getattr(connections, base, None), "SUPPORTED_TOPOLOGY", None)
    if value is None:
        return None
    name = next((n for n, member in vars(JointTopology).items() if n.startswith("TOPO_") and member == value), None)
    # What `Joint` itself declares, and so what a joint that never said
    # inherits. Not a topology anything could be built for.
    return None if name == UNKNOWN else name


def _topologies(source: str) -> dict[str, str | None]:
    """Each joint class in `source` and the topology it supports, if it or its base says."""
    return {c.name: c.topology or next(filter(None, map(_imported_topology, c.bases)), None) for c in outline(source)}


def supported_topology(source: str) -> str | None:
    """The one topology the joint classes in `source` support (e.g. `"TOPO_T"`); `None` if not exactly one."""
    known = set(filter(None, _topologies(source).values())) - {UNKNOWN}
    return next(iter(known)) if len(known) == 1 else None


def _sharing(own: tuple[NamedFixture, ...], shipped: tuple[NamedFixture, ...]) -> tuple[NamedFixture, ...] | None:
    """`shipped` with the module's parameters and Role Bindings; `None` where they cannot apply.

    They are the joint's, so it is the same joint everywhere and only the
    beams differ. Role Bindings for another number of beams than two leave
    none that fit.
    """
    if not own:
        return shipped
    shared = own[0].fixture
    if len(shared.role_bindings or shared.beams) != 2:  # noqa: PLR2004 - every shipped one has two beams
        return None
    return tuple(replace(named, fixture=replace(shared, beams=named.fixture.beams)) for named in shipped)


def _stock_for(source: str) -> tuple[NamedFixture, ...]:
    """The Stock Fixtures of the one topology the classes in `source` support; none if not one."""
    topology = supported_topology(source)
    return stock_fixtures(topology) if topology else ()


def fixtures_for(source: str, paired_path: str | Path) -> tuple[NamedFixture, ...]:
    """Every Fixture the joint in `source` is tried against: the module's own, then the stock ones.

    The stock ones take the module's parameters and Role Bindings (`_sharing`),
    and are left out where they cannot apply.
    """
    own = own_fixtures(paired_path)
    return (*own, *(_sharing(own, _stock_for(source)) or ()))


def trial_fixtures(source: str, paired_path: str | Path) -> tuple[NamedFixture, ...]:
    """What the joint's trials run on (ADR-0025): every Fixture it is tried against, then the presets."""
    own = own_fixtures(paired_path)
    stock = _stock_for(source)
    return (*own, *(_sharing(own, stock) or ()), *(_sharing(own, preset_fixtures(stock)) or ()))


def choose_fixture(source: str, paired_path: str | Path, fallback: FixtureChoice | None = None) -> FixtureChoice:
    """The Fixture a Run of `source` uses, given where its own would be.

    Parameters
    ----------
    source
        The Joint Module's text, as the editor has it.
    paired_path
        Where the module's own Fixture is, if it has one.
    fallback
        The choice made for this module last time, used only when `source`
        does not parse: mid-keystroke, a module's topology is unreadable,
        but it has not changed.

    Returns
    -------
    The choice, with a problem in place of a Fixture when there is none.
    """
    paired_path = Path(paired_path)
    if paired_path.is_file() and not only_timeline(paired_path):
        return FixtureChoice(Fixture.from_json(paired_path), paired_path.name)

    classes = outline(source)
    try:
        compile(source, str(paired_path), "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        # The Run will stop at the syntax error, and that is what the
        # developer needs to hear about - not a missing topology.
        return fallback if fallback is not None and fallback.fixture is not None else FixtureChoice(NO_BEAMS, "none")

    if not classes:
        # Nothing to pick a topology from; the Run says why.
        return FixtureChoice(NO_BEAMS, "none")

    topologies = _topologies(source)
    known = set(filter(None, topologies.values())) - {UNKNOWN}
    fixture = stock_fixture(next(iter(known))) if len(known) == 1 else None
    if fixture is None:
        return FixtureChoice(None, "none", _why_no_stock(topologies, known, paired_path.name))
    return FixtureChoice(fixture, f"stock {_short(next(iter(known)))}")


def _why_no_stock(topologies: dict[str, str | None], known: set[str], paired_name: str) -> str:
    """What to tell a developer whose module no Stock Fixture fits, and what to do about it."""
    names = ", ".join(topologies)
    if not known:
        return (
            f"no SUPPORTED_TOPOLOGY on {names}, so there is no Stock Fixture to run it against. "
            f"Declare one, or put a Fixture at {paired_name}."
        )
    if len(known) > 1:
        return (
            f"{names} support different topologies, so no one Stock Fixture fits. "
            f"Put a Fixture at {paired_name} to choose."
        )
    (topology,) = known
    return (
        f"there is no Stock Fixture for {_short(topology)} joints yet (only "
        f"{', '.join(_short(t) for t in STOCK_FIXTURES)}). Put a Fixture at {paired_name} to run this one."
    )
