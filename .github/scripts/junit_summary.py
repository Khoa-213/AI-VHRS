"""Print a Markdown summary of a JUnit XML report (pytest --junitxml, xunit2 family) for the GitHub run page.

Usage: junit_summary.py <report.xml> "<title>"
Standard library only, so it runs before anything is installed. A missing report (the job died before pytest wrote it)
is reported as such instead of failing the step.
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main(path: str, title: str) -> None:
    print(f"### {title}\n")
    file = Path(path)
    if not file.exists():
        print("_No JUnit report was written (the job stopped before pytest finished)._")
        return
    root = ET.parse(file).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    passed = total - failures - errors - skipped
    seconds = sum(float(s.get("time", 0)) for s in suites)
    print("| Tests | Passed | Failed | Errors | Skipped | Time |")
    print("|---|---|---|---|---|---|")
    print(f"| {total} | {passed} | {failures} | {errors} | {skipped} | {seconds / 60:.1f} min |\n")
    bad = [tc for s in suites for tc in s.iter("testcase") if tc.find("failure") is not None or tc.find("error") is not None]
    if bad:
        print("**Failed / errored:**\n")
        for tc in bad:
            print(f"- `{tc.get('classname')}::{tc.get('name')}`")
        print()
    skips = [tc for s in suites for tc in s.iter("testcase") if tc.find("skipped") is not None]
    if skips:
        print("<details><summary>Skipped (not run in CI)</summary>\n")
        for tc in skips:
            reason = (tc.find("skipped").get("message") or "").strip().replace("\n", " ")
            print(f"- `{tc.get('classname')}::{tc.get('name')}` — {reason[:160]}")
        print("\n</details>")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "Tests")
