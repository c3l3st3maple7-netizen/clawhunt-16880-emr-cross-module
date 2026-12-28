"""Grading tests for Harbor task #16880 (医疗 EMR · 跨模块功能演进)."""
from __future__ import annotations

import ast
import importlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

TASK_ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path(os.environ.get("HARBOR_WORKDIR", TASK_ROOT / "solution")).resolve()
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

ew: Any = importlib.import_module("app.emr_workflow")

REQUIRED_FILES = (
    "task.yaml", "instruction.md", "milestones.json", "README.md", "pyproject.toml", "LICENSE",
    "starter/app/__init__.py", "starter/app/emr_workflow.py",
    "solution/solve.sh", "solution/app/__init__.py", "solution/app/emr_workflow.py",
    "tests/test_outputs.py", "scripts/run.sh", "scripts/validate_structure.py",
    "scripts/mutation_check.py", "scripts/run_milestones.py",
    "environment/README.md", "environment/requirements-dev.txt", "environment/check_env.py",
    "docs/SOURCES.md", "docs/PROVENANCE.md", "docs/audit_record.json", "docs/mutation_report.json",
    "docs/run-telemetry.jsonl", "docs/test-results.txt", "docs/dag.md",
    "docs/model-trial.md", "docs/anti-cheat-audit.md",
    ".github/workflows/ci.yml", ".gitignore",
)
TELEMETRY_FIELDS = ("milestone_id", "timestamp", "started_at", "finished_at",
                    "wait_ms", "tokens_in", "tokens_out", "agent_turns")
PUBLIC_SYMBOLS = (
    # numeric constants
    "CHECKIN_GRACE_SEC", "CONSULT_FEE_CENTS", "INSURANCE_PCT", "INSURANCE_CAP_CENTS",
    "CANCEL_FREE_WINDOW_SEC", "CANCEL_LATE_FEE_CENTS", "MIN_DOSE_MG", "MAX_DOSE_MG",
    "CRITICAL_HIGH_RATIO", "CRITICAL_LOW_RATIO",
    # flag constants
    "FLAG_CRITICAL_HIGH", "FLAG_HIGH", "FLAG_NORMAL", "FLAG_LOW", "FLAG_CRITICAL_LOW", "CRITICAL_FLAGS",
    # status / prefix constants
    "APPT_BOOKED", "APPT_CHECKED_IN", "APPT_NO_SHOW", "APPT_CANCELLED", "APPT_CANCELLED_LATE",
    "APPT_ACTIVE_STATUSES", "ENC_CHECKED_IN", "ENC_IN_PROGRESS", "ENC_CLOSED",
    "RX_ACTIVE", "RX_COMPLETED", "LAB_ORDERED", "LAB_DONE", "BILL_ISSUED", "BILL_PAID",
    "NOTIF_CRITICAL_LAB", "ENCOUNTER_PREFIX", "BILL_PREFIX", "SUMMARY_KEYS",
    # exceptions
    "EmrError", "DuplicatePatient", "UnknownPatient", "DuplicateAppointment", "UnknownAppointment",
    "InvalidSlot", "SlotConflict", "AppointmentStateError", "CheckInWindowExpired",
    "UnknownEncounter", "EncounterStateError", "Forbidden", "InvalidDose", "DuplicatePrescription",
    "AllergyConflict", "DuplicateLabOrder", "UnknownLab", "InvalidLabValue", "UnknownDrugPrice",
    "UnknownBill", "BillStateError", "InvalidPayment", "DuplicateReferral", "SameDeptReferral",
    # functions
    "init_db", "register_patient", "set_drug_price", "book_appointment", "check_in",
    "start_encounter", "prescribe", "order_lab", "record_lab_result", "close_encounter",
    "pay_bill", "cancel_appointment", "refer", "patient_summary",
    # tables / indexes / columns
    "patients", "drug_prices", "appointments", "encounters", "prescriptions", "lab_orders",
    "notifications", "bills", "cancellation_fees", "referrals",
    "idx_appointments_doctor_slot", "idx_appointments_patient", "idx_encounters_patient",
    "idx_prescriptions_encounter", "idx_lab_orders_encounter", "idx_notifications_encounter",
    "idx_bills_patient", "idx_referrals_patient",
    "patient_id", "name", "allergies", "appt_id", "dept", "doctor_id", "slot_at", "status",
    "created_at", "encounter_id", "opened_at", "closed_at", "rx_id", "drug", "dose_mg",
    "lab_id", "test_code", "value", "ref_low", "ref_high", "flag", "notification_id", "kind",
    "payload", "bill_id", "total_cents", "insurance_cents", "patient_cents", "paid_at",
    "fee_cents", "at", "referral_id", "from_dept", "to_dept",
)
INSTRUCTION_PHRASES = (
    "Python 3.12", "HARBOR_WORKDIR", "SQLite", "sqlite3", "参数化", "幂等",
    "ORDER BY rx_id ASC", "ORDER BY notification_id ASC",
    "SAVEPOINT", "ROLLBACK TO SAVEPOINT", "CREATE TABLE IF NOT EXISTS",
    "NaN", "Inf", "bool",
    "now == slot_at + 1800.0", "slot_at - now == 86400.0",
    "dose_mg == 1", "dose_mg == 2000",
    "value == ref_high * 1.5", "value == ref_low * 0.5",
    "total * 70 // 100", "INSURANCE_CAP_CENTS",
    "enc-", "bill-", "CRITICAL_LAB", "CRITICAL_HIGH", "CRITICAL_LOW",
    "先到先抛", "tie-break", "value < ref_low",
)
EXCEPTION_NAMES = (
    "DuplicatePatient", "UnknownPatient", "DuplicateAppointment", "UnknownAppointment",
    "InvalidSlot", "SlotConflict", "AppointmentStateError", "CheckInWindowExpired",
    "UnknownEncounter", "EncounterStateError", "Forbidden", "InvalidDose", "DuplicatePrescription",
    "AllergyConflict", "DuplicateLabOrder", "UnknownLab", "InvalidLabValue", "UnknownDrugPrice",
    "UnknownBill", "BillStateError", "InvalidPayment", "DuplicateReferral", "SameDeptReferral",
)
FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib"}
NON_DETERMINISTIC_IMPORTS = {"time", "datetime", "random", "secrets", "uuid"}
FIXTURE_LITERALS = (
    "p_alpha", "p_beta", "p_gamma", "p_ghost", "p_extra", "p_zero",
    "a_alpha", "a_beta", "a_gamma", "a_delta", "a_eps", "a_zeta", "a_conf", "a_late",
    "a_noshow", "a_cancel", "a_dup", "a_rebook", "a_early",
    "dr_alpha", "dr_beta", "dr_gamma", "dr_other",
    "DEPT_GEN", "DEPT_CARD", "DEPT_NEURO", "DEPT_ORTHO",
    "amoxicillin", "ibuprofen", "biologic", "penicillin", "sulfa", "vancomycin", "aspirin",
    "lab_alpha", "lab_beta", "lab_gamma", "lab_hi", "lab_lo", "lab_dup", "lab_x",
    "rx_alpha", "rx_beta", "rx_gamma", "rx_min", "rx_max", "rx_dup", "rx_hi",
    "ref_alpha", "ref_beta", "ref_dup", "ref_same", "ref_case",
    "WBC", "CRP", "TROPONIN", "POTASSIUM",
    "alice", "bob", "carol", "dave",
)
GATE_RUN = os.environ.get("HARBOR_GATE_RUN") == "1"
BOOTSTRAP = os.environ.get("HARBOR_TELEMETRY_BOOTSTRAP") == "1"
MUTATION_RUN = os.environ.get("HARBOR_MUTATION_RUN") == "1"

P1 = "p_alpha"
P2 = "p_beta"
P3 = "p_gamma"
D1 = "dr_alpha"
D2 = "dr_beta"
D3 = "dr_gamma"
GEN = "DEPT_GEN"
CARD = "DEPT_CARD"
NEURO = "DEPT_NEURO"
ORTHO = "DEPT_ORTHO"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("network is disabled for this Harbor task")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _fresh() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    ew.init_db(conn)
    ew.register_patient(conn, P1, "alice", [])
    ew.register_patient(conn, P2, "bob", [])
    ew.register_patient(conn, P3, "carol", [])
    return conn


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _start(
    conn: sqlite3.Connection,
    appt: str = "a_alpha",
    patient: str = P1,
    doctor: str = D1,
    dept: str = GEN,
    slot: float = 1000.0,
) -> str:
    ew.book_appointment(conn, appt, patient, dept, doctor, slot, 0.0)
    enc = ew.check_in(conn, appt, slot)
    ew.start_encounter(conn, enc, doctor, slot + 10.0)
    return str(enc)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


# -- package-level checks (AC1 / AC3 / AC4 / AC5 / AC6) ----------------------
def test_task_yaml_and_layout() -> None:
    meta = yaml.safe_load((TASK_ROOT / "task.yaml").read_text(encoding="utf-8"))
    assert meta["format"] == "harbor"
    assert str(meta["id"]) == "16880"
    for rel in REQUIRED_FILES:
        if (GATE_RUN or BOOTSTRAP) and rel in ("docs/test-results.txt", "docs/mutation_report.json",
                                               "docs/run-telemetry.jsonl"):
            continue
        assert (TASK_ROOT / rel).exists(), rel
    assert (os.stat(TASK_ROOT / "scripts" / "run.sh").st_mode & 0o777) == 0o755
    assert os.access(TASK_ROOT / "solution" / "solve.sh", os.X_OK)
    assert len((TASK_ROOT / "instruction.md").read_text(encoding="utf-8")) >= 300
    assert (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8").strip()


def test_milestones_dag() -> None:
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in ms["milestones"]}
    assert len(nodes) >= 5
    assert {"M1", "M6"} <= set(nodes)
    for node in nodes.values():
        assert node["checkpoint"] and node["check"]
        assert all(dep in nodes for dep in node["depends_on"])
    derived_edges = {(dep, k) for k, v in nodes.items() for dep in v["depends_on"]}
    explicit_edges = {(e["from"], e["to"]) for e in ms["edges"]}
    assert explicit_edges == derived_edges, "edges must match depends_on"
    indeg = {k: len(v["depends_on"]) for k, v in nodes.items()}
    children: dict[str, list[str]] = {k: [] for k in nodes}
    for k, v in nodes.items():
        for dep in v["depends_on"]:
            children[dep].append(k)
    stack = [k for k, d in indeg.items() if d == 0]
    visited = 0
    while stack:
        cur = stack.pop()
        visited += 1
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                stack.append(nxt)
    assert visited == len(nodes)
    fields = " ".join(ms["telemetry"]["fields"]).lower()
    for need in ("milestone_id", "timestamp", "started_at", "finished_at", "wait_ms", "token"):
        assert need in fields, need
    assert ms["telemetry"]["log_path"] == "docs/run-telemetry.jsonl"


def test_telemetry_records() -> None:
    if MUTATION_RUN:
        return
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    telemetry_path = TASK_ROOT / "docs" / "run-telemetry.jsonl"
    if (GATE_RUN or BOOTSTRAP) and not telemetry_path.exists():
        return
    lines = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    ids = {m["id"] for m in ms["milestones"]}
    if not GATE_RUN and not BOOTSTRAP:
        assert len(lines) == len(ids)
        assert {row["milestone_id"] for row in lines} == ids
    for row in lines:
        for field in TELEMETRY_FIELDS:
            assert field in row, field
        for field in ("tokens_in", "tokens_out", "agent_turns"):
            assert isinstance(row[field], int) and row[field] >= 0
        assert isinstance(row["wait_ms"], int) and row["wait_ms"] >= 0
        assert datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["finished_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
        assert isinstance(row.get("exit_code"), int)


def test_mutation_report() -> None:
    if MUTATION_RUN:
        return
    report = json.loads((TASK_ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    assert report["task_id"] == "16880"
    assert report["mutants"] >= 15
    assert report["killed"] == report["mutants"] and report["kill_rate"] == 1.0
    assert all(r["status"] == "killed" for r in report["results"])
    assert len({r["label"] for r in report["results"]}) == report["mutants"]
    assert all(r.get("description") and r.get("module") for r in report["results"])
    assert all(r.get("failed_tests") for r in report["results"])
    assert report.get("python", "").startswith("3.12")


def test_audit_record_schema() -> None:
    audit = json.loads((TASK_ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    assert audit["task_id"] == "16880"
    trial = audit["model_trial"]
    assert trial["status"] == "completed"
    assert trial["result"] == "passed"
    assert trial["run_at"]
    assert trial["duration_sec"] > 0
    assert trial["tokens_in"] > 0 and trial["tokens_out"] > 0
    assert "passed" in trial["pytest"]
    assert trial.get("notes")
    anti = audit["anti_cheat"]
    assert anti["status"] == "passed"
    assert len(anti["checks"]) >= 5
    assert all(c["result"] == "pass" and c["method"] for c in anti["checks"])


def test_sources_license() -> None:
    text = (TASK_ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        assert kw in text, kw
    lic = (TASK_ROOT / "LICENSE").read_text(encoding="utf-8")
    for kw in ("AI", "training", "evaluation", "modify", "redistribute"):
        assert kw.lower() in lic.lower(), kw
    prov = (TASK_ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "16880" in prov and "原创" in prov


def test_instruction_documents_public_api() -> None:
    text = (TASK_ROOT / "instruction.md").read_text(encoding="utf-8")
    assert len(text) >= 8000
    for sym in PUBLIC_SYMBOLS:
        assert sym in text, sym
    for phrase in INSTRUCTION_PHRASES:
        assert phrase in text, phrase


def test_environment_manifest() -> None:
    readme = (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8")
    req = (TASK_ROOT / "environment" / "requirements-dev.txt").read_text(encoding="utf-8")
    for kw in ("3.12", "无网络", "no network"):
        assert kw in readme, kw
    for pkg in ("pytest", "ruff", "mypy", "PyYAML"):
        assert pkg.lower() in req.lower(), pkg
    ci = (TASK_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/run.sh" in ci and "3.12" in ci and "run_milestones.py" in ci


def test_environment_self_check() -> None:
    proc = subprocess.run([sys.executable, "environment/check_env.py"], cwd=TASK_ROOT,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["ok"] is True
    assert info["python"].startswith("3.12")


def test_readme_documents_delivery() -> None:
    readme = (TASK_ROOT / "README.md").read_text(encoding="utf-8")
    assert "16880" in readme
    for n in range(1, 7):
        assert f"| {n} |" in readme, f"AC row {n} missing"
    assert "ALL GATES PASSED" in readme


def test_no_network_dependencies() -> None:
    modules = [p for p in (WORKDIR / "app").glob("*.py") if p.name != "__init__.py"]
    assert len(modules) >= 1
    for mod in modules:
        imports = _imports(mod)
        assert not imports & FORBIDDEN_IMPORTS, mod.name
        assert not imports & NON_DETERMINISTIC_IMPORTS, mod.name
        text = mod.read_text(encoding="utf-8")
        assert "tests" not in text, mod.name
        assert "HARBOR_WORKDIR" not in text, mod.name


def test_starter_is_stub() -> None:
    stub = (TASK_ROOT / "starter" / "app" / "emr_workflow.py").read_text(encoding="utf-8")
    assert "NotImplementedError" in stub and len(stub) < 300
    for sym in ("def init_db", "def book_appointment", "def close_encounter", "class EmrError",
                "class Forbidden"):
        assert sym not in stub


def test_test_results_artifact() -> None:
    if GATE_RUN or BOOTSTRAP or MUTATION_RUN:
        return
    text = (TASK_ROOT / "docs" / "test-results.txt").read_text(encoding="utf-8")
    assert "ALL GATES PASSED" in text
    assert "passed" in text
    assert "/workspace" not in text and "bounty-work" not in text
    assert "FAIL:" not in text


def test_reference_module_safety() -> None:
    path = TASK_ROOT / "solution" / "app" / "emr_workflow.py"
    text = path.read_text(encoding="utf-8")
    for literal in FIXTURE_LITERALS:
        assert literal not in text, literal
    for marker in ("ghp_", "github_pat_", "AKIA", "-----BEGIN", "PRIVATE KEY"):
        assert marker not in text, marker
    assert "isinstance(value, bool)" in text
    assert "math.isfinite" in text
    assert "ROLLBACK TO SAVEPOINT" in text
    assert "CREATE TABLE IF NOT EXISTS" in text
    assert "?" in text
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute" and node.args
                and isinstance(node.args[0], ast.JoinedStr)):
            raise AssertionError("solution interpolates an f-string into SQL")


# -- constants, exceptions, schema -------------------------------------------
def test_public_constants_and_exception_hierarchy() -> None:
    assert ew.CHECKIN_GRACE_SEC == 1800.0
    assert ew.CONSULT_FEE_CENTS == 5000
    assert ew.INSURANCE_PCT == 70
    assert ew.INSURANCE_CAP_CENTS == 500000
    assert ew.CANCEL_FREE_WINDOW_SEC == 86400.0
    assert ew.CANCEL_LATE_FEE_CENTS == 2000
    assert ew.MIN_DOSE_MG == 1
    assert ew.MAX_DOSE_MG == 2000
    assert ew.CRITICAL_HIGH_RATIO == 1.5
    assert ew.CRITICAL_LOW_RATIO == 0.5
    assert (ew.FLAG_CRITICAL_HIGH, ew.FLAG_HIGH, ew.FLAG_NORMAL, ew.FLAG_LOW, ew.FLAG_CRITICAL_LOW) == (
        "CRITICAL_HIGH", "HIGH", "NORMAL", "LOW", "CRITICAL_LOW")
    assert ew.CRITICAL_FLAGS == ("CRITICAL_HIGH", "CRITICAL_LOW")
    assert (ew.APPT_BOOKED, ew.APPT_CHECKED_IN, ew.APPT_NO_SHOW, ew.APPT_CANCELLED, ew.APPT_CANCELLED_LATE) == (
        "BOOKED", "CHECKED_IN", "NO_SHOW", "CANCELLED", "CANCELLED_LATE")
    assert ew.APPT_ACTIVE_STATUSES == ("BOOKED", "CHECKED_IN")
    assert (ew.ENC_CHECKED_IN, ew.ENC_IN_PROGRESS, ew.ENC_CLOSED) == ("CHECKED_IN", "IN_PROGRESS", "CLOSED")
    assert (ew.RX_ACTIVE, ew.RX_COMPLETED) == ("ACTIVE", "COMPLETED")
    assert (ew.LAB_ORDERED, ew.LAB_DONE) == ("ORDERED", "DONE")
    assert (ew.BILL_ISSUED, ew.BILL_PAID) == ("ISSUED", "PAID")
    assert ew.NOTIF_CRITICAL_LAB == "CRITICAL_LAB"
    assert ew.ENCOUNTER_PREFIX == "enc-"
    assert ew.BILL_PREFIX == "bill-"
    assert ew.SUMMARY_KEYS == (
        "appointments", "completed_encounters", "prescriptions", "labs", "critical_labs",
        "referrals", "paid_cents", "insurance_cents",
    )
    assert issubclass(ew.EmrError, Exception)
    for name in EXCEPTION_NAMES:
        cls = getattr(ew, name)
        assert issubclass(cls, ew.EmrError), name
        assert cls is not ew.EmrError
    for fn in ("init_db", "register_patient", "set_drug_price", "book_appointment", "check_in",
               "start_encounter", "prescribe", "order_lab", "record_lab_result", "close_encounter",
               "pay_bill", "cancel_appointment", "refer", "patient_summary"):
        assert callable(getattr(ew, fn)), fn


EXPECTED_COLUMNS: dict[str, tuple[str, ...]] = {
    "patients": ("patient_id", "name", "allergies"),
    "drug_prices": ("drug", "price_cents"),
    "appointments": ("appt_id", "patient_id", "dept", "doctor_id", "slot_at", "status", "created_at"),
    "encounters": ("encounter_id", "appt_id", "patient_id", "doctor_id", "dept", "status",
                   "opened_at", "closed_at"),
    "prescriptions": ("rx_id", "encounter_id", "drug", "dose_mg", "status", "created_at"),
    "lab_orders": ("lab_id", "encounter_id", "test_code", "value", "ref_low", "ref_high", "flag", "status"),
    "notifications": ("notification_id", "kind", "patient_id", "encounter_id", "payload", "created_at"),
    "bills": ("bill_id", "encounter_id", "patient_id", "total_cents", "insurance_cents",
              "patient_cents", "status", "created_at", "paid_at"),
    "cancellation_fees": ("appt_id", "fee_cents", "at"),
    "referrals": ("referral_id", "encounter_id", "patient_id", "from_dept", "to_dept", "created_at"),
}
EXPECTED_INDEXES = (
    "idx_appointments_doctor_slot", "idx_appointments_patient", "idx_encounters_patient",
    "idx_prescriptions_encounter", "idx_lab_orders_encounter", "idx_notifications_encounter",
    "idx_bills_patient", "idx_referrals_patient",
)


def test_init_db_idempotent_and_schema() -> None:
    conn = sqlite3.connect(":memory:")
    ew.init_db(conn)
    ew.init_db(conn)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(EXPECTED_COLUMNS) <= tables
    assert "sqlite_sequence" in tables or "notifications" in tables
    for table, cols in EXPECTED_COLUMNS.items():
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        assert tuple(row[1] for row in info) == cols, table
    indexes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'")}
    assert set(EXPECTED_INDEXES) == indexes
    # idempotent re-run keeps data
    ew.register_patient(conn, P1, "alice", ["sulfa"])
    ew.init_db(conn)
    row = conn.execute("SELECT name, allergies FROM patients WHERE patient_id = ?", (P1,)).fetchone()
    assert row == ("alice", "sulfa")
    # CHECK constraints
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO appointments VALUES('a_bad', ?, ?, ?, 1.0, 'BAD', 0.0)", (P1, GEN, D1))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO prescriptions VALUES('rx_bad', 'e', 'aspirin', 0, 'ACTIVE', 0.0)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO prescriptions VALUES('rx_bad2', 'e', 'aspirin', 2001, 'ACTIVE', 0.0)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO drug_prices VALUES('aspirin', -1)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO bills VALUES('b', 'e', ?, -1, 0, 0, 'ISSUED', 0.0, NULL)", (P1,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO notifications(kind, patient_id, encounter_id, payload, created_at) "
                     "VALUES('OTHER', ?, 'e', 'x', 0.0)", (P1,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO referrals VALUES('r_bad', 'e', ?, 'A', 'A', 0.0)", (P1,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO lab_orders VALUES('l_bad', 'e', 'X', NULL, NULL, NULL, 'BAD', 'ORDERED')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO lab_orders VALUES('l_bad2', 'e', 'X', NULL, NULL, NULL, NULL, 'BAD')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO encounters VALUES('e_bad', 'a', ?, ?, ?, 'BAD', NULL, NULL)", (P1, D1, GEN))


def test_identifier_and_number_guards() -> None:
    conn = _fresh()
    enc = _start(conn)
    # identifiers: empty / whitespace / non-str -> ValueError
    for bad in ("", "   ", 123, None):
        with pytest.raises(ValueError):
            ew.register_patient(conn, bad, "alice", [])
        with pytest.raises(ValueError):
            ew.register_patient(conn, "p_new", bad, [])
        with pytest.raises(ValueError):
            ew.set_drug_price(conn, bad, 100)
        with pytest.raises(ValueError):
            ew.book_appointment(conn, bad, P1, GEN, D1, 5000.0, 0.0)
        with pytest.raises(ValueError):
            ew.book_appointment(conn, "a_new", bad, GEN, D1, 5000.0, 0.0)
        with pytest.raises(ValueError):
            ew.book_appointment(conn, "a_new", P1, bad, D1, 5000.0, 0.0)
        with pytest.raises(ValueError):
            ew.book_appointment(conn, "a_new", P1, GEN, bad, 5000.0, 0.0)
        with pytest.raises(ValueError):
            ew.check_in(conn, bad, 1000.0)
        with pytest.raises(ValueError):
            ew.start_encounter(conn, bad, D1, 1000.0)
        with pytest.raises(ValueError):
            ew.start_encounter(conn, enc, bad, 1000.0)
        with pytest.raises(ValueError):
            ew.prescribe(conn, bad, enc, "aspirin", 100)
        with pytest.raises(ValueError):
            ew.prescribe(conn, "rx_new", bad, "aspirin", 100)
        with pytest.raises(ValueError):
            ew.prescribe(conn, "rx_new", enc, bad, 100)
        with pytest.raises(ValueError):
            ew.order_lab(conn, bad, enc, "WBC")
        with pytest.raises(ValueError):
            ew.order_lab(conn, "lab_new", bad, "WBC")
        with pytest.raises(ValueError):
            ew.order_lab(conn, "lab_new", enc, bad)
        with pytest.raises(ValueError):
            ew.record_lab_result(conn, bad, 10.0, 1.0, 20.0)
        with pytest.raises(ValueError):
            ew.close_encounter(conn, bad, 100.0)
        with pytest.raises(ValueError):
            ew.pay_bill(conn, bad, 1, 100.0)
        with pytest.raises(ValueError):
            ew.cancel_appointment(conn, bad, 100.0)
        with pytest.raises(ValueError):
            ew.refer(conn, bad, enc, CARD)
        with pytest.raises(ValueError):
            ew.refer(conn, "ref_new", bad, CARD)
        with pytest.raises(ValueError):
            ew.refer(conn, "ref_new", enc, bad)
        with pytest.raises(ValueError):
            ew.patient_summary(conn, bad)
    # numeric guards: bool / NaN / Inf / str / None for timestamps
    for bad_num in (True, False, float("nan"), float("inf"), float("-inf"), "1000", None):
        with pytest.raises(ValueError):
            ew.book_appointment(conn, "a_num", P1, GEN, D1, bad_num, 0.0)
        with pytest.raises(ValueError):
            ew.book_appointment(conn, "a_num", P1, GEN, D1, 5000.0, bad_num)
        with pytest.raises(ValueError):
            ew.check_in(conn, "a_alpha", bad_num)
        with pytest.raises(ValueError):
            ew.start_encounter(conn, enc, D1, bad_num)
        with pytest.raises(ValueError):
            ew.prescribe(conn, "rx_num", enc, "aspirin", 100, now=bad_num)
        with pytest.raises(ValueError):
            ew.record_lab_result(conn, "lab_new", 1.0, 0.0, 10.0, now=bad_num)
        with pytest.raises(ValueError):
            ew.close_encounter(conn, enc, bad_num)
        with pytest.raises(ValueError):
            ew.pay_bill(conn, "bill-enc-a_alpha", 1, bad_num)
        with pytest.raises(ValueError):
            ew.cancel_appointment(conn, "a_alpha", bad_num)
        with pytest.raises(ValueError):
            ew.refer(conn, "ref_num", enc, CARD, now=bad_num)
    # price guard
    for bad_price in (True, False, 1.5, "100", None):
        with pytest.raises(ValueError):
            ew.set_drug_price(conn, "aspirin", bad_price)
    with pytest.raises(ValueError):
        ew.set_drug_price(conn, "aspirin", -1)
    # nothing slipped into the DB
    assert conn.execute("SELECT COUNT(*) FROM appointments WHERE appt_id IN ('a_num', 'a_new')").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM drug_prices").fetchone()[0] == 0


def test_register_patient_normalization_and_duplicate() -> None:
    conn = _fresh()
    ew.register_patient(conn, "p_new", "dave", ["Penicillin", "penicillin", " Sulfa ", "", "   "])
    row = conn.execute("SELECT name, allergies FROM patients WHERE patient_id = 'p_new'").fetchone()
    assert row == ("dave", "penicillin,sulfa")
    ew.register_patient(conn, "p_new2", "dave", None)
    assert conn.execute("SELECT allergies FROM patients WHERE patient_id = 'p_new2'").fetchone()[0] == ""
    ew.register_patient(conn, "p_new3", "dave", ("Zinc", "aspirin", "Aspirin", " beta "))
    assert conn.execute("SELECT allergies FROM patients WHERE patient_id = 'p_new3'").fetchone()[0] == (
        "aspirin,beta,zinc")
    with pytest.raises(ew.DuplicatePatient):
        ew.register_patient(conn, P1, "alice", [])
    # empty name / id leave no row
    for bad in ("", "   ", 123):
        with pytest.raises(ValueError):
            ew.register_patient(conn, bad, "x", [])
        with pytest.raises(ValueError):
            ew.register_patient(conn, "p_bad", bad, [])
    with pytest.raises(ValueError):
        ew.register_patient(conn, "p_bad_list", "x", "penicillin")
    with pytest.raises(ValueError):
        ew.register_patient(conn, "p_bad_list", "x", [1])
    with pytest.raises(ValueError):
        ew.register_patient(conn, "p_bad_list", "x", ["ok", None])
    assert conn.execute("SELECT COUNT(*) FROM patients WHERE patient_id LIKE 'p_bad%'").fetchone()[0] == 0


def test_set_drug_price_upsert() -> None:
    conn = _fresh()
    assert ew.set_drug_price(conn, " Amoxicillin ", 3000) == 3000
    assert conn.execute("SELECT drug, price_cents FROM drug_prices").fetchall() == [("amoxicillin", 3000)]
    assert ew.set_drug_price(conn, "amoxicillin", 2500) == 2500
    assert conn.execute("SELECT price_cents FROM drug_prices WHERE drug = 'amoxicillin'").fetchone()[0] == 2500
    assert ew.set_drug_price(conn, "aspirin", 0) == 0
    assert _count(conn, "drug_prices") == 2


def test_book_appointment_validation_order() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownPatient):
        ew.book_appointment(conn, "a_alpha", "p_ghost", GEN, D1, 1000.0, 0.0)
    with pytest.raises(ew.InvalidSlot):
        ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 0.0, 0.0)
    with pytest.raises(ew.InvalidSlot):
        ew.book_appointment(conn, "a_alpha", P1, GEN, D1, -10.0, 0.0)
    out = ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 100.0)
    assert out == {"appt_id": "a_alpha", "status": "BOOKED", "slot_at": 1000.0}
    row = conn.execute("SELECT patient_id, dept, doctor_id, slot_at, status, created_at "
                       "FROM appointments WHERE appt_id = 'a_alpha'").fetchone()
    assert row == (P1, GEN, D1, 1000.0, "BOOKED", 100.0)
    # order: UnknownPatient before DuplicateAppointment before InvalidSlot before SlotConflict
    with pytest.raises(ew.UnknownPatient):
        ew.book_appointment(conn, "a_alpha", "p_ghost", GEN, D1, 0.0, 0.0)
    with pytest.raises(ew.DuplicateAppointment):
        ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 0.0, 0.0)
    with pytest.raises(ew.InvalidSlot):
        ew.book_appointment(conn, "a_beta", P1, GEN, D1, 1000.0, 1000.0)
    with pytest.raises(ew.SlotConflict):
        ew.book_appointment(conn, "a_beta", P2, GEN, D1, 1000.0, 0.0)
    # fractional future is allowed
    out2 = ew.book_appointment(conn, "a_early", P2, GEN, D2, 1000.0001, 1000.0)
    assert out2["slot_at"] == 1000.0001


def test_book_appointment_conflict_rules() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    with pytest.raises(ew.SlotConflict):
        ew.book_appointment(conn, "a_beta", P2, GEN, D1, 1000.0, 0.0)
    # different doctor same slot is fine
    ew.book_appointment(conn, "a_beta", P2, GEN, D2, 1000.0, 0.0)
    # same doctor different slot is fine
    ew.book_appointment(conn, "a_gamma", P2, GEN, D1, 2000.0, 0.0)
    # CHECKED_IN still blocks the slot
    ew.check_in(conn, "a_alpha", 1000.0)
    with pytest.raises(ew.SlotConflict):
        ew.book_appointment(conn, "a_delta", P2, GEN, D1, 1000.0, 0.0)
    # cancelled slot becomes free again
    ew.book_appointment(conn, "a_eps", P2, CARD, D1, 3000.0, 0.0)
    assert ew.cancel_appointment(conn, "a_eps", 3000.0 - 86400.0) == 0
    ew.book_appointment(conn, "a_zeta", P1, CARD, D1, 3000.0, 0.0)
    # late-cancelled slot also free; NO_SHOW also free
    ew.book_appointment(conn, "a_cancel", P2, CARD, D2, 4000.0, 0.0)
    assert ew.cancel_appointment(conn, "a_cancel", 4000.0 - 10.0) == 2000
    ew.book_appointment(conn, "a_rebook", P1, CARD, D2, 4000.0, 0.0)
    ew.book_appointment(conn, "a_late", P2, CARD, D3, 5000.0, 0.0)
    with pytest.raises(ew.CheckInWindowExpired):
        ew.check_in(conn, "a_late", 5000.0 + 1800.01)
    ew.book_appointment(conn, "a_noshow", P1, CARD, D3, 5000.0, 0.0)
    # int vs float exact equality
    ew.book_appointment(conn, "a_conf", P2, NEURO, D1, 9000.0, 0.0)
    with pytest.raises(ew.SlotConflict):
        ew.book_appointment(conn, "a_dup", P1, NEURO, D1, 9000, 0.0)


def test_check_in_grace_boundaries_and_no_show() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    # exact boundary is allowed
    enc = ew.check_in(conn, "a_alpha", 2800.0)
    assert enc == "enc-a_alpha"
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "CHECKED_IN"
    row = conn.execute("SELECT appt_id, patient_id, doctor_id, dept, status, opened_at, closed_at "
                       "FROM encounters WHERE encounter_id = 'enc-a_alpha'").fetchone()
    assert row == ("a_alpha", P1, D1, GEN, "CHECKED_IN", None, None)
    with pytest.raises(ew.AppointmentStateError):
        ew.check_in(conn, "a_alpha", 2801.0)
    # early check-in is allowed
    ew.book_appointment(conn, "a_early", P1, GEN, D2, 5000.0, 0.0)
    assert ew.check_in(conn, "a_early", 0.0) == "enc-a_early"
    # just past the boundary -> NO_SHOW persists and the exception is raised
    ew.book_appointment(conn, "a_noshow", P1, GEN, D3, 3000.0, 0.0)
    with pytest.raises(ew.CheckInWindowExpired):
        ew.check_in(conn, "a_noshow", 4800.01)
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_noshow'").fetchone()[0] == "NO_SHOW"
    assert conn.execute("SELECT COUNT(*) FROM encounters WHERE encounter_id = 'enc-a_noshow'").fetchone()[0] == 0
    with pytest.raises(ew.AppointmentStateError):
        ew.check_in(conn, "a_noshow", 4801.0)
    with pytest.raises(ew.AppointmentStateError):
        ew.cancel_appointment(conn, "a_noshow", 4801.0)
    # cancelled appointment cannot check in
    ew.book_appointment(conn, "a_cancel", P1, GEN, D1, 9000.0, 0.0)
    ew.cancel_appointment(conn, "a_cancel", 0.0)
    with pytest.raises(ew.AppointmentStateError):
        ew.check_in(conn, "a_cancel", 9000.0)
    with pytest.raises(ew.UnknownAppointment):
        ew.check_in(conn, "a_missing", 1.0)


def test_check_in_rollback_on_encounter_insert_failure() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    conn.execute("CREATE TRIGGER fail_enc BEFORE INSERT ON encounters "
                 "BEGIN SELECT RAISE(ABORT, 'boom'); END;")
    with pytest.raises(sqlite3.DatabaseError):
        ew.check_in(conn, "a_alpha", 1000.0)
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "BOOKED"
    assert _count(conn, "encounters") == 0
    conn.execute("DROP TRIGGER fail_enc")
    assert ew.check_in(conn, "a_alpha", 1000.0) == "enc-a_alpha"
    assert _count(conn, "encounters") == 1


def test_start_encounter_state_and_forbidden_order() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownEncounter):
        ew.start_encounter(conn, "enc-missing", D1, 1010.0)
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    # wrong doctor on CHECKED_IN -> Forbidden, state unchanged
    with pytest.raises(ew.Forbidden):
        ew.start_encounter(conn, enc, D2, 1010.0)
    assert conn.execute("SELECT status FROM encounters WHERE encounter_id = ?", (enc,)).fetchone()[0] == "CHECKED_IN"
    ew.start_encounter(conn, enc, D1, 1010.0)
    row = conn.execute("SELECT status, opened_at, closed_at FROM encounters WHERE encounter_id = ?", (enc,)).fetchone()
    assert row == ("IN_PROGRESS", 1010.0, None)
    # state is checked before doctor once IN_PROGRESS
    with pytest.raises(ew.EncounterStateError):
        ew.start_encounter(conn, enc, D2, 1020.0)
    with pytest.raises(ew.EncounterStateError):
        ew.start_encounter(conn, enc, D1, 1020.0)


def test_prescribe_dose_bounds_and_validation_order() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    # state is checked before dose
    with pytest.raises(ew.EncounterStateError):
        ew.prescribe(conn, "rx_alpha", enc, "aspirin", 0)
    ew.start_encounter(conn, enc, D1, 1010.0)
    for bad_dose in (0, -5, 2001, True, False, 1.5, "100", None, float("nan"), float("inf")):
        with pytest.raises(ew.InvalidDose):
            ew.prescribe(conn, "rx_alpha", enc, "aspirin", bad_dose)
    with pytest.raises(ew.UnknownEncounter):
        ew.prescribe(conn, "rx_alpha", "enc-missing", "aspirin", 100)
    assert _count(conn, "prescriptions") == 0
    assert ew.prescribe(conn, "rx_min", enc, "Aspirin", 1) == "rx_min"
    assert ew.prescribe(conn, "rx_max", enc, "aspirin", 2000, now=55.5) == "rx_max"
    row = conn.execute("SELECT encounter_id, drug, dose_mg, status, created_at FROM prescriptions "
                       "WHERE rx_id = 'rx_max'").fetchone()
    assert row == (enc, "aspirin", 2000, "ACTIVE", 55.5)
    with pytest.raises(ew.DuplicatePrescription):
        ew.prescribe(conn, "rx_min", enc, "aspirin", 100)
    # duplicate is checked before dose: even an invalid dose on a duplicate id is DuplicatePrescription
    with pytest.raises(ew.DuplicatePrescription):
        ew.prescribe(conn, "rx_min", enc, "aspirin", 0)


def test_prescribe_allergy_case_insensitive_and_normalized() -> None:
    conn = _fresh()
    ew.register_patient(conn, "p_extra", "dave", ["Penicillin", " Sulfa "])
    ew.book_appointment(conn, "a_alpha", "p_extra", GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    ew.start_encounter(conn, enc, D1, 1010.0)
    for drug in ("PENICILLIN", "penicillin", " Penicillin ", "sulfa", "SULFA"):
        with pytest.raises(ew.AllergyConflict):
            ew.prescribe(conn, "rx_alpha", enc, drug, 500)
    assert _count(conn, "prescriptions") == 0
    assert ew.prescribe(conn, "rx_alpha", enc, "Ibuprofen", 500) == "rx_alpha"
    assert conn.execute("SELECT drug FROM prescriptions WHERE rx_id = 'rx_alpha'").fetchone()[0] == "ibuprofen"


def test_order_lab_validation_and_duplicate() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    with pytest.raises(ew.EncounterStateError):
        ew.order_lab(conn, "lab_alpha", enc, "WBC")
    ew.start_encounter(conn, enc, D1, 1010.0)
    with pytest.raises(ew.UnknownEncounter):
        ew.order_lab(conn, "lab_alpha", "enc-missing", "WBC")
    assert ew.order_lab(conn, "lab_alpha", enc, "WBC") == "lab_alpha"
    row = conn.execute("SELECT encounter_id, test_code, value, ref_low, ref_high, flag, status "
                       "FROM lab_orders WHERE lab_id = 'lab_alpha'").fetchone()
    assert row == (enc, "WBC", None, None, None, None, "ORDERED")
    with pytest.raises(ew.DuplicateLabOrder):
        ew.order_lab(conn, "lab_alpha", enc, "CRP")


def test_record_lab_result_flag_boundaries() -> None:
    conn = _fresh()
    enc = _start(conn)
    # ref range 10..20
    cases = [
        ("lab_hi", 30.0, "CRITICAL_HIGH"),
        ("lab_alpha", 29.999, "HIGH"),
        ("lab_beta", 20.001, "HIGH"),
        ("lab_gamma", 20.0, "NORMAL"),
        ("lab_x", 19.9, "NORMAL"),
        ("lab_dup", 10.0, "NORMAL"),
        ("lab_lo", 9.999, "LOW"),
        ("lab_hi2", 5.001, "LOW"),
        ("lab_hi3", 5.0, "CRITICAL_LOW"),
        ("lab_hi4", 4.999, "CRITICAL_LOW"),
        ("lab_hi5", 0.0, "CRITICAL_LOW"),
    ]
    for lab_id, value, flag in cases:
        ew.order_lab(conn, lab_id, enc, "WBC")
        assert ew.record_lab_result(conn, lab_id, value, 10.0, 20.0, 500.0) == flag, (lab_id, value)
        row = conn.execute("SELECT value, ref_low, ref_high, flag, status FROM lab_orders WHERE lab_id = ?",
                           (lab_id,)).fetchone()
        assert row == (value, 10.0, 20.0, flag, "DONE"), lab_id
    # degenerate ref_low == 0: 0 is NORMAL, not CRITICAL_LOW; no LOW/CRITICAL_LOW possible below 0
    zero_cases = [("lab_z1", 0.0, "NORMAL"), ("lab_z2", 0.001, "NORMAL"), ("lab_z3", 10.0, "NORMAL"),
                  ("lab_z4", 10.01, "HIGH"), ("lab_z5", 15.0, "CRITICAL_HIGH"), ("lab_z6", 5.0, "NORMAL")]
    for lab_id, value, flag in zero_cases:
        ew.order_lab(conn, lab_id, enc, "CRP")
        assert ew.record_lab_result(conn, lab_id, value, 0.0, 10.0, 600.0) == flag, (lab_id, value)


def test_record_lab_result_notifications_and_state() -> None:
    conn = _fresh()
    enc = _start(conn)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    ew.order_lab(conn, "lab_beta", enc, "CRP")
    ew.order_lab(conn, "lab_gamma", enc, "POTASSIUM")
    ew.order_lab(conn, "lab_hi", enc, "TROPONIN")
    assert ew.record_lab_result(conn, "lab_alpha", 30.0, 10.0, 20.0, 700.0) == "CRITICAL_HIGH"
    assert ew.record_lab_result(conn, "lab_beta", 25.0, 10.0, 20.0, 701.0) == "HIGH"
    assert ew.record_lab_result(conn, "lab_gamma", 4.0, 10.0, 20.0, 702.0) == "CRITICAL_LOW"
    assert ew.record_lab_result(conn, "lab_hi", 15.0, 10.0, 20.0, 703.0) == "NORMAL"
    notif = conn.execute("SELECT kind, patient_id, encounter_id, payload, created_at FROM notifications "
                         "ORDER BY notification_id ASC").fetchall()
    assert notif == [
        ("CRITICAL_LAB", P1, enc, "WBC:CRITICAL_HIGH", 700.0),
        ("CRITICAL_LAB", P1, enc, "POTASSIUM:CRITICAL_LOW", 702.0),
    ]
    # a DONE lab cannot take a second result, even with an invalid value (state checked first)
    with pytest.raises(ew.EncounterStateError):
        ew.record_lab_result(conn, "lab_alpha", 1.0, 10.0, 20.0, 704.0)
    with pytest.raises(ew.EncounterStateError):
        ew.record_lab_result(conn, "lab_alpha", float("nan"), 10.0, 20.0, 704.0)
    assert _count(conn, "notifications") == 2


def test_record_lab_result_invalid_values_and_unknown_lab() -> None:
    conn = _fresh()
    enc = _start(conn)
    with pytest.raises(ew.UnknownLab):
        ew.record_lab_result(conn, "lab_missing", 1.0, 10.0, 20.0, 1.0)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    bad_calls = [
        (1.0, 20.0, 10.0),   # ref_high < ref_low
        (1.0, 10.0, 10.0),   # ref_high == ref_low
        (-1.0, 10.0, 20.0),  # value < 0
        (1.0, -1.0, 20.0),   # ref_low < 0
        (float("nan"), 10.0, 20.0),
        (float("inf"), 10.0, 20.0),
        (1.0, float("nan"), 20.0),
        (1.0, 10.0, float("inf")),
        (True, 10.0, 20.0),
        (1.0, True, 20.0),
        ("5", 10.0, 20.0),
        (1.0, None, 20.0),
    ]
    for value, low, high in bad_calls:
        with pytest.raises(ew.InvalidLabValue):
            ew.record_lab_result(conn, "lab_alpha", value, low, high, 1.0)
    row = conn.execute("SELECT value, ref_low, ref_high, flag, status FROM lab_orders "
                       "WHERE lab_id = 'lab_alpha'").fetchone()
    assert row == (None, None, None, None, "ORDERED")
    assert _count(conn, "notifications") == 0


def test_record_lab_result_rollback_on_notify_failure() -> None:
    conn = _fresh()
    enc = _start(conn)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    conn.execute("CREATE TRIGGER fail_notif BEFORE INSERT ON notifications "
                 "BEGIN SELECT RAISE(ABORT, 'boom'); END;")
    with pytest.raises(sqlite3.DatabaseError):
        ew.record_lab_result(conn, "lab_alpha", 30.0, 10.0, 20.0, 900.0)
    row = conn.execute("SELECT value, ref_low, ref_high, flag, status FROM lab_orders "
                       "WHERE lab_id = 'lab_alpha'").fetchone()
    assert row == (None, None, None, None, "ORDERED")
    assert _count(conn, "notifications") == 0
    conn.execute("DROP TRIGGER fail_notif")
    assert ew.record_lab_result(conn, "lab_alpha", 30.0, 10.0, 20.0, 901.0) == "CRITICAL_HIGH"
    assert _count(conn, "notifications") == 1


def test_close_encounter_validation_order() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownEncounter):
        ew.close_encounter(conn, "enc-missing", 100.0)
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    with pytest.raises(ew.EncounterStateError):
        ew.close_encounter(conn, enc, 1001.0)
    # even with an ACTIVE prescription present, a CHECKED_IN encounter cannot be closed
    ew.set_drug_price(conn, "aspirin", 1000)
    conn.execute("INSERT INTO prescriptions(rx_id, encounter_id, drug, dose_mg, status, created_at) "
                 "VALUES('rx_alpha', ?, 'aspirin', 100, 'ACTIVE', 0.0)", (enc,))
    conn.commit()
    with pytest.raises(ew.EncounterStateError):
        ew.close_encounter(conn, enc, 1002.0)
    assert _count(conn, "bills") == 0
    conn.execute("DELETE FROM prescriptions WHERE rx_id = 'rx_alpha'")
    conn.commit()
    ew.start_encounter(conn, enc, D1, 1010.0)
    with pytest.raises(ew.EncounterStateError):
        ew.close_encounter(conn, enc, 1020.0)
    ew.prescribe(conn, "rx_alpha", enc, "amoxicillin", 500)
    with pytest.raises(ew.UnknownDrugPrice):
        ew.close_encounter(conn, enc, 1020.0)
    # no half-written state after a failed close
    assert _count(conn, "bills") == 0
    assert conn.execute("SELECT status FROM encounters WHERE encounter_id = ?", (enc,)).fetchone()[0] == "IN_PROGRESS"
    assert conn.execute("SELECT status FROM prescriptions WHERE rx_id = 'rx_alpha'").fetchone()[0] == "ACTIVE"


def test_close_encounter_bill_math_rounding_and_status() -> None:
    conn = _fresh()
    ew.set_drug_price(conn, "aspirin", 0)
    enc1 = _start(conn, appt="a_alpha", doctor=D1, slot=1000.0)
    ew.prescribe(conn, "rx_alpha", enc1, "aspirin", 100)
    bill1 = ew.close_encounter(conn, enc1, 2000.0)
    assert bill1 == "bill-enc-a_alpha"
    row = conn.execute("SELECT encounter_id, patient_id, total_cents, insurance_cents, patient_cents, "
                       "status, created_at, paid_at FROM bills WHERE bill_id = ?", (bill1,)).fetchone()
    assert row == (enc1, P1, 5000, 3500, 1500, "ISSUED", 2000.0, None)
    assert conn.execute("SELECT status, closed_at, opened_at FROM encounters WHERE encounter_id = ?",
                        (enc1,)).fetchone() == ("CLOSED", 2000.0, 1010.0)
    assert conn.execute("SELECT status FROM prescriptions WHERE rx_id = 'rx_alpha'").fetchone()[0] == "COMPLETED"
    with pytest.raises(ew.EncounterStateError):
        ew.close_encounter(conn, enc1, 2001.0)
    # floor rounding: total = 5001 -> eligible = 3500 (not rounded up), patient = 1501
    ew.set_drug_price(conn, "amoxicillin", 1)
    enc2 = _start(conn, appt="a_beta", doctor=D2, slot=3000.0)
    ew.prescribe(conn, "rx_beta", enc2, "amoxicillin", 100)
    bill2 = ew.close_encounter(conn, enc2, 4000.0)
    row2 = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                        (bill2,)).fetchone()
    assert row2 == (5001, 3500, 1501)
    # multiple prescriptions all charged
    ew.set_drug_price(conn, "aspirin", 2000)
    ew.set_drug_price(conn, "ibuprofen", 3000)
    enc3 = _start(conn, appt="a_gamma", doctor=D3, slot=5000.0)
    ew.prescribe(conn, "rx_gamma", enc3, "ibuprofen", 100)
    ew.prescribe(conn, "rx_alpha2", enc3, "aspirin", 100)
    bill3 = ew.close_encounter(conn, enc3, 6000.0)
    row3 = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                        (bill3,)).fetchone()
    assert row3 == (10000, 7000, 3000)


def test_close_encounter_rollback_on_update_failure() -> None:
    conn = _fresh()
    ew.set_drug_price(conn, "aspirin", 1000)
    enc = _start(conn)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    conn.execute("CREATE TRIGGER fail_close BEFORE UPDATE ON encounters "
                 "BEGIN SELECT RAISE(ABORT, 'boom'); END;")
    with pytest.raises(sqlite3.DatabaseError):
        ew.close_encounter(conn, enc, 2000.0)
    assert _count(conn, "bills") == 0
    assert conn.execute("SELECT status FROM encounters WHERE encounter_id = ?", (enc,)).fetchone()[0] == "IN_PROGRESS"
    assert conn.execute("SELECT status FROM prescriptions WHERE rx_id = 'rx_alpha'").fetchone()[0] == "ACTIVE"
    conn.execute("DROP TRIGGER fail_close")
    assert ew.close_encounter(conn, enc, 2001.0) == "bill-enc-a_alpha"
    assert _count(conn, "bills") == 1


def test_close_encounter_ignores_completed_prescriptions() -> None:
    conn = _fresh()
    enc = _start(conn)
    ew.set_drug_price(conn, "aspirin", 1000)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    # a pre-completed prescription with an unconfigured drug must not be charged
    conn.execute("INSERT INTO prescriptions(rx_id, encounter_id, drug, dose_mg, status, created_at) "
                 "VALUES('rx_beta', ?, 'vancomycin', 100, 'COMPLETED', 0.0)", (enc,))
    conn.commit()
    bill = ew.close_encounter(conn, enc, 2000.0)
    row = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                       (bill,)).fetchone()
    assert row == (6000, 4200, 1800)


def test_insurance_cap_accumulation_and_patient_isolation() -> None:
    conn = _fresh()
    ew.set_drug_price(conn, "biologic", 500000)
    bills: list[tuple[int, int, int]] = []
    for idx in range(1, 5):
        enc = _start(conn, appt=f"a_alpha{idx}", doctor=f"dr_alpha{idx}", slot=1000.0 * idx)
        ew.prescribe(conn, f"rx_alpha{idx}", enc, "biologic", 100)
        bill_id = ew.close_encounter(conn, enc, 5000.0 + idx)
        row = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                           (bill_id,)).fetchone()
        bills.append((int(row[0]), int(row[1]), int(row[2])))
    assert bills[0] == (505000, 353500, 151500)
    assert bills[1] == (505000, 146500, 358500)
    assert bills[2] == (505000, 0, 505000)
    assert bills[3] == (505000, 0, 505000)
    # paying a bill does not free the cap
    ew.pay_bill(conn, "bill-enc-a_alpha1", 151500, 9000.0)
    summary = ew.patient_summary(conn, P1)
    assert summary["completed_encounters"] == 4
    assert summary["paid_cents"] == 151500
    assert summary["insurance_cents"] == 500000
    # another patient still has their own full cap
    ew.set_drug_price(conn, "aspirin", 495000)
    enc_b = _start(conn, appt="a_beta", patient=P2, doctor=D2, slot=20000.0)
    ew.prescribe(conn, "rx_beta", enc_b, "aspirin", 100)
    bill_b = ew.close_encounter(conn, enc_b, 21000.0)
    row_b = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                         (bill_b,)).fetchone()
    assert row_b == (500000, 350000, 150000)
    # partial remaining cap for P2: used 350000 -> remaining 150000
    enc_b2 = _start(conn, appt="a_beta2", patient=P2, doctor=D2, slot=30000.0)
    ew.prescribe(conn, "rx_beta2", enc_b2, "aspirin", 100)
    bill_b2 = ew.close_encounter(conn, enc_b2, 31000.0)
    row_b2 = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                          (bill_b2,)).fetchone()
    assert row_b2 == (500000, 150000, 350000)
    enc_b3 = _start(conn, appt="a_beta3", patient=P2, doctor=D2, slot=40000.0)
    ew.prescribe(conn, "rx_beta3", enc_b3, "aspirin", 100)
    bill_b3 = ew.close_encounter(conn, enc_b3, 41000.0)
    assert conn.execute("SELECT insurance_cents FROM bills WHERE bill_id = ?", (bill_b3,)).fetchone()[0] == 0
    # exact cap hit: total 714286 -> 70% = 500000
    ew.set_drug_price(conn, "vancomycin", 709286)
    enc_c = _start(conn, appt="a_gamma", patient=P3, doctor=D3, slot=50000.0)
    ew.prescribe(conn, "rx_gamma", enc_c, "vancomycin", 100)
    bill_c = ew.close_encounter(conn, enc_c, 51000.0)
    row_c = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                         (bill_c,)).fetchone()
    assert row_c == (714286, 500000, 214286)


def test_pay_bill_validation() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownBill):
        ew.pay_bill(conn, "bill-missing", 1, 100.0)
    ew.set_drug_price(conn, "aspirin", 3000)
    enc = _start(conn)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    bill = ew.close_encounter(conn, enc, 2000.0)  # total 8000 -> ins 5600 -> patient 2400
    for bad in (2399, 2401, 0, -2400, 2399.9, 2400.9, 2400.0, True, False, "2400", None):
        with pytest.raises(ew.InvalidPayment):
            ew.pay_bill(conn, bill, bad, 2001.0)
    assert conn.execute("SELECT status, paid_at FROM bills WHERE bill_id = ?", (bill,)).fetchone() == ("ISSUED", None)
    ew.pay_bill(conn, bill, 2400, 2001.0)
    assert conn.execute("SELECT status, paid_at FROM bills WHERE bill_id = ?", (bill,)).fetchone() == ("PAID", 2001.0)
    # state is checked before the amount
    with pytest.raises(ew.BillStateError):
        ew.pay_bill(conn, bill, 1, 2002.0)
    with pytest.raises(ew.BillStateError):
        ew.pay_bill(conn, bill, 2400, 2002.0)


def test_cancel_appointment_window_fees_and_rebook() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownAppointment):
        ew.cancel_appointment(conn, "a_missing", 0.0)
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 100000.0, 0.0)
    # exact free boundary: 86400 seconds before slot
    assert ew.cancel_appointment(conn, "a_alpha", 100000.0 - 86400.0) == 0
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "CANCELLED"
    fee = conn.execute("SELECT fee_cents, at FROM cancellation_fees WHERE appt_id = 'a_alpha'").fetchone()
    assert fee == (0, 100000.0 - 86400.0)
    with pytest.raises(ew.AppointmentStateError):
        ew.cancel_appointment(conn, "a_alpha", 0.0)
    ew.book_appointment(conn, "a_beta", P1, GEN, D1, 200000.0, 0.0)
    assert ew.cancel_appointment(conn, "a_beta", 200000.0 - 86400.0 + 0.01) == 2000
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_beta'").fetchone()[0] == "CANCELLED_LATE"
    assert conn.execute("SELECT fee_cents, at FROM cancellation_fees WHERE appt_id = 'a_beta'").fetchone() == (
        2000, 200000.0 - 86400.0 + 0.01)
    # after the slot has passed the late fee still applies
    ew.book_appointment(conn, "a_gamma", P1, GEN, D2, 300000.0, 0.0)
    assert ew.cancel_appointment(conn, "a_gamma", 300000.0 + 100.0) == 2000
    # CHECKED_IN appointment cannot be cancelled
    ew.book_appointment(conn, "a_eps", P1, GEN, D3, 400000.0, 0.0)
    ew.check_in(conn, "a_eps", 400000.0)
    with pytest.raises(ew.AppointmentStateError):
        ew.cancel_appointment(conn, "a_eps", 400001.0)
    # cancelling frees the doctor slot
    ew.book_appointment(conn, "a_cancel", P2, CARD, D1, 500000.0, 0.0)
    assert ew.cancel_appointment(conn, "a_cancel", 0.0) == 0
    ew.book_appointment(conn, "a_rebook", P2, CARD, D1, 500000.0, 0.0)
    assert conn.execute("SELECT COUNT(*) FROM appointments WHERE appt_id = 'a_rebook'").fetchone()[0] == 1


def test_cancel_rollback_on_fee_failure() -> None:
    conn = _fresh()
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 100000.0, 0.0)
    conn.execute("CREATE TRIGGER fail_fee BEFORE INSERT ON cancellation_fees "
                 "BEGIN SELECT RAISE(ABORT, 'boom'); END;")
    with pytest.raises(sqlite3.DatabaseError):
        ew.cancel_appointment(conn, "a_alpha", 0.0)
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "BOOKED"
    assert _count(conn, "cancellation_fees") == 0
    conn.execute("DROP TRIGGER fail_fee")
    assert ew.cancel_appointment(conn, "a_alpha", 0.0) == 0
    assert conn.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "CANCELLED"


def test_refer_rules() -> None:
    conn = _fresh()
    with pytest.raises(ew.UnknownEncounter):
        ew.refer(conn, "ref_alpha", "enc-missing", CARD)
    ew.book_appointment(conn, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    enc = ew.check_in(conn, "a_alpha", 1000.0)
    with pytest.raises(ew.EncounterStateError):
        ew.refer(conn, "ref_alpha", enc, CARD)
    ew.start_encounter(conn, enc, D1, 1010.0)
    with pytest.raises(ew.SameDeptReferral):
        ew.refer(conn, "ref_same", enc, GEN)
    # exact, case-sensitive comparison: lowercase / padded variants are NOT the same dept
    assert ew.refer(conn, "ref_case", enc, "dept_gen", 1100.0) == "ref_case"
    assert ew.refer(conn, "ref_alpha", enc, CARD, 1200.0) == "ref_alpha"
    row = conn.execute("SELECT encounter_id, patient_id, from_dept, to_dept, created_at FROM referrals "
                       "WHERE referral_id = 'ref_alpha'").fetchone()
    assert row == (enc, P1, GEN, CARD, 1200.0)
    with pytest.raises(ew.DuplicateReferral):
        ew.refer(conn, "ref_alpha", enc, NEURO)
    # duplicate is checked before same-dept
    with pytest.raises(ew.DuplicateReferral):
        ew.refer(conn, "ref_alpha", enc, GEN)
    assert ew.refer(conn, "ref_beta", enc, ORTHO) == "ref_beta"
    assert conn.execute("SELECT created_at FROM referrals WHERE referral_id = 'ref_beta'").fetchone()[0] == 0.0
    ew.set_drug_price(conn, "aspirin", 0)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    ew.close_encounter(conn, enc, 2000.0)
    with pytest.raises(ew.EncounterStateError):
        ew.refer(conn, "ref_dup", enc, NEURO)


def test_patient_summary_empty_rich_and_isolation() -> None:
    conn = _fresh()
    empty = ew.patient_summary(conn, P1)
    assert list(empty.keys()) == list(ew.SUMMARY_KEYS)
    assert empty == dict.fromkeys(ew.SUMMARY_KEYS, 0)
    with pytest.raises(ew.UnknownPatient):
        ew.patient_summary(conn, "p_ghost")
    ew.set_drug_price(conn, "aspirin", 2000)
    ew.set_drug_price(conn, "ibuprofen", 3000)
    # appointment 1: cancelled (no show-up)
    ew.book_appointment(conn, "a_cancel", P1, GEN, D1, 1000.0, 0.0)
    ew.cancel_appointment(conn, "a_cancel", 0.0)
    # appointment 2: no-show
    ew.book_appointment(conn, "a_noshow", P1, GEN, D1, 2000.0, 0.0)
    with pytest.raises(ew.CheckInWindowExpired):
        ew.check_in(conn, "a_noshow", 2000.0 + 1801.0)
    # appointment 3: full flow for P1
    enc = _start(conn, appt="a_alpha", patient=P1, doctor=D2, dept=GEN, slot=5000.0)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    ew.prescribe(conn, "rx_beta", enc, "ibuprofen", 100)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    ew.order_lab(conn, "lab_beta", enc, "CRP")
    ew.order_lab(conn, "lab_gamma", enc, "TROPONIN")
    ew.order_lab(conn, "lab_x", enc, "POTASSIUM")
    ew.record_lab_result(conn, "lab_alpha", 30.0, 10.0, 20.0, 5010.0)
    ew.record_lab_result(conn, "lab_beta", 4.0, 10.0, 20.0, 5011.0)
    ew.record_lab_result(conn, "lab_gamma", 15.0, 10.0, 20.0, 5012.0)
    ew.record_lab_result(conn, "lab_x", 25.0, 10.0, 20.0, 5013.0)
    ew.refer(conn, "ref_alpha", enc, CARD, 5013.0)
    ew.refer(conn, "ref_beta", enc, NEURO, 5014.0)
    bill = ew.close_encounter(conn, enc, 5020.0)
    # appointment 4: checked in, encounter still open (not counted in completed_encounters)
    ew.book_appointment(conn, "a_eps", P1, GEN, D3, 9000.0, 0.0)
    assert ew.check_in(conn, "a_eps", 9000.0) == "enc-a_eps"
    # before payment: paid_cents 0, insurance_cents still counted (ISSUED)
    mid = ew.patient_summary(conn, P1)
    assert mid == {
        "appointments": 4,
        "completed_encounters": 1,
        "prescriptions": 2,
        "labs": 4,
        "critical_labs": 2,
        "referrals": 2,
        "paid_cents": 0,
        "insurance_cents": 7000,
    }
    ew.pay_bill(conn, bill, 3000, 5021.0)
    full = ew.patient_summary(conn, P1)
    assert full["paid_cents"] == 3000
    assert full["insurance_cents"] == 7000
    # P2 untouched
    assert ew.patient_summary(conn, P2) == dict.fromkeys(ew.SUMMARY_KEYS, 0)
    # P2 gets own flow; notification isolated to its own patient
    enc2 = _start(conn, appt="a_beta", patient=P2, doctor=D3, dept=CARD, slot=7000.0)
    ew.prescribe(conn, "rx_gamma", enc2, "aspirin", 100)
    ew.order_lab(conn, "lab_dup", enc2, "WBC")
    ew.record_lab_result(conn, "lab_dup", 30.0, 10.0, 20.0, 7010.0)
    ew.close_encounter(conn, enc2, 7020.0)
    assert ew.patient_summary(conn, P2)["appointments"] == 1
    assert ew.patient_summary(conn, P2)["labs"] == 1
    assert ew.patient_summary(conn, P2)["critical_labs"] == 1
    assert ew.patient_summary(conn, P2)["insurance_cents"] == 4900
    assert ew.patient_summary(conn, P1)["labs"] == 4
    notif = conn.execute("SELECT patient_id, encounter_id, payload FROM notifications ORDER BY notification_id ASC").fetchall()
    assert notif == [(P1, enc, "WBC:CRITICAL_HIGH"), (P1, enc, "CRP:CRITICAL_LOW"), (P2, enc2, "WBC:CRITICAL_HIGH")]


def test_price_change_before_close_uses_current_price() -> None:
    conn = _fresh()
    ew.set_drug_price(conn, "aspirin", 1000)
    enc = _start(conn)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    ew.set_drug_price(conn, "ASPIRIN", 2500)
    bill = ew.close_encounter(conn, enc, 2000.0)
    row = conn.execute("SELECT total_cents, insurance_cents, patient_cents FROM bills WHERE bill_id = ?",
                       (bill,)).fetchone()
    assert row == (7500, 5250, 2250)


def test_state_machine_closed_encounter_and_settled_bill() -> None:
    conn = _fresh()
    ew.set_drug_price(conn, "aspirin", 1000)
    enc = _start(conn)
    ew.prescribe(conn, "rx_alpha", enc, "aspirin", 100)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    bill = ew.close_encounter(conn, enc, 2000.0)
    with pytest.raises(ew.EncounterStateError):
        ew.prescribe(conn, "rx_beta", enc, "aspirin", 100)
    with pytest.raises(ew.EncounterStateError):
        ew.order_lab(conn, "lab_beta", enc, "WBC")
    with pytest.raises(ew.EncounterStateError):
        ew.refer(conn, "ref_alpha", enc, CARD)
    with pytest.raises(ew.EncounterStateError):
        ew.start_encounter(conn, enc, D1, 2001.0)
    with pytest.raises(ew.EncounterStateError):
        ew.close_encounter(conn, enc, 2001.0)
    # the appointment behind the encounter is CHECKED_IN and cannot be cancelled
    with pytest.raises(ew.AppointmentStateError):
        ew.cancel_appointment(conn, "a_alpha", 2001.0)
    ew.pay_bill(conn, bill, 1800, 2002.0)  # total 6000 -> ins 4200 -> patient 1800
    with pytest.raises(ew.BillStateError):
        ew.pay_bill(conn, bill, 1800, 2003.0)


def test_isolation_file_connections(tmp_path: Path) -> None:
    db = tmp_path / "emr.db"
    c1 = sqlite3.connect(db)
    ew.init_db(c1)
    ew.register_patient(c1, P1, "alice", ["sulfa"])
    ew.set_drug_price(c1, "aspirin", 1000)
    c2 = sqlite3.connect(db)
    ew.init_db(c2)
    assert c2.execute("SELECT name FROM patients WHERE patient_id = ?", (P1,)).fetchone() == ("alice",)
    ew.book_appointment(c1, "a_alpha", P1, GEN, D1, 1000.0, 0.0)
    assert c2.execute("SELECT status FROM appointments WHERE appt_id = 'a_alpha'").fetchone()[0] == "BOOKED"
    enc = ew.check_in(c1, "a_alpha", 1000.0)
    assert c2.execute("SELECT status FROM encounters WHERE encounter_id = ?", (enc,)).fetchone()[0] == "CHECKED_IN"
    ew.start_encounter(c1, enc, D1, 1010.0)
    ew.prescribe(c2, "rx_alpha", enc, "aspirin", 100)
    ew.order_lab(c1, "lab_alpha", enc, "WBC")
    ew.record_lab_result(c1, "lab_alpha", 30.0, 10.0, 20.0, 1015.0)
    bill = ew.close_encounter(c2, enc, 1020.0)
    assert c1.execute("SELECT status FROM bills WHERE bill_id = ?", (bill,)).fetchone()[0] == "ISSUED"
    assert c1.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1
    ew.pay_bill(c1, bill, 1800, 1030.0)
    assert ew.patient_summary(c2, P1)["paid_cents"] == 1800
    assert ew.patient_summary(c2, P1)["completed_encounters"] == 1
    c1.close()
    c2.close()


def test_end_to_end_cross_module_flow() -> None:
    conn = _fresh()
    ew.register_patient(conn, "p_extra", "dave", ["Penicillin", "Latex"])
    ew.set_drug_price(conn, "amoxicillin", 3200)
    ew.set_drug_price(conn, "ibuprofen", 1800)
    ew.book_appointment(conn, "a_alpha", "p_extra", CARD, D1, 10000.0, 9000.0)
    enc = ew.check_in(conn, "a_alpha", 11800.0)
    assert enc == "enc-a_alpha"
    ew.start_encounter(conn, enc, D1, 11810.0)
    with pytest.raises(ew.AllergyConflict):
        ew.prescribe(conn, "rx_alpha", enc, "PENICILLIN", 500)
    ew.prescribe(conn, "rx_alpha", enc, "Amoxicillin", 500, 11820.0)
    ew.prescribe(conn, "rx_beta", enc, "ibuprofen", 400, 11821.0)
    ew.order_lab(conn, "lab_alpha", enc, "WBC")
    ew.order_lab(conn, "lab_beta", enc, "CRP")
    assert ew.record_lab_result(conn, "lab_alpha", 45.0, 10.0, 20.0, 11830.0) == "CRITICAL_HIGH"
    assert ew.record_lab_result(conn, "lab_beta", 3.0, 5.0, 10.0, 11831.0) == "LOW"
    ew.refer(conn, "ref_alpha", enc, NEURO, 11840.0)
    bill = ew.close_encounter(conn, enc, 11850.0)
    # total = 5000 + 3200 + 1800 = 10000 -> eligible 7000 -> patient 3000
    assert bill == "bill-enc-a_alpha"
    row = conn.execute("SELECT total_cents, insurance_cents, patient_cents, status, created_at, paid_at "
                       "FROM bills WHERE bill_id = ?", (bill,)).fetchone()
    assert row == (10000, 7000, 3000, "ISSUED", 11850.0, None)
    ew.pay_bill(conn, bill, 3000, 11860.0)
    assert ew.patient_summary(conn, "p_extra") == {
        "appointments": 1,
        "completed_encounters": 1,
        "prescriptions": 2,
        "labs": 2,
        "critical_labs": 1,
        "referrals": 1,
        "paid_cents": 3000,
        "insurance_cents": 7000,
    }
    notif = conn.execute("SELECT kind, patient_id, encounter_id, payload, created_at FROM notifications").fetchall()
    assert notif == [("CRITICAL_LAB", "p_extra", enc, "WBC:CRITICAL_HIGH", 11830.0)]
    rx = conn.execute("SELECT rx_id, drug, status FROM prescriptions ORDER BY rx_id ASC").fetchall()
    assert rx == [("rx_alpha", "amoxicillin", "COMPLETED"), ("rx_beta", "ibuprofen", "COMPLETED")]
