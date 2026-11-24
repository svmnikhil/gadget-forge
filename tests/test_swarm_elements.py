"""Slice 1: every tracked file has exactly one owning element."""
import pytest

from swarm import elements


def test_every_tracked_file_has_exactly_one_owner():
    bad = elements.problems(elements.tracked())
    assert not bad, "files without exactly one owner: " + "; ".join(f"{p} -> {o or 'nobody'}" for p, o in bad[:20])


def test_all_nine_elements_are_declared():
    assert set(elements.load()) == set(elements.ELEMENTS)


def test_an_unowned_and_a_doubly_owned_file_are_reported(tmp_path):
    f = tmp_path / "elements.yaml"
    f.write_text("elements:\n  viewer: {files: ['api/**', 'shared/*.py']}\n  platform: {files: ['shared/**']}\n")
    emap = elements.load(f)
    assert elements.problems(["api/app.py", "nowhere/x.py", "shared/a.py"], emap) == [
        ("nowhere/x.py", []), ("shared/a.py", ["platform", "viewer"])]
    assert elements.owner("shared/a.py", emap) is None and elements.owner("api/static/x.js", emap) == "viewer"


def test_star_stays_inside_one_folder():
    emap = {"viewer": {"files": [elements._regex("docs/ui-*.md")], "tests": []}}
    assert elements.owners("docs/ui-audit.md", emap) == ["viewer"]
    assert elements.owners("docs/ui-x/deep.md", emap) == []


def test_unknown_element_is_refused(tmp_path):
    f = tmp_path / "elements.yaml"
    f.write_text("elements:\n  marketing: {files: ['x']}\n")
    with pytest.raises(ValueError):
        elements.load(f)


def test_each_elements_own_tests_belong_to_it():
    for name in elements.ELEMENTS:
        for t in elements.tests_of(name):
            assert elements.owner(t) == name, f"{t} is listed as {name}'s test but owned by {elements.owners(t)}"
