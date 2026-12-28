from pathlib import Path

from scripts.qa_summary import summarize


def test_summary_separates_expected_failures_and_counts_statements(tmp_path: Path, capsys) -> None:
    report = tmp_path / "report.xml"
    report.write_text(
        """<testsuites><testsuite>
        <testcase/><testcase><failure/></testcase><testcase><error/></testcase>
        <testcase name="missing"><skipped/></testcase>
        <testcase name="known"><skipped type="pytest.xfail"/></testcase>
        </testsuite></testsuites>"""
    )
    coverage = tmp_path / "coverage.json"
    coverage.write_text(
        """{"files": {
        "pipeline/dclh_pipeline/scoring/a.py": {"summary": {"covered_lines": 2, "num_statements": 2}},
        "pipeline/dclh_pipeline/b.py": {"summary": {"covered_lines": 1, "num_statements": 4}}
        }}"""
    )
    summarize(report, coverage)
    output = capsys.readouterr().out
    assert "| 1 | 2 | 1 | 1 |" in output
    assert "| `pipeline/dclh_pipeline` | 3 | 6 | 50.0% |" in output
    assert "| `pipeline/dclh_pipeline/scoring` | 2 | 2 | 100.0% |" in output


def test_summary_works_without_coverage(tmp_path: Path, capsys) -> None:
    report = tmp_path / "vitest.xml"
    report.write_text("<testsuites><testsuite><testcase/></testsuite></testsuites>")
    summarize(report)
    output = capsys.readouterr().out
    assert "| 1 | 0 | 0 | 0 |" in output
    assert "coverage" not in output
