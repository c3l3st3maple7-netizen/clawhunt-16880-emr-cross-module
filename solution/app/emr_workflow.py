"""Reference solution for Harbor task #16880.

医疗 EMR 跨模块功能演进：挂号→就诊→处方过敏校验→检验危急值→医保限额计费的一体化状态机。
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any

CHECKIN_GRACE_SEC = 1800.0
CONSULT_FEE_CENTS = 5000
INSURANCE_PCT = 70
INSURANCE_CAP_CENTS = 500000
CANCEL_FREE_WINDOW_SEC = 86400.0
CANCEL_LATE_FEE_CENTS = 2000
MIN_DOSE_MG = 1
MAX_DOSE_MG = 2000
CRITICAL_HIGH_RATIO = 1.5
CRITICAL_LOW_RATIO = 0.5

FLAG_CRITICAL_HIGH = "CRITICAL_HIGH"
FLAG_HIGH = "HIGH"
FLAG_NORMAL = "NORMAL"
FLAG_LOW = "LOW"
FLAG_CRITICAL_LOW = "CRITICAL_LOW"
CRITICAL_FLAGS = (FLAG_CRITICAL_HIGH, FLAG_CRITICAL_LOW)

APPT_BOOKED = "BOOKED"
APPT_CHECKED_IN = "CHECKED_IN"
APPT_NO_SHOW = "NO_SHOW"
APPT_CANCELLED = "CANCELLED"
APPT_CANCELLED_LATE = "CANCELLED_LATE"
APPT_ACTIVE_STATUSES = (APPT_BOOKED, APPT_CHECKED_IN)

ENC_CHECKED_IN = "CHECKED_IN"
ENC_IN_PROGRESS = "IN_PROGRESS"
ENC_CLOSED = "CLOSED"

RX_ACTIVE = "ACTIVE"
RX_COMPLETED = "COMPLETED"

LAB_ORDERED = "ORDERED"
LAB_DONE = "DONE"

BILL_ISSUED = "ISSUED"
BILL_PAID = "PAID"

NOTIF_CRITICAL_LAB = "CRITICAL_LAB"
ENCOUNTER_PREFIX = "enc-"
BILL_PREFIX = "bill-"

SUMMARY_KEYS = (
    "appointments",
    "completed_encounters",
    "prescriptions",
    "labs",
    "critical_labs",
    "referrals",
    "paid_cents",
    "insurance_cents",
)


class EmrError(Exception):
    """Base error for the EMR workflow."""


class DuplicatePatient(EmrError):
    """Raised when a patient id already exists."""


class UnknownPatient(EmrError):
    """Raised when a patient id is not registered."""


class DuplicateAppointment(EmrError):
    """Raised when an appointment id already exists."""


class UnknownAppointment(EmrError):
    """Raised when an appointment id does not exist."""


class InvalidSlot(EmrError):
    """Raised when an appointment slot is not in the future."""


class SlotConflict(EmrError):
    """Raised when a doctor already has an active appointment in the slot."""


class AppointmentStateError(EmrError):
    """Raised when an appointment is not in a state that allows the operation."""


class CheckInWindowExpired(EmrError):
    """Raised when check-in happens after the grace window."""


class UnknownEncounter(EmrError):
    """Raised when an encounter id does not exist."""


class EncounterStateError(EmrError):
    """Raised when an encounter is not in a state that allows the operation."""


class Forbidden(EmrError):
    """Raised when a doctor performs an action on another doctor's encounter."""


class InvalidDose(EmrError):
    """Raised when a dose is not an integer inside the allowed range."""


class DuplicatePrescription(EmrError):
    """Raised when a prescription id already exists."""


class AllergyConflict(EmrError):
    """Raised when prescribing a drug the patient is allergic to."""


class DuplicateLabOrder(EmrError):
    """Raised when a lab order id already exists."""


class UnknownLab(EmrError):
    """Raised when a lab order id does not exist."""


class InvalidLabValue(EmrError):
    """Raised when a lab result or reference range is invalid."""


class UnknownDrugPrice(EmrError):
    """Raised when a prescribed drug has no configured price."""


class UnknownBill(EmrError):
    """Raised when a bill id does not exist."""


class BillStateError(EmrError):
    """Raised when a bill is not in a state that allows the operation."""


class InvalidPayment(EmrError):
    """Raised when a payment amount differs from the patient amount due."""


class DuplicateReferral(EmrError):
    """Raised when a referral id already exists."""


class SameDeptReferral(EmrError):
    """Raised when a referral targets the same department as the encounter."""


def _require_identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _require_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _open_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("SAVEPOINT emr_write")


def _commit_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("RELEASE SAVEPOINT emr_write")
    conn.commit()


def _rollback_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("ROLLBACK TO SAVEPOINT emr_write")
    conn.execute("RELEASE SAVEPOINT emr_write")


def init_db(conn: sqlite3.Connection) -> None:
    """Create the 10 tables and 8 indexes idempotently, then commit."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS patients(
            patient_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            allergies TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS drug_prices(
            drug TEXT PRIMARY KEY,
            price_cents INTEGER NOT NULL CHECK(price_cents >= 0)
        );
        CREATE TABLE IF NOT EXISTS appointments(
            appt_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            dept TEXT NOT NULL,
            doctor_id TEXT NOT NULL,
            slot_at REAL NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('BOOKED', 'CHECKED_IN', 'NO_SHOW', 'CANCELLED', 'CANCELLED_LATE')),
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS encounters(
            encounter_id TEXT PRIMARY KEY,
            appt_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            doctor_id TEXT NOT NULL,
            dept TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('CHECKED_IN', 'IN_PROGRESS', 'CLOSED')),
            opened_at REAL,
            closed_at REAL
        );
        CREATE TABLE IF NOT EXISTS prescriptions(
            rx_id TEXT PRIMARY KEY,
            encounter_id TEXT NOT NULL,
            drug TEXT NOT NULL,
            dose_mg INTEGER NOT NULL CHECK(dose_mg >= 1 AND dose_mg <= 2000),
            status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'COMPLETED')),
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lab_orders(
            lab_id TEXT PRIMARY KEY,
            encounter_id TEXT NOT NULL,
            test_code TEXT NOT NULL,
            value REAL,
            ref_low REAL,
            ref_high REAL,
            flag TEXT CHECK(flag IS NULL OR flag IN ('CRITICAL_HIGH', 'HIGH', 'NORMAL', 'LOW', 'CRITICAL_LOW')),
            status TEXT NOT NULL CHECK(status IN ('ORDERED', 'DONE'))
        );
        CREATE TABLE IF NOT EXISTS notifications(
            notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK(kind IN ('CRITICAL_LAB')),
            patient_id TEXT NOT NULL,
            encounter_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bills(
            bill_id TEXT PRIMARY KEY,
            encounter_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            total_cents INTEGER NOT NULL CHECK(total_cents >= 0),
            insurance_cents INTEGER NOT NULL CHECK(insurance_cents >= 0),
            patient_cents INTEGER NOT NULL CHECK(patient_cents >= 0),
            status TEXT NOT NULL CHECK(status IN ('ISSUED', 'PAID')),
            created_at REAL NOT NULL,
            paid_at REAL
        );
        CREATE TABLE IF NOT EXISTS cancellation_fees(
            appt_id TEXT PRIMARY KEY,
            fee_cents INTEGER NOT NULL CHECK(fee_cents >= 0),
            at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS referrals(
            referral_id TEXT PRIMARY KEY,
            encounter_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            from_dept TEXT NOT NULL,
            to_dept TEXT NOT NULL,
            created_at REAL NOT NULL,
            CHECK(from_dept <> to_dept)
        );
        CREATE INDEX IF NOT EXISTS idx_appointments_doctor_slot ON appointments(doctor_id, slot_at);
        CREATE INDEX IF NOT EXISTS idx_appointments_patient ON appointments(patient_id);
        CREATE INDEX IF NOT EXISTS idx_encounters_patient ON encounters(patient_id);
        CREATE INDEX IF NOT EXISTS idx_prescriptions_encounter ON prescriptions(encounter_id);
        CREATE INDEX IF NOT EXISTS idx_lab_orders_encounter ON lab_orders(encounter_id);
        CREATE INDEX IF NOT EXISTS idx_notifications_encounter ON notifications(encounter_id);
        CREATE INDEX IF NOT EXISTS idx_bills_patient ON bills(patient_id);
        CREATE INDEX IF NOT EXISTS idx_referrals_patient ON referrals(patient_id);
        """
    )
    conn.commit()


def _normalize_allergies(allergies: Any) -> str:
    if allergies is None:
        return ""
    if not isinstance(allergies, (list, tuple)):
        raise ValueError("allergies must be a list of strings")
    for item in allergies:
        if not isinstance(item, str):
            raise ValueError("allergies must be a list of strings")
    return ",".join(sorted({item.strip().lower() for item in allergies if item.strip()}))


def register_patient(
    conn: sqlite3.Connection, patient_id: str, name: str, allergies: list[str] | tuple[str, ...] | None = None
) -> None:
    patient_id = _require_identifier(patient_id, "patient_id")
    name = _require_identifier(name, "name")
    normalized = _normalize_allergies(allergies)
    if conn.execute("SELECT 1 FROM patients WHERE patient_id = ?", (patient_id,)).fetchone() is not None:
        raise DuplicatePatient(patient_id)
    conn.execute(
        "INSERT INTO patients(patient_id, name, allergies) VALUES(?, ?, ?)", (patient_id, name, normalized)
    )
    conn.commit()


def _patient(conn: sqlite3.Connection, patient_id: str) -> tuple[str, str]:
    row = conn.execute("SELECT name, allergies FROM patients WHERE patient_id = ?", (patient_id,)).fetchone()
    if row is None:
        raise UnknownPatient(patient_id)
    return str(row[0]), str(row[1])


def set_drug_price(conn: sqlite3.Connection, drug: str, price_cents: int) -> int:
    drug = _require_identifier(drug, "drug")
    price_cents = _require_int(price_cents, "price_cents")
    if price_cents < 0:
        raise ValueError("price_cents must be non-negative")
    key = drug.strip().lower()
    conn.execute(
        "INSERT INTO drug_prices(drug, price_cents) VALUES(?, ?) "
        "ON CONFLICT(drug) DO UPDATE SET price_cents = excluded.price_cents",
        (key, price_cents),
    )
    conn.commit()
    return price_cents


def book_appointment(
    conn: sqlite3.Connection,
    appt_id: str,
    patient_id: str,
    dept: str,
    doctor_id: str,
    slot_at: float,
    now: float,
) -> dict[str, Any]:
    appt_id = _require_identifier(appt_id, "appt_id")
    patient_id = _require_identifier(patient_id, "patient_id")
    dept = _require_identifier(dept, "dept")
    doctor_id = _require_identifier(doctor_id, "doctor_id")
    slot = _require_finite(slot_at, "slot_at")
    at = _require_finite(now, "now")
    _patient(conn, patient_id)
    if conn.execute("SELECT 1 FROM appointments WHERE appt_id = ?", (appt_id,)).fetchone() is not None:
        raise DuplicateAppointment(appt_id)
    if slot <= at:
        raise InvalidSlot(slot)
    conflict = conn.execute(
        "SELECT 1 FROM appointments WHERE doctor_id = ? AND slot_at = ? "
        "AND status IN ('BOOKED', 'CHECKED_IN') LIMIT 1",
        (doctor_id, slot),
    ).fetchone()
    if conflict is not None:
        raise SlotConflict((doctor_id, slot))
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO appointments(appt_id, patient_id, dept, doctor_id, slot_at, status, created_at) "
            "VALUES(?, ?, ?, ?, ?, 'BOOKED', ?)",
            (appt_id, patient_id, dept, doctor_id, slot, at),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return {"appt_id": appt_id, "status": APPT_BOOKED, "slot_at": slot}


def check_in(conn: sqlite3.Connection, appt_id: str, now: float) -> str:
    appt_id = _require_identifier(appt_id, "appt_id")
    at = _require_finite(now, "now")
    row = conn.execute(
        "SELECT patient_id, dept, doctor_id, slot_at, status FROM appointments WHERE appt_id = ?", (appt_id,)
    ).fetchone()
    if row is None:
        raise UnknownAppointment(appt_id)
    patient_id, dept, doctor_id = str(row[0]), str(row[1]), str(row[2])
    slot_at, status = float(row[3]), str(row[4])
    if status != APPT_BOOKED:
        raise AppointmentStateError(status)
    if at > slot_at + CHECKIN_GRACE_SEC:
        _open_savepoint(conn)
        try:
            conn.execute("UPDATE appointments SET status = 'NO_SHOW' WHERE appt_id = ?", (appt_id,))
        except BaseException:
            _rollback_savepoint(conn)
            raise
        _commit_savepoint(conn)
        raise CheckInWindowExpired(appt_id)
    encounter_id = f"{ENCOUNTER_PREFIX}{appt_id}"
    _open_savepoint(conn)
    try:
        conn.execute("UPDATE appointments SET status = 'CHECKED_IN' WHERE appt_id = ?", (appt_id,))
        conn.execute(
            "INSERT INTO encounters(encounter_id, appt_id, patient_id, doctor_id, dept, status, opened_at, closed_at) "
            "VALUES(?, ?, ?, ?, ?, 'CHECKED_IN', NULL, NULL)",
            (encounter_id, appt_id, patient_id, doctor_id, dept),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return encounter_id


def _encounter(conn: sqlite3.Connection, encounter_id: str) -> tuple[str, str, str, str, str]:
    row = conn.execute(
        "SELECT patient_id, doctor_id, dept, status, appt_id FROM encounters WHERE encounter_id = ?", (encounter_id,)
    ).fetchone()
    if row is None:
        raise UnknownEncounter(encounter_id)
    return str(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4])


def start_encounter(conn: sqlite3.Connection, encounter_id: str, doctor_id: str, now: float) -> None:
    encounter_id = _require_identifier(encounter_id, "encounter_id")
    doctor_id = _require_identifier(doctor_id, "doctor_id")
    at = _require_finite(now, "now")
    _patient_id, enc_doctor, _dept, status, _appt = _encounter(conn, encounter_id)
    if status != ENC_CHECKED_IN:
        raise EncounterStateError(status)
    if enc_doctor != doctor_id:
        raise Forbidden(doctor_id)
    _open_savepoint(conn)
    try:
        conn.execute(
            "UPDATE encounters SET status = 'IN_PROGRESS', opened_at = ? WHERE encounter_id = ?", (at, encounter_id)
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)


def prescribe(
    conn: sqlite3.Connection, rx_id: str, encounter_id: str, drug: str, dose_mg: int, now: float = 0.0
) -> str:
    rx_id = _require_identifier(rx_id, "rx_id")
    encounter_id = _require_identifier(encounter_id, "encounter_id")
    drug = _require_identifier(drug, "drug")
    at = _require_finite(now, "now")
    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)
    if status != ENC_IN_PROGRESS:
        raise EncounterStateError(status)
    if conn.execute("SELECT 1 FROM prescriptions WHERE rx_id = ?", (rx_id,)).fetchone() is not None:
        raise DuplicatePrescription(rx_id)
    if isinstance(dose_mg, bool) or not isinstance(dose_mg, int) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):
        raise InvalidDose(dose_mg)
    _name, allergies = _patient(conn, patient_id)
    allergy_set = {item for item in allergies.split(",") if item}
    normalized_drug = drug.strip().lower()
    if normalized_drug in allergy_set:
        raise AllergyConflict(drug)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO prescriptions(rx_id, encounter_id, drug, dose_mg, status, created_at) "
            "VALUES(?, ?, ?, ?, 'ACTIVE', ?)",
            (rx_id, encounter_id, normalized_drug, dose_mg, at),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return rx_id


def order_lab(conn: sqlite3.Connection, lab_id: str, encounter_id: str, test_code: str) -> str:
    lab_id = _require_identifier(lab_id, "lab_id")
    encounter_id = _require_identifier(encounter_id, "encounter_id")
    test_code = _require_identifier(test_code, "test_code")
    _patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)
    if status != ENC_IN_PROGRESS:
        raise EncounterStateError(status)
    if conn.execute("SELECT 1 FROM lab_orders WHERE lab_id = ?", (lab_id,)).fetchone() is not None:
        raise DuplicateLabOrder(lab_id)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO lab_orders(lab_id, encounter_id, test_code, status) VALUES(?, ?, ?, 'ORDERED')",
            (lab_id, encounter_id, test_code),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return lab_id


def _lab_number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidLabValue(value)
    number = float(value)
    if not math.isfinite(number):
        raise InvalidLabValue(value)
    return number


def record_lab_result(
    conn: sqlite3.Connection, lab_id: str, value: float, ref_low: float, ref_high: float, now: float = 0.0
) -> str:
    lab_id = _require_identifier(lab_id, "lab_id")
    at = _require_finite(now, "now")
    row = conn.execute(
        "SELECT encounter_id, test_code, status FROM lab_orders WHERE lab_id = ?", (lab_id,)
    ).fetchone()
    if row is None:
        raise UnknownLab(lab_id)
    encounter_id, test_code, status = str(row[0]), str(row[1]), str(row[2])
    if status != LAB_ORDERED:
        raise EncounterStateError(status)
    v = _lab_number(value)
    low = _lab_number(ref_low)
    high = _lab_number(ref_high)
    if low < 0 or high <= low or v < 0:
        raise InvalidLabValue((value, ref_low, ref_high))
    if v >= high * CRITICAL_HIGH_RATIO:
        flag = FLAG_CRITICAL_HIGH
    elif v > high:
        flag = FLAG_HIGH
    elif v < low and v <= low * CRITICAL_LOW_RATIO:
        flag = FLAG_CRITICAL_LOW
    elif v < low:
        flag = FLAG_LOW
    else:
        flag = FLAG_NORMAL
    _open_savepoint(conn)
    try:
        conn.execute(
            "UPDATE lab_orders SET value = ?, ref_low = ?, ref_high = ?, flag = ?, status = 'DONE' WHERE lab_id = ?",
            (v, low, high, flag, lab_id),
        )
        if flag in CRITICAL_FLAGS:
            patient_id, _doctor, _dept, _status, _appt = _encounter(conn, encounter_id)
            conn.execute(
                "INSERT INTO notifications(kind, patient_id, encounter_id, payload, created_at) "
                "VALUES('CRITICAL_LAB', ?, ?, ?, ?)",
                (patient_id, encounter_id, f"{test_code}:{flag}", at),
            )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return flag


def close_encounter(conn: sqlite3.Connection, encounter_id: str, now: float) -> str:
    encounter_id = _require_identifier(encounter_id, "encounter_id")
    at = _require_finite(now, "now")
    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)
    if status != ENC_IN_PROGRESS:
        raise EncounterStateError(status)
    rx_rows = conn.execute(
        "SELECT rx_id, drug FROM prescriptions WHERE encounter_id = ? AND status = 'ACTIVE' ORDER BY rx_id ASC",
        (encounter_id,),
    ).fetchall()
    if not rx_rows:
        raise EncounterStateError("no active prescription")
    total = CONSULT_FEE_CENTS
    for _rx_id, drug in rx_rows:
        price_row = conn.execute("SELECT price_cents FROM drug_prices WHERE drug = ?", (str(drug),)).fetchone()
        if price_row is None:
            raise UnknownDrugPrice(str(drug))
        total += int(price_row[0])
    used_row = conn.execute(
        "SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')",
        (patient_id,),
    ).fetchone()
    used = int(used_row[0]) if used_row is not None else 0
    eligible = total * INSURANCE_PCT // 100
    remaining = max(0, INSURANCE_CAP_CENTS - used)
    insurance_cents = min(eligible, remaining)
    patient_cents = total - insurance_cents
    bill_id = f"{BILL_PREFIX}{encounter_id}"
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO bills(bill_id, encounter_id, patient_id, total_cents, insurance_cents, patient_cents, "
            "status, created_at, paid_at) VALUES(?, ?, ?, ?, ?, ?, 'ISSUED', ?, NULL)",
            (bill_id, encounter_id, patient_id, total, insurance_cents, patient_cents, at),
        )
        conn.execute(
            "UPDATE prescriptions SET status = 'COMPLETED' WHERE encounter_id = ? AND status = 'ACTIVE'",
            (encounter_id,),
        )
        conn.execute(
            "UPDATE encounters SET status = 'CLOSED', closed_at = ? WHERE encounter_id = ?", (at, encounter_id)
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return bill_id


def pay_bill(conn: sqlite3.Connection, bill_id: str, amount_cents: int, now: float) -> None:
    bill_id = _require_identifier(bill_id, "bill_id")
    at = _require_finite(now, "now")
    row = conn.execute("SELECT patient_cents, status FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
    if row is None:
        raise UnknownBill(bill_id)
    due, status = int(row[0]), str(row[1])
    if status != BILL_ISSUED:
        raise BillStateError(status)
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents != due:
        raise InvalidPayment((amount_cents, due))
    _open_savepoint(conn)
    try:
        conn.execute("UPDATE bills SET status = 'PAID', paid_at = ? WHERE bill_id = ?", (at, bill_id))
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)


def cancel_appointment(conn: sqlite3.Connection, appt_id: str, now: float) -> int:
    appt_id = _require_identifier(appt_id, "appt_id")
    at = _require_finite(now, "now")
    row = conn.execute("SELECT slot_at, status FROM appointments WHERE appt_id = ?", (appt_id,)).fetchone()
    if row is None:
        raise UnknownAppointment(appt_id)
    slot_at, status = float(row[0]), str(row[1])
    if status != APPT_BOOKED:
        raise AppointmentStateError(status)
    if slot_at - at >= CANCEL_FREE_WINDOW_SEC:
        new_status, fee = APPT_CANCELLED, 0
    else:
        new_status, fee = APPT_CANCELLED_LATE, CANCEL_LATE_FEE_CENTS
    _open_savepoint(conn)
    try:
        conn.execute("UPDATE appointments SET status = ? WHERE appt_id = ?", (new_status, appt_id))
        conn.execute(
            "INSERT INTO cancellation_fees(appt_id, fee_cents, at) VALUES(?, ?, ?) "
            "ON CONFLICT(appt_id) DO UPDATE SET fee_cents = excluded.fee_cents, at = excluded.at",
            (appt_id, fee, at),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return fee


def refer(
    conn: sqlite3.Connection, referral_id: str, encounter_id: str, to_dept: str, now: float = 0.0
) -> str:
    referral_id = _require_identifier(referral_id, "referral_id")
    encounter_id = _require_identifier(encounter_id, "encounter_id")
    to_dept = _require_identifier(to_dept, "to_dept")
    at = _require_finite(now, "now")
    patient_id, _doctor, dept, status, _appt = _encounter(conn, encounter_id)
    if status != ENC_IN_PROGRESS:
        raise EncounterStateError(status)
    if conn.execute("SELECT 1 FROM referrals WHERE referral_id = ?", (referral_id,)).fetchone() is not None:
        raise DuplicateReferral(referral_id)
    if to_dept == dept:
        raise SameDeptReferral(to_dept)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO referrals(referral_id, encounter_id, patient_id, from_dept, to_dept, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (referral_id, encounter_id, patient_id, dept, to_dept, at),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return referral_id


def patient_summary(conn: sqlite3.Connection, patient_id: str) -> dict[str, Any]:
    patient_id = _require_identifier(patient_id, "patient_id")
    _patient(conn, patient_id)
    appts = int(conn.execute("SELECT COUNT(*) FROM appointments WHERE patient_id = ?", (patient_id,)).fetchone()[0])
    closed = int(
        conn.execute(
            "SELECT COUNT(*) FROM encounters WHERE patient_id = ? AND status = 'CLOSED'", (patient_id,)
        ).fetchone()[0]
    )
    rx = int(
        conn.execute(
            "SELECT COUNT(*) FROM prescriptions p JOIN encounters e ON p.encounter_id = e.encounter_id "
            "WHERE e.patient_id = ?",
            (patient_id,),
        ).fetchone()[0]
    )
    labs = int(
        conn.execute(
            "SELECT COUNT(*) FROM lab_orders l JOIN encounters e ON l.encounter_id = e.encounter_id "
            "WHERE e.patient_id = ?",
            (patient_id,),
        ).fetchone()[0]
    )
    critical = int(
        conn.execute(
            "SELECT COUNT(*) FROM lab_orders l JOIN encounters e ON l.encounter_id = e.encounter_id "
            "WHERE e.patient_id = ? AND l.flag IN ('CRITICAL_HIGH', 'CRITICAL_LOW')",
            (patient_id,),
        ).fetchone()[0]
    )
    refs = int(conn.execute("SELECT COUNT(*) FROM referrals WHERE patient_id = ?", (patient_id,)).fetchone()[0])
    paid_row = conn.execute(
        "SELECT COALESCE(SUM(patient_cents), 0) FROM bills WHERE patient_id = ? AND status = 'PAID'", (patient_id,)
    ).fetchone()
    ins_row = conn.execute(
        "SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')",
        (patient_id,),
    ).fetchone()
    return {
        "appointments": appts,
        "completed_encounters": closed,
        "prescriptions": rx,
        "labs": labs,
        "critical_labs": critical,
        "referrals": refs,
        "paid_cents": int(paid_row[0]),
        "insurance_cents": int(ins_row[0]),
    }
