"""Command-line tools for datasets and saved evaluation experiments."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from getpass import getpass
from pathlib import Path

from .api_keys import SCOPES, create_api_key, list_api_keys, revoke_api_key, set_api_key_role
from .audit import read_audit_events, verify_audit_log
from .credential_recovery import inspect_credential_transaction
from .credential_store_recovery import restore_credential_store
from .dataset import load_dataset
from .dataset_registry import (
    diff_registered_datasets,
    list_registered_datasets,
    load_registered_dataset,
    register_dataset,
)
from .experiments import (
    compare_experiments,
    export_experiments,
    import_experiments,
    list_experiments,
    load_experiment,
    rank_experiments,
    save_experiment,
)
from .governance import evaluate_security_governance
from .incident_lifecycle import list_incident_cases, open_incident_case, transition_incident_case
from .incidents import build_incident_report
from .rbac import ROLES
from .security_alerts import evaluate_security_alerts
from .sessions import create_session, list_sessions, revoke_session


def validate_dataset(path: Path) -> int:
    """Validate a legacy or versioned dataset and return its case count."""
    return len(load_dataset(path).cases)


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is not allowed: {value}")


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _strict_json_loads(value: str) -> object:
    return json.loads(value, parse_constant=_reject_json_constant, object_pairs_hook=_unique_json_object)


def _json_print(value: object) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="a-eval",
        description="Validate datasets and inspect saved AI evaluation experiments.",
    )
    commands = parser.add_subparsers(dest="command")

    datasets = commands.add_parser("datasets", help="manage immutable registered dataset versions")
    datasets.add_argument("--store", type=Path, default=Path(".a-eval/datasets"),
                          help="dataset registry directory (default: .a-eval/datasets)")
    dataset_commands = datasets.add_subparsers(dest="dataset_command", required=True)
    dataset_commands.add_parser("list", help="list registered dataset versions")
    dataset_save = dataset_commands.add_parser("register", help="register a new immutable dataset version")
    dataset_save.add_argument("dataset", type=Path, help="versioned dataset JSON file")
    dataset_show = dataset_commands.add_parser("show", help="show a registered dataset version")
    dataset_show.add_argument("dataset_id")
    dataset_show.add_argument("version")
    dataset_diff = dataset_commands.add_parser("diff", help="compare two registered versions")
    dataset_diff.add_argument("dataset_id")
    dataset_diff.add_argument("before_version")
    dataset_diff.add_argument("after_version")

    dashboard = commands.add_parser("dashboard", help="serve the read-only local dashboard HTTP API")
    dashboard.add_argument("--host", default="127.0.0.1", help="bind address (default: loopback only)")
    dashboard.add_argument("--port", type=int, default=8765, help="TCP port (default: 8765)")
    dashboard.add_argument("--datasets-store", type=Path, default=Path(".a-eval/datasets"),
                           help="dataset registry directory")
    dashboard.add_argument("--experiments-store", type=Path, default=Path(".a-eval/experiments"),
                           help="experiment store directory")

    key_commands = commands.add_parser("dashboard-keys", help="manage local dashboard API keys")
    key_commands.add_argument("--store", type=Path, default=Path(".a-eval/api-keys.json"),
                              help="API key store path")
    key_subcommands = key_commands.add_subparsers(dest="key_command", required=True)
    key_create = key_subcommands.add_parser("create", help="create a key and display its secret once")
    key_create.add_argument("--name", required=True, help="application or integration label")
    access = key_create.add_mutually_exclusive_group()
    access.add_argument("--role", choices=sorted(ROLES), help="built-in RBAC role")
    access.add_argument("--scopes", nargs="+", choices=sorted(SCOPES),
                        help="explicit custom scopes (legacy-compatible)")
    key_subcommands.add_parser("list", help="list key metadata without secrets")
    key_revoke = key_subcommands.add_parser("revoke", help="revoke one key ID")
    key_revoke.add_argument("key_id")
    key_role = key_subcommands.add_parser("set-role", help="change a key's built-in role")
    key_role.add_argument("key_id")
    key_role.add_argument("role", choices=sorted(ROLES))

    governance = commands.add_parser("governance", help="generate a read-only security governance readiness report")
    governance.add_argument("--audit-store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")))
    governance.add_argument("--keys-store", type=Path, default=Path(".a-eval/api-keys.json"))
    governance.add_argument("--sessions-store", type=Path, default=Path(".a-eval/sessions.json"))
    governance.add_argument("--review-after-days", type=int, default=90)

    credential_recovery = commands.add_parser("credential-recovery", help="inspect interrupted credential-store transactions (read-only)")
    recovery_subcommands = credential_recovery.add_subparsers(dest="recovery_command", required=True)
    recovery_inspect = recovery_subcommands.add_parser("inspect", help="correlate a pending marker with the verified audit trail")
    recovery_inspect.add_argument("--store", type=Path, required=True, help="API-key or session store path")
    recovery_inspect.add_argument("--kind", choices=("api-key", "session"), required=True)
    recovery_inspect.add_argument("--audit-store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")))
    recovery_restore = recovery_subcommands.add_parser("restore", help="restore a validated backup after explicit operator confirmation")
    recovery_restore.add_argument("--store", type=Path, required=True)
    recovery_restore.add_argument("--kind", choices=("api-key", "session"), required=True)
    recovery_restore.add_argument("--backup", type=Path, required=True)
    recovery_restore.add_argument("--audit-store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")))
    recovery_restore.add_argument("--expected-transaction-id", required=True)
    recovery_restore.add_argument(
        "--expected-backup-sha256", required=True,
        help="trusted SHA-256 of the exact backup bytes, obtained independently of the backup file",
    )
    recovery_restore.add_argument("--actor", required=True, help="operator attribution label (not authentication)")
    recovery_restore.add_argument("--confirm-restore", action="store_true", help="acknowledge that the backup will replace the complete credential store")

    audit_commands = commands.add_parser("audit", help="verify or inspect the local security audit trail")
    audit_commands.add_argument("--store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")),
                                help="security audit log path")
    audit_subcommands = audit_commands.add_subparsers(dest="audit_command", required=True)
    audit_subcommands.add_parser("verify", help="verify the complete audit hash chain")
    audit_list = audit_subcommands.add_parser("list", help="show verified audit events")
    audit_list.add_argument("--limit", type=int, default=100, help="maximum newest events to show")

    alerts = commands.add_parser("alerts", help="evaluate security alerts from the verified audit trail")
    alerts.add_argument("--store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")),
                        help="security audit log path")
    alerts.add_argument("--window-seconds", type=int, default=300,
                        help="trailing evaluation window in seconds (default: 300)")
    alerts.add_argument("--failed-auth-threshold", type=int, default=5,
                        help="failed authentication events per actor before alerting")
    alerts.add_argument("--forbidden-threshold", type=int, default=5,
                        help="permission denials per actor before alerting")
    alerts.add_argument("--rate-limit-threshold", type=int, default=10,
                        help="rate-limit responses per actor before alerting")

    incidents = commands.add_parser("incidents", help="generate read-only security incident playbooks")
    incidents.add_argument("--store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")),
                           help="security audit log path")
    incidents.add_argument("--window-seconds", type=int, default=300)
    incidents.add_argument("--failed-auth-threshold", type=int, default=5)
    incidents.add_argument("--forbidden-threshold", type=int, default=5)
    incidents.add_argument("--rate-limit-threshold", type=int, default=10)

    incident_cases = commands.add_parser("incident-cases", help="open, transition, and list audit-backed incident cases")
    incident_cases.add_argument("--store", type=Path, default=Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")),
                                help="security audit log path")
    case_commands = incident_cases.add_subparsers(dest="case_command", required=True)
    case_commands.add_parser("list", help="list current incident cases")
    case_open = case_commands.add_parser("open", help="open a case from a security alert")
    case_open.add_argument("incident_id")
    case_open.add_argument("--severity", choices=("critical", "high", "medium", "low"), required=True)
    case_open.add_argument("--alert-code", required=True)
    case_open.add_argument("--actor", required=True)
    case_open.add_argument("--owner")
    case_transition = case_commands.add_parser("transition", help="advance a case through its response lifecycle")
    case_transition.add_argument("incident_id")
    case_transition.add_argument("--status", choices=("triaged", "contained", "resolved", "closed"), required=True)
    case_transition.add_argument("--actor", required=True)
    case_transition.add_argument("--expected-revision", type=int, required=True)
    case_transition.add_argument("--owner")

    session_commands = commands.add_parser("dashboard-sessions", help="manage expiring dashboard sessions")
    session_commands.add_argument("--store", type=Path, default=Path(".a-eval/sessions.json"),
                                  help="session store path")
    session_commands.add_argument("--keys-store", type=Path, default=Path(".a-eval/api-keys.json"),
                                  help="API key store path")
    session_subcommands = session_commands.add_subparsers(dest="session_command", required=True)
    session_create = session_subcommands.add_parser("create", help="create a session from an API key")
    session_create.add_argument("--ttl", type=int, default=28800, help="lifetime in seconds (60 to 2592000)")
    session_subcommands.add_parser("list", help="list session metadata")
    session_revoke = session_subcommands.add_parser("revoke", help="revoke a session ID")
    session_revoke.add_argument("session_id")

    validate = commands.add_parser("validate", help="validate a JSON dataset")
    validate.add_argument("dataset", type=Path, help="JSON dataset to validate")

    experiments = commands.add_parser("experiments", help="manage saved experiment records")
    experiments.add_argument("--store", type=Path, default=Path(".a-eval/experiments"),
                             help="experiment store directory (default: .a-eval/experiments)")
    experiment_commands = experiments.add_subparsers(dest="experiment_command", required=True)
    experiment_commands.add_parser("list", help="list saved experiments")
    show = experiment_commands.add_parser("show", help="show one saved experiment")
    show.add_argument("experiment_id")
    compare = experiment_commands.add_parser("compare", help="compare saved experiments")
    compare.add_argument("experiment_ids", nargs="+", help="at least two experiment IDs")
    rank = experiment_commands.add_parser("rank", help="rank saved experiments")
    rank.add_argument("experiment_ids", nargs="+", help="at least two experiment IDs")
    rank.add_argument("--quality-weight", type=float, default=0.5)
    rank.add_argument("--speed-weight", type=float, default=0.3)
    rank.add_argument("--cost-weight", type=float, default=0.2)
    save = experiment_commands.add_parser("save", help="save a report JSON file as an experiment")
    save.add_argument("report", type=Path, help="evaluation report JSON file")
    save.add_argument("--id", dest="experiment_id", help="optional unique experiment ID")
    save.add_argument("--metadata", help='optional metadata as a JSON object, e.g. \'{"git_revision":"abc123"}\'')
    export = experiment_commands.add_parser("export", help="export selected experiments to a JSON bundle")
    export.add_argument("experiment_ids", nargs="+", help="experiment IDs to export")
    export.add_argument("--output", type=Path, required=True, help="new bundle file path")
    import_command = experiment_commands.add_parser("import", help="import experiments from a JSON bundle")
    import_command.add_argument("bundle", type=Path, help="JSON bundle to import")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI; the original positional dataset validation remains supported."""
    raw_args = list(argv) if argv is not None else sys.argv[1:]
    commands = {"validate", "datasets", "experiments", "dashboard", "dashboard-keys", "dashboard-sessions", "audit", "alerts", "incidents", "incident-cases", "governance", "credential-recovery"}
    if raw_args and raw_args[0] not in commands | {"-h", "--help"}:
        legacy = argparse.ArgumentParser(prog="a-eval")
        legacy.add_argument("dataset", type=Path, help="JSON dataset to validate")
        legacy_args = legacy.parse_args(raw_args)
        count = validate_dataset(legacy_args.dataset)
        print(f"Valid dataset: {count} case(s)")
        return 0

    parser = build_parser()
    if not raw_args:
        parser.print_help()
        return 0
    args = parser.parse_args(raw_args)

    audit_path = Path(os.environ.get("A_EVAL_AUDIT_LOG_FILE", ".a-eval/security-audit.jsonl")).expanduser()

    if args.command == "governance":
        try:
            _json_print(evaluate_security_governance(
                args.audit_store, api_keys_path=args.keys_store,
                sessions_path=args.sessions_store, review_after_days=args.review_after_days,
            ))
        except (RuntimeError, OSError, TypeError, ValueError) as exc:
            parser.error(f"cannot generate security governance report: {exc}")
        return 0

    if args.command == "credential-recovery":
        try:
            if args.recovery_command == "inspect":
                _json_print(inspect_credential_transaction(args.store, args.audit_store, store_name=args.kind))
            elif args.recovery_command == "restore":
                _json_print(restore_credential_store(
                    args.store, args.backup, args.audit_store, store_name=args.kind,
                    expected_transaction_id=args.expected_transaction_id,
                    expected_backup_sha256=args.expected_backup_sha256,
                    actor=args.actor, confirm=args.confirm_restore,
                ))
        except (RuntimeError, OSError, ValueError, TypeError) as exc:
            parser.error(f"cannot perform credential recovery: {exc}")
        return 0

    if args.command == "audit":
        try:
            if args.audit_command == "verify":
                _json_print(verify_audit_log(args.store))
            elif args.audit_command == "list":
                if not isinstance(args.limit, int) or args.limit < 1:
                    parser.error("--limit must be a positive integer")
                _json_print(read_audit_events(args.store)[-args.limit:])
        except (RuntimeError, OSError, ValueError) as exc:
            parser.error(f"cannot inspect security audit log: {exc}")
        return 0

    if args.command == "alerts":
        try:
            _json_print(evaluate_security_alerts(
                args.store,
                window_seconds=args.window_seconds,
                failed_auth_threshold=args.failed_auth_threshold,
                forbidden_threshold=args.forbidden_threshold,
                rate_limit_threshold=args.rate_limit_threshold,
            ))
        except (RuntimeError, OSError, TypeError, ValueError) as exc:
            parser.error(f"cannot evaluate security alerts: {exc}")
        return 0

    if args.command == "incidents":
        try:
            alert_result = evaluate_security_alerts(
                args.store,
                window_seconds=args.window_seconds,
                failed_auth_threshold=args.failed_auth_threshold,
                forbidden_threshold=args.forbidden_threshold,
                rate_limit_threshold=args.rate_limit_threshold,
            )
            report = build_incident_report(alert_result)
        except RuntimeError:
            report = build_incident_report(None, audit_integrity_ok=False)
        except (OSError, TypeError, ValueError) as exc:
            parser.error(f"cannot generate incident response report: {exc}")
        _json_print(report)
        return 0

    if args.command == "incident-cases":
        try:
            if args.case_command == "list":
                _json_print(list_incident_cases(str(args.store)))
            elif args.case_command == "open":
                _json_print(open_incident_case(
                    str(args.store), args.incident_id, severity=args.severity,
                    alert_code=args.alert_code, actor=args.actor, owner=args.owner,
                ))
            elif args.case_command == "transition":
                _json_print(transition_incident_case(
                    str(args.store), args.incident_id, status=args.status,
                    actor=args.actor, expected_revision=args.expected_revision,
                    owner=args.owner,
                ))
        except (KeyError, RuntimeError, TypeError, ValueError, OSError) as exc:
            parser.error(f"cannot manage incident case: {exc}")
        return 0

    if args.command == "dashboard-keys":
        try:
            if args.key_command == "create":
                _json_print(create_api_key(args.store, args.name, args.scopes, role=args.role, audit_path=audit_path))
            elif args.key_command == "list":
                _json_print(list_api_keys(args.store) if args.store.exists() else [])
            elif args.key_command == "revoke":
                _json_print(revoke_api_key(args.store, args.key_id, audit_path=audit_path))
            elif args.key_command == "set-role":
                _json_print(set_api_key_role(args.store, args.key_id, args.role, audit_path=audit_path))
        except (TypeError, ValueError, KeyError, RuntimeError, OSError, FileExistsError) as exc:
            parser.error(f"cannot manage dashboard API keys: {exc}")
        return 0

    if args.command == "dashboard-sessions":
        try:
            if args.session_command == "create":
                api_key = getpass("API key (input hidden): ")
                _json_print(create_session(args.store, args.keys_store, api_key, ttl_seconds=args.ttl, audit_path=audit_path))
            elif args.session_command == "list":
                _json_print(list_sessions(args.store) if args.store.exists() else [])
            elif args.session_command == "revoke":
                _json_print(revoke_session(args.store, args.session_id, audit_path=audit_path))
        except (TypeError, ValueError, KeyError, RuntimeError, OSError) as exc:
            parser.error(f"cannot manage dashboard sessions: {exc}")
        return 0

    if args.command == "dashboard":
        from .http_api import serve_dashboard
        try:
            serve_dashboard(args.datasets_store, args.experiments_store, host=args.host, port=args.port)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            parser.error(f"cannot start dashboard API: {exc}")
        return 0

    if args.command == "validate":
        count = validate_dataset(args.dataset)
        print(f"Valid dataset: {count} case(s)")
        return 0

    if args.command == "datasets":
        try:
            if args.dataset_command == "register":
                _json_print(register_dataset(load_dataset(args.dataset), args.store))
            elif args.dataset_command == "list":
                _json_print(list_registered_datasets(args.store))
            elif args.dataset_command == "show":
                snapshot = load_registered_dataset(args.dataset_id, args.version, args.store)
                _json_print({**snapshot.metadata(), "cases": [
                    {"case_id": case.case_id, "prompt": case.prompt, "expected": case.expected,
                     "tags": list(case.tags), "metadata": case.metadata}
                    for case in snapshot.cases
                ]})
            elif args.dataset_command == "diff":
                _json_print(diff_registered_datasets(args.dataset_id, args.before_version,
                                                     args.after_version, args.store))
        except (TypeError, ValueError, FileExistsError, FileNotFoundError, NotADirectoryError, OSError) as exc:
            parser.error(f"cannot manage dataset registry: {exc}")
        return 0

    if args.experiment_command == "save":
        try:
            report = _strict_json_loads(args.report.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError) as exc:
            parser.error(f"invalid report JSON: {exc}")
        except OSError as exc:
            parser.error(f"cannot read report file: {exc}")
        if not isinstance(report, dict):
            parser.error("report JSON must be an object")
        metadata = {}
        if args.metadata is not None:
            try:
                metadata = _strict_json_loads(args.metadata)
            except (json.JSONDecodeError, ValueError) as exc:
                parser.error(f"invalid metadata JSON: {exc}")
            if not isinstance(metadata, dict):
                parser.error("--metadata must be a JSON object")
        try:
            record = save_experiment(report, args.store, experiment_id=args.experiment_id, metadata=metadata)
        except (TypeError, ValueError, FileExistsError, OSError) as exc:
            parser.error(f"cannot save experiment: {exc}")
        print(f"Saved experiment: {record['experiment_id']}")
        print(f"Store: {args.store}")
        return 0

    if args.experiment_command == "export":
        try:
            result = export_experiments(args.experiment_ids, args.store, args.output)
        except (TypeError, ValueError, FileExistsError, OSError) as exc:
            parser.error(f"cannot export experiments: {exc}")
        print(f"Exported {result['count']} experiment(s) to {result['output_path']}")
        return 0

    if args.experiment_command == "import":
        try:
            imported = import_experiments(args.bundle, args.store)
        except (TypeError, ValueError, FileExistsError, OSError) as exc:
            parser.error(f"cannot import experiments: {exc}")
        print(f"Imported {len(imported)} experiment(s): {', '.join(imported)}")
        return 0

    if args.experiment_command == "list":
        records = list_experiments(args.store)
        if not records:
            print("No experiments found.")
            return 0
        for record in records:
            report = record["report"]
            summary = report.get("summary", {})
            results = report.get("results", [])
            identity = "unknown"
            if results and isinstance(results[0], dict):
                identity = f"{results[0].get('provider', 'unknown')}/{results[0].get('model', 'unknown')}"
            print(f"{record['experiment_id']}  {identity}  pass_rate={summary.get('pass_rate', 'n/a')}  "
                  f"mean_latency_ms={summary.get('mean_latency_ms', 'n/a')}  {record.get('created_at', '')}")
        return 0

    if args.experiment_command == "show":
        _json_print(load_experiment(args.experiment_id, args.store))
        return 0
    if args.experiment_command == "compare":
        if len(args.experiment_ids) < 2:
            parser.error("experiments compare requires at least two experiment IDs")
        _json_print(compare_experiments(args.experiment_ids, args.store))
        return 0
    if args.experiment_command == "rank":
        if len(args.experiment_ids) < 2:
            parser.error("experiments rank requires at least two experiment IDs")
        weights = {"quality": args.quality_weight, "speed": args.speed_weight, "cost": args.cost_weight}
        _json_print(rank_experiments(args.experiment_ids, args.store, weights=weights))
        return 0
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
