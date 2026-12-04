import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from review_pilot.diff.parser import DiffParseError, parse_unified_diff


def test_files_and_statuses(sample_files):
    by_path = {f.path: f for f in sample_files}
    assert set(by_path) == {"app/db.py", "app/config.py", "package-lock.json", "old.py"}
    assert by_path["app/db.py"].status == "modified"
    assert by_path["app/config.py"].status == "added"
    assert by_path["old.py"].status == "deleted"


def test_right_side_line_numbers(db_file):
    added = db_file.added_lines
    assert added[2] == "import pickle"
    assert "f\"SELECT" in added[6]
    assert added[10].strip() == "return pickle.loads(blob)"
    assert added[31].strip() == "except:"
    # context lines are on the right side but not "added"
    assert 1 in db_file.right_lines and 1 not in added
    assert 25 in db_file.right_lines
    # line 20 sits between hunks: not commentable
    assert 20 not in db_file.right_lines


def test_counts(db_file):
    assert db_file.additions == 14
    assert db_file.deletions == 3


def test_positions_count_later_hunk_headers(db_file):
    assert db_file.position_of(1) == 1
    assert db_file.position_of(2) == 2
    # first hunk has 15 body lines; second header is position 16; its first line 17
    assert db_file.position_of(25) == 17


def test_hunk_for(db_file):
    assert db_file.hunk_for(6) is db_file.hunks[0]
    assert db_file.hunk_for(30) is db_file.hunks[1]
    assert db_file.hunk_for(20) is None


def test_removed_line_that_looks_like_header_is_not_misparsed():
    diff = (
        "--- a/x.sql\n+++ b/x.sql\n@@ -1,2 +1,1 @@\n"
        "--- a comment\n"  # removed line whose content is '-- a comment'
        " select 1;\n"
    )
    [f] = parse_unified_diff(diff)
    assert f.path == "x.sql"
    assert f.deletions == 1 and f.right_lines == {1}


def test_plain_diff_without_git_headers_multiple_files():
    diff = (
        "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"
        "--- a/b.py\n+++ b/b.py\n@@ -1 +1,2 @@\n z\n+w\n"
    )
    files = parse_unified_diff(diff)
    assert [f.path for f in files] == ["a.py", "b.py"]
    assert files[1].added_lines == {2: "w"}


def test_rename_and_binary():
    diff = (
        "diff --git a/old/n.py b/new/n.py\nsimilarity index 90%\nrename from old/n.py\nrename to new/n.py\n"
        "diff --git a/img.png b/img.png\nBinary files a/img.png and b/img.png differ\n"
    )
    f1, f2 = parse_unified_diff(diff)
    assert f1.status == "renamed" and f1.old_path == "old/n.py" and f1.path == "new/n.py"
    assert f2.is_binary


def test_no_newline_marker_ignored():
    diff = "--- a/a\n+++ b/a\n@@ -1 +1 @@\n-x\n\\ No newline at end of file\n+y\n\\ No newline at end of file\n"
    [f] = parse_unified_diff(diff)
    assert f.added_lines == {1: "y"}


def test_truncated_hunk_raises():
    with pytest.raises(DiffParseError):
        parse_unified_diff("--- a/a\n+++ b/a\n@@ -1,3 +1,3 @@\n x\n")


def test_render_shows_new_line_numbers(db_file):
    text = db_file.render()
    assert "    2 +import pickle" in text
    assert db_file.render(max_lines=3).endswith("(truncated)")


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.sampled_from("+- "), st.text(alphabet="abc xyz=()", max_size=12)),
                min_size=1, max_size=30))
def test_roundtrip_counts_property(body):
    """For any hunk body, header counts derived from the body parse back exactly."""
    old_len = sum(1 for k, _ in body if k in "- ")
    new_len = sum(1 for k, _ in body if k in "+ ")
    text = f"--- a/f\n+++ b/f\n@@ -1,{old_len} +1,{new_len} @@\n" + "".join(f"{k}{c}\n" for k, c in body)
    [f] = parse_unified_diff(text)
    assert f.additions == sum(1 for k, _ in body if k == "+")
    assert f.deletions == sum(1 for k, _ in body if k == "-")
    assert len(f.right_lines) == new_len
    if new_len:
        assert f.right_lines == set(range(1, new_len + 1))
