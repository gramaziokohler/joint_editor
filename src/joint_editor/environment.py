"""Which `compas_timber` a Run uses (ADR-0016).

The question a developer cannot otherwise answer from inside the editor:
whether the joint they are looking at ran against their own editable
checkout, a git commit something else installed, or a release. Answered
here, on the Python side, because only the process that will do the import
can know - and answered without doing it, since the answer matters most
exactly when the import is the thing that is wrong.

Two sources, because neither is enough alone. Where `compas_timber` would
import *from* comes from the import system itself (`find_spec`), so a copy
shadowing the installed one on `sys.path` is reported as what it is. *What*
that copy is - its version, and whether it is editable, a git checkout or a
release - comes from the distribution's metadata, and in particular the
`direct_url.json` that pip and uv both write for anything not installed
from an index (PEP 610).

This runs in the bridge, which today shares its interpreter and `sys.path`
with the Worker. Once a Custom Environment can put the Worker in a different
interpreter (ADR-0016), it has to run there instead.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import site
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote
from urllib.parse import urlparse

PACKAGE = "compas_timber"

# What `kind` can be, which is also what the summary leads with.
EDITABLE = "editable"
GIT = "git"
LOCAL = "local"
RELEASE = "release"
UNPACKAGED = "unpackaged"
MISSING = "missing"


@dataclass(frozen=True)
class Origin:
    """Where `compas_timber` comes from, as far as a Run is concerned.

    Attributes
    ----------
    kind
        One of `EDITABLE`, `GIT`, `LOCAL` (installed, not editably, from a
        directory or archive), `RELEASE` (from an index), `UNPACKAGED` (on
        `sys.path` with no metadata behind it, including a copy shadowing an
        installed one) or `MISSING`.
    version
        The installed distribution's version, or `None` where the code that
        would import carries none.
    location
        The package directory an `import compas_timber` would load, or
        `None` if it would fail.
    source
        What `kind` is about: the checkout an editable install points at,
        the commit a git install was built from, the URL of a local one.
    """

    kind: str
    version: str | None = None
    location: str | None = None
    source: str | None = None

    @property
    def summary(self) -> str:
        """One short phrase for a status bar or a Panel readout, e.g. `2.2.0 · editable`."""
        if self.kind == MISSING:
            return "not installed"
        if self.kind == UNPACKAGED:
            return "unpackaged"
        detail = self.kind
        if self.kind == GIT and self.source:
            detail = f"git {self.source[:7]}"
        return f"{self.version} · {detail}"

    def as_dict(self) -> dict:
        """The plain values the wire protocol carries."""
        return {
            "kind": self.kind,
            "version": self.version,
            "location": self.location,
            "source": self.source,
            "summary": self.summary,
        }


def _file_path(url: str) -> str | None:
    parsed = urlparse(url)
    return unquote(parsed.path) if parsed.scheme == "file" else None


def _is_within(path: str, directory: str) -> bool:
    return Path(path).resolve().is_relative_to(Path(directory).resolve())


def origin_from(
    location: str | None,
    version: str | None,
    direct_url: dict | None,
    installed_at: str | None,
) -> Origin:
    """Classify `compas_timber` from what the import system and its metadata say.

    Separate from `compas_timber_origin` so the rules can be tested without
    staging an install of each kind.

    Parameters
    ----------
    location
        The package directory `find_spec` resolved, or `None` if none.
    version
        The installed distribution's version, or `None` if there is none.
    direct_url
        The parsed `direct_url.json`, or `None` where the install recorded
        none - which is what an install from an index looks like.
    installed_at
        The directory the distribution installed its files under
        (`site-packages`), used to tell whether `location` is that install.

    Returns
    -------
    The classified origin.
    """
    if location is None:
        return Origin(MISSING)

    direct_url = direct_url or {}
    url = direct_url.get("url")
    editable = bool(direct_url.get("dir_info", {}).get("editable"))

    # Whether the copy that would import is the one the metadata describes.
    # An editable install imports from its checkout; anything else from where
    # it installed its files. A mismatch is some other `compas_timber` ahead
    # of it on `sys.path`, and the metadata says nothing about that one -
    # which leaves it as unaccounted for as code with no metadata at all.
    home = (_file_path(url) if url else None) if editable else installed_at
    if version is None or (home is not None and not _is_within(location, home)):
        return Origin(UNPACKAGED, location=location)

    if editable:
        return Origin(EDITABLE, version, location, _file_path(url) if url else None)
    if "vcs_info" in direct_url:
        return Origin(GIT, version, location, direct_url["vcs_info"].get("commit_id"))
    if url:
        return Origin(LOCAL, version, location, url)
    return Origin(RELEASE, version, location)


def compas_timber_origin() -> Origin:
    """Where an `import compas_timber` in this interpreter would come from.

    Never imports it.

    Returns
    -------
    The classified origin.
    """
    try:
        spec = importlib.util.find_spec(PACKAGE)
    except (ImportError, ValueError):
        spec = None
    location = None
    if spec is not None:
        if spec.submodule_search_locations:
            location = str(next(iter(spec.submodule_search_locations)))
        elif spec.origin:
            location = str(Path(spec.origin).parent)

    try:
        distribution = importlib.metadata.distribution(PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return origin_from(location, None, None, None)

    raw = distribution.read_text("direct_url.json")
    try:
        direct_url = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        direct_url = None
    installed_at = str(distribution.locate_file(""))

    # A legacy editable install (`setup.py develop`, old `pip install -e`)
    # writes no `direct_url.json` - it leaves an `.egg-info` in the checkout
    # itself and puts that directory on `sys.path`. Without this it would
    # read as a release, which is the one thing it certainly is not.
    if direct_url is None and _is_legacy_develop(installed_at, distribution):
        direct_url = {"url": Path(installed_at).as_uri(), "dir_info": {"editable": True}}
    return origin_from(location, distribution.version, direct_url, installed_at)


def _is_legacy_develop(installed_at: str, distribution: importlib.metadata.Distribution) -> bool:
    metadata_dir = getattr(distribution, "_path", None)
    if metadata_dir is None or not str(metadata_dir).endswith(".egg-info"):
        return False
    site_dirs = [*site.getsitepackages(), site.getusersitepackages()]
    return not any(_is_within(installed_at, directory) for directory in site_dirs)
