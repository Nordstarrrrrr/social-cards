from datetime import datetime
from pathlib import Path

import pytest

from main import COOKIE_NAME


LOG_FILE = Path(__file__).with_name("pytest-result.txt")
reports_by_test = {}


@pytest.fixture
def check_case(record_property):
    def check(response, *, status, role=None, location=None, text=(),
              session=None, missing_field=None):
        record_property("expected_http", status)
        record_property("actual_http", response.status_code)

        expected = {"status": status}
        actual = {"status": response.status_code}

        if location is not None:
            expected["location"] = location
            actual["location"] = response.headers.get("location")

        if text:
            expected["body_contains"] = list(text)
            actual["body_contains"] = [
                value for value in text if value in response.text
            ]

        if session is not None:
            expected["session_cookie"] = session
            actual["session_cookie"] = COOKIE_NAME in response.cookies

        if missing_field is not None:
            expected["missing_field"] = missing_field
            actual["missing_field"] = None
            if response.headers.get("content-type", "").startswith("application/json"):
                errors = response.json().get("detail", [])
                if isinstance(errors, list):
                    for error in errors:
                        if (
                            error.get("type") == "missing"
                            and error.get("loc", [])[-1:] == [missing_field]
                        ):
                            actual["missing_field"] = missing_field
                            break

        assert actual == expected, f"Роль: {role or 'не указана'}"

    return check


def pytest_sessionstart(session):
    LOG_FILE.write_text(
        "Finished at | Duration | Result | Test\n",
        encoding="utf-8",
    )


def pytest_runtest_logreport(report):
    reports = reports_by_test.setdefault(report.nodeid, [])
    reports.append(report)

    if report.when != "teardown":
        return

    if any(r.failed and r.when != "call" for r in reports):
        result = "ERROR"
    elif any(r.failed for r in reports):
        result = "FAILED"
    elif any(r.skipped for r in reports):
        result = "SKIPPED"
    else:
        result = "PASSED"

    finished = datetime.now().astimezone().isoformat(timespec="seconds")
    duration = sum(r.duration for r in reports)
    details = dict(report.user_properties)

    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(f"{finished} | {duration:.3f}s | {result} | {report.nodeid}\n")
        if "expected_http" in details and "actual_http" in details:
            log.write(
                f"  Ожидалось: {details['expected_http']} | "
                f"Получено: {details['actual_http']}\n"
            )

    del reports_by_test[report.nodeid]