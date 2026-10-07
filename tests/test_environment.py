"""Which `compas_timber` a Run uses - the rules in `joint_editor.environment`.

Exercised through `origin_from` with the metadata each kind of install
leaves behind, rather than by staging the installs themselves.
"""
from __future__ import annotations

from joint_editor.environment import EDITABLE
from joint_editor.environment import GIT
from joint_editor.environment import LOCAL
from joint_editor.environment import MISSING
from joint_editor.environment import RELEASE
from joint_editor.environment import UNPACKAGED
from joint_editor.environment import compas_timber_origin
from joint_editor.environment import origin_from

SITE = "/env/lib/python3.13/site-packages"
INSTALLED = f"{SITE}/compas_timber"
CHECKOUT = "/home/dev/compas_timber"


def test_an_editable_install_names_the_checkout_it_imports_from():
    origin = origin_from(
        f"{CHECKOUT}/src/compas_timber",
        "2.2.0",
        {"url": f"file://{CHECKOUT}", "dir_info": {"editable": True}},
        SITE,
    )

    assert origin.kind == EDITABLE
    assert origin.source == CHECKOUT
    assert origin.summary == "2.2.0 · editable"


def test_a_git_install_names_its_commit_shortened():
    commit = "773a82805485d660b4b56cdec9b30db7709023f7"
    origin = origin_from(
        INSTALLED,
        "2.2.0",
        {"url": "https://github.com/gramaziokohler/compas_timber.git", "vcs_info": {"vcs": "git", "commit_id": commit}},
        SITE,
    )

    assert origin.kind == GIT
    assert origin.source == commit
    assert origin.summary == "2.2.0 · git 773a828"


def test_an_install_with_no_direct_url_came_from_an_index():
    origin = origin_from(INSTALLED, "2.2.0", None, SITE)

    assert origin.kind == RELEASE
    assert origin.summary == "2.2.0 · release"


def test_a_non_editable_install_from_a_directory_is_local():
    origin = origin_from(INSTALLED, "2.2.0", {"url": f"file://{CHECKOUT}", "dir_info": {}}, SITE)

    assert origin.kind == LOCAL
    assert origin.source == f"file://{CHECKOUT}"


def test_a_copy_ahead_of_the_install_on_sys_path_is_not_described_by_its_metadata():
    # The installed distribution is a release, but what would import is a
    # different tree entirely - the metadata says nothing about that one.
    origin = origin_from(f"{CHECKOUT}/src/compas_timber", "2.2.0", None, SITE)

    assert origin.kind == UNPACKAGED
    assert origin.version is None
    assert origin.location == f"{CHECKOUT}/src/compas_timber"
    assert origin.summary == "unpackaged"


def test_an_editable_install_shadowed_by_another_copy_is_unpackaged_too():
    origin = origin_from(
        INSTALLED,
        "2.2.0",
        {"url": f"file://{CHECKOUT}", "dir_info": {"editable": True}},
        SITE,
    )

    assert origin.kind == UNPACKAGED


def test_importable_code_with_no_distribution_is_unpackaged():
    assert origin_from(f"{CHECKOUT}/src/compas_timber", None, None, None).kind == UNPACKAGED


def test_nothing_to_import_is_missing():
    origin = origin_from(None, None, None, None)

    assert origin.kind == MISSING
    assert origin.summary == "not installed"


def test_the_wire_carries_the_summary_alongside_the_facts():
    origin = origin_from(INSTALLED, "2.2.0", None, SITE)

    assert origin.as_dict() == {
        "kind": RELEASE,
        "version": "2.2.0",
        "location": INSTALLED,
        "source": None,
        "summary": "2.2.0 · release",
    }


def test_this_interpreter_has_one_and_says_where_it_is():
    # The test environment installs `compas_timber` - whatever kind of
    # install that is, it is one that would import.
    origin = compas_timber_origin()

    assert origin.kind != MISSING
    assert origin.location is not None
