from concurrent.futures import ThreadPoolExecutor
import multiprocessing
from threading import Barrier

import pytest

from a_ai_evaluation.audit import verify_audit_log
from a_ai_evaluation.incident_lifecycle import (
    list_incident_cases,
    open_incident_case,
    transition_incident_case,
)


def _open(path):
    return open_incident_case(
        str(path), "CASE-001", severity="high",
        alert_code="repeated_authentication_failures", actor="operator",
        owner="security-team",
    )


def test_incident_lifecycle_records_and_replays_all_transitions(tmp_path):
    audit = tmp_path / "audit.jsonl"
    opened = _open(audit)
    assert (opened["status"], opened["revision"], opened["owner"]) == (
        "open", 1, "security-team"
    )
    triaged = transition_incident_case(
        str(audit), "CASE-001", status="triaged", actor="analyst",
        expected_revision=1,
    )
    contained = transition_incident_case(
        str(audit), "CASE-001", status="contained", actor="responder",
        expected_revision=2, owner="incident-lead",
    )
    resolved = transition_incident_case(
        str(audit), "CASE-001", status="resolved", actor="responder",
        expected_revision=3,
    )
    closed = transition_incident_case(
        str(audit), "CASE-001", status="closed", actor="reviewer",
        expected_revision=4,
    )
    assert [triaged["status"], contained["status"], resolved["status"], closed["status"]] == [
        "triaged", "contained", "resolved", "closed"
    ]
    assert closed["revision"] == 5
    assert closed["owner"] == "incident-lead"
    assert list_incident_cases(str(audit)) == [closed]
    assert verify_audit_log(audit)["event_count"] == 5


def test_incident_lifecycle_rejects_invalid_transitions_and_stale_revision(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _open(audit)
    with pytest.raises(ValueError, match="not allowed"):
        transition_incident_case(
            str(audit), "CASE-001", status="closed", actor="operator",
            expected_revision=1,
        )
    with pytest.raises(ValueError, match="stale incident revision"):
        transition_incident_case(
            str(audit), "CASE-001", status="triaged", actor="operator",
            expected_revision=9,
        )
    assert list_incident_cases(str(audit))[0]["revision"] == 1


def test_incident_lifecycle_rejects_duplicate_and_unknown_cases(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _open(audit)
    with pytest.raises(ValueError, match="already exists"):
        _open(audit)
    with pytest.raises(KeyError, match="unknown incident_id"):
        transition_incident_case(
            str(audit), "CASE-999", status="triaged", actor="operator",
            expected_revision=1,
        )


@pytest.mark.parametrize("kwargs", [
    {"incident_id": "../secret"},
    {"incident_id": "x"},
])
def test_incident_lifecycle_validates_case_identifiers(tmp_path, kwargs):
    with pytest.raises(ValueError, match="incident_id"):
        open_incident_case(
            str(tmp_path / "audit.jsonl"), kwargs["incident_id"],
            severity="low", alert_code="session_revoked", actor="operator",
        )


def test_incident_lifecycle_validates_severity_and_actor(tmp_path):
    audit = str(tmp_path / "audit.jsonl")
    with pytest.raises(ValueError, match="severity"):
        open_incident_case(
            audit, "CASE-002", severity="urgent",
            alert_code="session_revoked", actor="operator",
        )
    with pytest.raises(ValueError, match="actor"):
        open_incident_case(
            audit, "CASE-002", severity="low",
            alert_code="session_revoked", actor=" ",
        )


def test_lifecycle_refuses_to_read_or_extend_tampered_audit(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _open(audit)
    audit.write_text(audit.read_text(encoding="utf-8") + "{tampered}\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="security audit log"):
        list_incident_cases(str(audit))
    with pytest.raises(RuntimeError, match="security audit log"):
        transition_incident_case(
            str(audit), "CASE-001", status="triaged", actor="operator",
            expected_revision=1,
        )


def test_lifecycle_events_do_not_accept_or_store_free_form_secrets(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _open(audit)
    serialized = audit.read_text(encoding="utf-8")
    assert "security-team" in serialized
    assert "token" not in serialized.lower()
    assert "request_body" not in serialized


def test_incident_cases_cli_supports_open_list_and_transition(tmp_path, capsys):
    import json

    from a_ai_evaluation.cli import main

    audit = str(tmp_path / "audit.jsonl")
    assert main([
        "incident-cases", "--store", audit, "open", "CASE-CLI",
        "--severity", "medium", "--alert-code", "session_revoked",
        "--actor", "operator",
    ]) == 0
    opened = json.loads(capsys.readouterr().out)
    assert opened["status"] == "open"

    assert main([
        "incident-cases", "--store", audit, "transition", "CASE-CLI",
        "--status", "triaged", "--actor", "analyst",
        "--expected-revision", "1",
    ]) == 0
    triaged = json.loads(capsys.readouterr().out)
    assert triaged["status"] == "triaged"

    assert main(["incident-cases", "--store", audit, "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["incident_id"] == "CASE-CLI"
    assert listed[0]["revision"] == 2


def test_concurrent_transitions_with_same_revision_allow_exactly_one_writer(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _open(audit)
    barrier = Barrier(2)

    def transition(actor):
        barrier.wait(timeout=5)
        try:
            result = transition_incident_case(
                str(audit), "CASE-001", status="triaged", actor=actor,
                expected_revision=1,
            )
            return ("success", result)
        except ValueError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(transition, ("analyst-a", "analyst-b")))

    assert [kind for kind, _ in outcomes].count("success") == 1
    assert [kind for kind, _ in outcomes].count("rejected") == 1
    rejection = next(value for kind, value in outcomes if kind == "rejected")
    assert "stale incident revision" in rejection
    current = list_incident_cases(str(audit))
    assert len(current) == 1
    assert (current[0]["status"], current[0]["revision"]) == ("triaged", 2)
    assert verify_audit_log(audit)["event_count"] == 2


def test_concurrent_opens_of_same_incident_id_allow_exactly_one_writer(tmp_path):
    audit = tmp_path / "audit.jsonl"
    barrier = Barrier(2)

    def open_case(actor):
        barrier.wait(timeout=5)
        try:
            result = open_incident_case(
                str(audit), "CASE-RACE", severity="high",
                alert_code="repeated_authentication_failures", actor=actor,
            )
            return ("success", result)
        except ValueError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(open_case, ("operator-a", "operator-b")))

    assert [kind for kind, _ in outcomes].count("success") == 1
    assert [kind for kind, _ in outcomes].count("rejected") == 1
    rejection = next(value for kind, value in outcomes if kind == "rejected")
    assert "already exists" in rejection
    current = list_incident_cases(str(audit))
    assert len(current) == 1
    assert (current[0]["incident_id"], current[0]["revision"]) == ("CASE-RACE", 1)
    assert verify_audit_log(audit)["event_count"] == 1


def _multiprocess_transition(args):
    path, barrier, queue, actor = args
    try:
        barrier.wait(timeout=10)
        result = transition_incident_case(
            path, "CASE-001", status="triaged", actor=actor, expected_revision=1,
        )
        queue.put(("success", result))
    except ValueError as exc:
        queue.put(("rejected", str(exc)))
    except BaseException as exc:
        queue.put(("error", repr(exc)))


def _multiprocess_open(args):
    path, barrier, queue, actor = args
    try:
        barrier.wait(timeout=10)
        result = open_incident_case(
            path, "CASE-MP", severity="high",
            alert_code="repeated_authentication_failures", actor=actor,
        )
        queue.put(("success", result))
    except ValueError as exc:
        queue.put(("rejected", str(exc)))
    except BaseException as exc:
        queue.put(("error", repr(exc)))


def _run_multiprocess_race(context, target, path, actors):
    barrier = context.Barrier(len(actors))
    queue = context.Queue()
    processes = [
        context.Process(target=target, args=((str(path), barrier, queue, actor),))
        for actor in actors
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=20)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
            pytest.fail("multiprocessing lifecycle worker did not finish")
    assert [process.exitcode for process in processes] == [0] * len(processes)
    outcomes = [queue.get(timeout=5) for _ in processes]
    queue.close()
    queue.join_thread()
    assert all(kind != "error" for kind, _ in outcomes), outcomes
    return outcomes


def test_multiprocess_transitions_with_same_revision_allow_exactly_one_writer(tmp_path):
    audit = tmp_path / "audit-multiprocess-transition.jsonl"
    _open(audit)
    context = multiprocessing.get_context("spawn")
    outcomes = _run_multiprocess_race(
        context, _multiprocess_transition, audit, ("process-a", "process-b")
    )
    assert [kind for kind, _ in outcomes].count("success") == 1
    assert [kind for kind, _ in outcomes].count("rejected") == 1
    assert "stale incident revision" in next(value for kind, value in outcomes if kind == "rejected")
    current = list_incident_cases(str(audit))
    assert len(current) == 1
    assert (current[0]["status"], current[0]["revision"]) == ("triaged", 2)
    assert verify_audit_log(audit)["event_count"] == 2


def test_multiprocess_opens_of_same_incident_id_allow_exactly_one_writer(tmp_path):
    audit = tmp_path / "audit-multiprocess-open.jsonl"
    context = multiprocessing.get_context("spawn")
    outcomes = _run_multiprocess_race(
        context, _multiprocess_open, audit, ("process-a", "process-b")
    )
    assert [kind for kind, _ in outcomes].count("success") == 1
    assert [kind for kind, _ in outcomes].count("rejected") == 1
    assert "already exists" in next(value for kind, value in outcomes if kind == "rejected")
    current = list_incident_cases(str(audit))
    assert len(current) == 1
    assert (current[0]["incident_id"], current[0]["revision"]) == ("CASE-MP", 1)
    assert verify_audit_log(audit)["event_count"] == 1
