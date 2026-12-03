import pytest


def test_mixed_requirement_rows_and_recovery():
    from packaging.marker_report import requirement_report

    data = ["", "  # comment", " A.B[http]>=1 ; sys_platform == 'linux' ", " this ??? ",
            "a_b", "  Artifact @ https://example.invalid/file#sha256=abc ",
            "extra-pkg; extra == 'CLI_opt'", "unmatched; extra == 'other'", "second | error"]
    linux = {"environment": {"sys_platform": "linux"}, "extras": ["CLI.opt"]}
    targets = {"mac": {"environment": {"sys_platform": "darwin"}}, "linux": linux}
    bindings = [(3, "a-b", ["linux"]), (5, "a-b", ["mac", "linux"]), (6, "artifact", ["mac", "linux"]),
                (7, "extra-pkg", ["linux"]), (8, "unmatched", [])]
    res = requirement_report(iter(data), targets)
    assert res == {"targets": ["mac", "linux"], "requirements": [
        {"line": n, "text": data[n - 1].strip(), "name": name, "targets": names}
        for n, name, names in bindings], "issues": [
            {"line": n, "text": data[n - 1].strip(), "error": "invalid requirement"} for n in (4, 9)]}
    assert linux == {"environment": {"sys_platform": "linux"}, "extras": ["CLI.opt"]}


@pytest.mark.parametrize(("lines", "targets", "valid", "issues"),
                         [([], {}, [], []), (["#x", "bad =="], {"default": {}}, [], [2]),
                          (["pkg", "pkg"], {}, [1, 2], []), (["  ", "A__b.c"], {"default": {}}, [2], [])])
def test_boundary_reports(lines, targets, valid, issues):
    from packaging.marker_report import requirement_report

    report = requirement_report(iter(lines), targets)
    assert report["targets"] == list(targets)
    assert [v["line"] for v in report["requirements"]] == valid
    assert [v["line"] for v in report["issues"]] == issues
    if lines and lines[-1] == "A__b.c":
        assert report["requirements"][0]["name"] == "a-b-c"
