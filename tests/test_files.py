"""Reading and writing document files: containment, caps, links, atomic writes."""

import os

import pytest

from app.logic import files as fs
from app.model.sources import MAX_FILE_BYTES, MAX_FILES
from tests.sources_support import have_root


@pytest.fixture()
def root(tmp_path):
    path = tmp_path / "root"
    path.mkdir()
    return path


def scan(roots, directory, subdir=""):
    with fs.open_dir([str(r) for r in roots], str(directory), subdir=subdir) as fd:
        return fs.scan_documents(fd)


def test_only_yaml_files_directly_in_the_folder_are_read(root):
    (root / "a.yaml").write_text("a: 1\n")
    (root / "b.yml").write_text("b: 1\n")
    (root / "c.txt").write_text("no")
    (root / "d.yaml.bak").write_text("no")
    (root / ".hidden.yaml").write_text("no")
    (root / "sub").mkdir()
    (root / "sub" / "deep.yaml").write_text("no")
    (root / "dir.yaml").mkdir()  # a directory with a yaml name is not a document
    result = scan([root], root)
    assert sorted(result.files) == ["a.yaml", "b.yml"]
    assert result.errors == {"dir.yaml": "is not a regular file"}


def test_more_than_the_file_limit_fails_the_whole_scan(root):
    for index in range(MAX_FILES + 1):
        (root / f"d{index:03}.yaml").write_text("x: 1\n")
    with pytest.raises(fs.TooManyFiles):
        scan([root], root)
    (root / "d200.yaml").unlink()
    assert len(scan([root], root).files) == MAX_FILES


def test_a_file_over_the_size_cap_is_a_per_document_error(root):
    (root / "ok.yaml").write_text("a: 1\n")
    (root / "big.yaml").write_text("x" * (MAX_FILE_BYTES + 1))
    (root / "edge.yaml").write_text("y" * MAX_FILE_BYTES)
    (root / "bin.yaml").write_bytes(b"\xff\xfe\x00bad")
    result = scan([root], root)
    assert sorted(result.files) == ["edge.yaml", "ok.yaml"]
    assert "larger than 128 KiB" in result.errors["big.yaml"]
    assert "UTF-8" in result.errors["bin.yaml"]


def test_symlinked_files_are_never_followed(root, tmp_path):
    outside = tmp_path / "secret.yaml"
    outside.write_text("token: abc\n")
    (root / "real.yaml").write_text("a: 1\n")
    (root / "out.yaml").symlink_to(outside)  # leaves the root
    (root / "in.yaml").symlink_to(root / "real.yaml")  # stays inside — still not followed
    (root / "abs.yaml").symlink_to("/etc/hostname")
    (root / "rel.yaml").symlink_to("../secret.yaml")
    result = scan([root], root)
    assert list(result.files) == ["real.yaml"]
    assert set(result.errors) == {"out.yaml", "in.yaml", "abs.yaml", "rel.yaml"}
    assert all("symbolic link" in message for message in result.errors.values())
    assert "token" not in str(result.errors)


def test_a_directory_outside_the_roots_is_rejected(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(fs.PathRejected):
        fs.resolve_below([str(root)], str(other))
    with pytest.raises(fs.PathRejected):
        fs.resolve_below([str(root)], "/")
    with pytest.raises(fs.PathRejected):
        fs.resolve_below([], str(root))


def test_dotdot_and_prefix_tricks_do_not_escape(root, tmp_path):
    sibling = tmp_path / "root-evil"  # shares the textual prefix of the root
    sibling.mkdir()
    with pytest.raises(fs.PathRejected):
        fs.resolve_below([str(root)], str(sibling))
    with pytest.raises(fs.PathRejected):
        fs.resolve_below([str(root)], f"{root}/../root-evil")
    (root / "sub").mkdir()
    assert fs.resolve_below([str(root)], f"{root}/sub/..", subdir="") == str(root)


def test_a_symlinked_directory_that_leaves_the_root_is_rejected(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.yaml").write_text("a: 1\n")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    (root / "escape-rel").symlink_to("../outside", target_is_directory=True)
    with pytest.raises(fs.PathRejected):
        scan([root], root / "escape")
    with pytest.raises(fs.PathRejected):
        scan([root], root / "escape-rel")
    # As a subdirectory of a trusted checkout (git): same rule.
    with pytest.raises(fs.PathRejected):
        scan([root], root, subdir="escape")
    with pytest.raises(fs.PathRejected):
        scan([root], root, subdir="escape-rel")


def test_a_symlinked_directory_inside_the_root_is_fine_and_a_symlinked_root_works(root, tmp_path):
    (root / "real").mkdir()
    (root / "real" / "a.yaml").write_text("a: 1\n")
    (root / "link").symlink_to(root / "real", target_is_directory=True)
    assert list(scan([root], root / "link").files) == ["a.yaml"]
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    assert list(scan([alias], root / "real").files) == ["a.yaml"]


def test_a_missing_directory_is_a_clean_error(root):
    with pytest.raises(fs.PathRejected):
        scan([root], root / "nope")


def test_write_is_atomic_and_leaves_no_temp_file(root):
    (root / "a.yaml").write_text("old: 1\n")
    with fs.open_dir([str(root)], str(root)) as fd:
        fs.write_document(fd, "a.yaml", "new: 1\n")
        fs.write_document(fd, "b.yaml", "b: 1\n")
    assert (root / "a.yaml").read_text() == "new: 1\n"
    assert sorted(p.name for p in root.iterdir()) == ["a.yaml", "b.yaml"]


def test_write_refuses_links_and_bad_names_and_big_documents(root, tmp_path):
    outside = tmp_path / "victim.yaml"
    outside.write_text("keep: 1\n")
    (root / "link.yaml").symlink_to(outside)
    with fs.open_dir([str(root)], str(root)) as fd:
        with pytest.raises(fs.PathRejected):
            fs.write_document(fd, "link.yaml", "evil: 1\n")
        with pytest.raises(fs.PathRejected):
            fs.write_document(fd, "../escape.yaml", "evil: 1\n")
        with pytest.raises(fs.PathRejected):
            fs.write_document(fd, "x.txt", "evil: 1\n")
        with pytest.raises(fs.PathRejected):
            fs.write_document(fd, "big.yaml", "x" * (MAX_FILE_BYTES + 1))
        with pytest.raises(fs.PathRejected):
            fs.delete_document_file(fd, "link.yaml")
    assert outside.read_text() == "keep: 1\n"
    assert not (tmp_path / "escape.yaml").exists()


def test_write_into_a_directory_swapped_for_an_outside_link_is_rejected(root, tmp_path):
    """open_dir resolves before it opens, so the swap is caught at the next call."""
    outside = tmp_path / "outside"
    outside.mkdir()
    target = root / "docs"
    target.symlink_to(outside, target_is_directory=True)
    with pytest.raises(fs.PathRejected):
        with fs.open_dir([str(root)], str(target)):
            pass
    assert list(outside.iterdir()) == []


def test_delete_and_probe(root):
    (root / "a.yaml").write_text("a: 1\n")
    with fs.open_dir([str(root)], str(root)) as fd:
        assert fs.delete_document_file(fd, "a.yaml") is True
        assert fs.delete_document_file(fd, "a.yaml") is False
        fs.probe_writable(fd)
    assert list(root.iterdir()) == []


@pytest.mark.skipif(have_root(), reason="root ignores permissions")
def test_probe_fails_in_a_read_only_directory(root):
    root.chmod(0o500)
    try:
        with fs.open_dir([str(root)], str(root)) as fd:
            with pytest.raises(fs.PathRejected):
                fs.probe_writable(fd)
            with pytest.raises(fs.PathRejected):
                fs.write_document(fd, "a.yaml", "a: 1\n")
    finally:
        root.chmod(0o700)


def test_read_document_applies_the_same_rules(root, tmp_path):
    (root / "a.yaml").write_text("a: 1\n")
    (root / "l.yaml").symlink_to(tmp_path)
    with fs.open_dir([str(root)], str(root)) as fd:
        assert fs.read_document(fd, "a.yaml") == "a: 1\n"
        for bad in ("l.yaml", "missing.yaml", "../x.yaml"):
            with pytest.raises(fs.PathRejected):
                fs.read_document(fd, bad)
    assert os.path.exists(root / "a.yaml")
