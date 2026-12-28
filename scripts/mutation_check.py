#!/usr/bin/env python3
"""Mutation testing for #16880: apply semantic mutants to the reference module and require every one killed.

Each mutant is a single exact substring replacement in app/emr_workflow.py. The mutant is run
against the grading tests in a temporary copy (HARBOR_MUTATION_RUN=1 skips report-artifact checks so
only behavioural tests can kill it). Results go to docs/mutation_report.json with the failing test
names recorded for every killed mutant.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE = "app/emr_workflow.py"
FAILED_RE = re.compile(r"FAILED\s+tests/test_outputs\.py::(\w+)")

MUTANTS: list[tuple[str, str, str, str]] = [
    # -- guards ---------------------------------------------------------------
    (
        "identifier_guard_dropped",
        "empty / whitespace / non-str identifiers are accepted",
        "def _require_identifier(value: Any, name: str) -> str:\n"
        "    if not isinstance(value, str) or not value.strip():\n"
        '        raise ValueError(f"{name} must be a non-empty string")',
        "def _require_identifier(value: Any, name: str) -> str:\n"
        "    if False:\n"
        '        raise ValueError(f"{name} must be a non-empty string")',
    ),
    (
        "identifier_whitespace_allowed",
        "whitespace-only identifiers pass the guard",
        "    if not isinstance(value, str) or not value.strip():\n"
        '        raise ValueError(f"{name} must be a non-empty string")',
        '    if not isinstance(value, str) or value == "":\n'
        '        raise ValueError(f"{name} must be a non-empty string")',
    ),
    (
        "finite_guard_bool_allowed",
        "_require_finite accepts bool timestamps",
        "def _require_finite(value: Any, name: str) -> float:\n"
        "    if isinstance(value, bool) or not isinstance(value, (int, float)):\n"
        '        raise ValueError(f"{name} must be a finite number")',
        "def _require_finite(value: Any, name: str) -> float:\n"
        "    if not isinstance(value, (int, float)):\n"
        '        raise ValueError(f"{name} must be a finite number")',
    ),
    (
        "finite_guard_nan_allowed",
        "_require_finite accepts NaN and Inf",
        "    number = float(value)\n"
        "    if not math.isfinite(number):\n"
        '        raise ValueError(f"{name} must be a finite number")\n'
        "    return number\n"
        "\n"
        "\n"
        "def _require_int",
        "    number = float(value)\n"
        "    if False:\n"
        '        raise ValueError(f"{name} must be a finite number")\n'
        "    return number\n"
        "\n"
        "\n"
        "def _require_int",
    ),
    (
        "price_bool_allowed",
        "set_drug_price accepts True/False as an integer price",
        "def _require_int(value: Any, name: str) -> int:\n"
        "    if isinstance(value, bool) or not isinstance(value, int):",
        "def _require_int(value: Any, name: str) -> int:\n"
        "    if not isinstance(value, int):",
    ),
    (
        "price_negative_allowed",
        "set_drug_price accepts a negative price",
        '    if price_cents < 0:\n        raise ValueError("price_cents must be non-negative")',
        '    if False:\n        raise ValueError("price_cents must be non-negative")',
    ),
    (
        "price_upsert_no_update",
        "set_drug_price does not overwrite an existing price",
        '"ON CONFLICT(drug) DO UPDATE SET price_cents = excluded.price_cents"',
        '"ON CONFLICT(drug) DO NOTHING"',
    ),
    (
        "price_key_not_lowercased",
        "set_drug_price stores the drug key without lowercasing",
        '    key = drug.strip().lower()\n    conn.execute(\n        "INSERT INTO drug_prices',
        '    key = drug.strip()\n    conn.execute(\n        "INSERT INTO drug_prices',
    ),
    # -- registration ---------------------------------------------------------
    (
        "duplicate_patient_allowed",
        "register_patient no longer rejects a duplicate patient id",
        "        raise DuplicatePatient(patient_id)",
        "        pass",
    ),
    (
        "allergy_normalization_not_stripped",
        "allergy items are lowercased but whitespace is not stripped",
        '    return ",".join(sorted({item.strip().lower() for item in allergies if item.strip()}))',
        '    return ",".join(sorted({item.lower() for item in allergies if item.strip()}))',
    ),
    (
        "allergy_dedupe_removed",
        "allergy normalization keeps duplicates",
        "sorted({item.strip().lower() for item in allergies if item.strip()})",
        "sorted([item.strip().lower() for item in allergies if item.strip()])",
    ),
    # -- booking --------------------------------------------------------------
    (
        "invalid_slot_inclusive",
        "slot_at == now is accepted as a future slot",
        "    if slot <= at:\n        raise InvalidSlot(slot)",
        "    if slot < at:\n        raise InvalidSlot(slot)",
    ),
    (
        "invalid_slot_dropped",
        "past slots are accepted",
        "    if slot <= at:\n        raise InvalidSlot(slot)",
        "    if False:\n        raise InvalidSlot(slot)",
    ),
    (
        "slot_conflict_ignores_checked_in",
        "a CHECKED_IN appointment no longer blocks the doctor slot",
        "\"AND status IN ('BOOKED', 'CHECKED_IN') LIMIT 1\",",
        "\"AND status IN ('BOOKED') LIMIT 1\",",
    ),
    (
        "slot_conflict_includes_cancelled",
        "cancelled / no-show appointments keep blocking the doctor slot",
        "\"AND status IN ('BOOKED', 'CHECKED_IN') LIMIT 1\",",
        "\"AND status IN ('BOOKED', 'CHECKED_IN', 'NO_SHOW', 'CANCELLED', 'CANCELLED_LATE') LIMIT 1\",",
    ),
    (
        "slot_conflict_uses_gt",
        "slot conflict compares slot_at > instead of equality",
        '"SELECT 1 FROM appointments WHERE doctor_id = ? AND slot_at = ? "',
        '"SELECT 1 FROM appointments WHERE doctor_id = ? AND slot_at > ? "',
    ),
    (
        "slot_conflict_dropped",
        "SlotConflict is never raised",
        "    if conflict is not None:\n        raise SlotConflict((doctor_id, slot))",
        "    if False:\n        raise SlotConflict((doctor_id, slot))",
    ),
    (
        "book_status_wrong",
        "booked appointments are stored as CHECKED_IN",
        "\"VALUES(?, ?, ?, ?, ?, 'BOOKED', ?)\",",
        "\"VALUES(?, ?, ?, ?, ?, 'CHECKED_IN', ?)\",",
    ),
    (
        "book_returns_wrong_slot",
        "book_appointment returns now instead of slot_at",
        '    return {"appt_id": appt_id, "status": APPT_BOOKED, "slot_at": slot}',
        '    return {"appt_id": appt_id, "status": APPT_BOOKED, "slot_at": at}',
    ),
    # -- check-in -------------------------------------------------------------
    (
        "checkin_grace_strict",
        "check-in at slot_at + 1800 is rejected (>= instead of >)",
        "    if at > slot_at + CHECKIN_GRACE_SEC:",
        "    if at >= slot_at + CHECKIN_GRACE_SEC:",
    ),
    (
        "checkin_grace_dropped",
        "check-in grace window is extended by one extra second",
        "    if at > slot_at + CHECKIN_GRACE_SEC:",
        "    if at > slot_at + CHECKIN_GRACE_SEC + 1.0:",
    ),
    (
        "checkin_grace_constant",
        "CHECKIN_GRACE_SEC lowered from 1800.0 to 1799.0",
        "CHECKIN_GRACE_SEC = 1800.0",
        "CHECKIN_GRACE_SEC = 1799.0",
    ),
    (
        "checkin_no_show_not_persisted",
        "expired check-in does not persist NO_SHOW",
        "            conn.execute(\"UPDATE appointments SET status = 'NO_SHOW' WHERE appt_id = ?\", (appt_id,))",
        "            pass",
    ),
    (
        "checkin_expired_not_raised",
        "expired check-in does not raise CheckInWindowExpired",
        "        raise CheckInWindowExpired(appt_id)",
        "        pass",
    ),
    (
        "checkin_state_check_dropped",
        "check_in does not require status BOOKED",
        "    if status != APPT_BOOKED:\n"
        "        raise AppointmentStateError(status)\n"
        "    if at > slot_at + CHECKIN_GRACE_SEC:",
        "    if False:\n"
        "        raise AppointmentStateError(status)\n"
        "    if at > slot_at + CHECKIN_GRACE_SEC:",
    ),
    (
        "checkin_encounter_prefix",
        "encounter id lacks the enc- prefix",
        '    encounter_id = f"{ENCOUNTER_PREFIX}{appt_id}"',
        '    encounter_id = f"{appt_id}"',
    ),
    (
        "checkin_appt_status_not_updated",
        "check_in leaves the appointment status BOOKED",
        "        conn.execute(\"UPDATE appointments SET status = 'CHECKED_IN' WHERE appt_id = ?\", (appt_id,))",
        "        conn.execute(\"UPDATE appointments SET status = 'BOOKED' WHERE appt_id = ?\", (appt_id,))",
    ),
    (
        "checkin_encounter_status_wrong",
        "new encounter is created IN_PROGRESS instead of CHECKED_IN",
        "\"VALUES(?, ?, ?, ?, ?, 'CHECKED_IN', NULL, NULL)\",",
        "\"VALUES(?, ?, ?, ?, ?, 'IN_PROGRESS', NULL, NULL)\",",
    ),
    # -- start encounter ------------------------------------------------------
    (
        "start_forbidden_dropped",
        "start_encounter no longer enforces the owning doctor",
        "    if enc_doctor != doctor_id:\n        raise Forbidden(doctor_id)",
        "    if False:\n        raise Forbidden(doctor_id)",
    ),
    (
        "start_forbidden_before_state",
        "start_encounter checks doctor before state (wrong exception order)",
        "    if status != ENC_CHECKED_IN:\n"
        "        raise EncounterStateError(status)\n"
        "    if enc_doctor != doctor_id:\n"
        "        raise Forbidden(doctor_id)",
        "    if enc_doctor != doctor_id:\n"
        "        raise Forbidden(doctor_id)\n"
        "    if status != ENC_CHECKED_IN:\n"
        "        raise EncounterStateError(status)",
    ),
    (
        "start_state_dropped",
        "start_encounter does not require CHECKED_IN",
        "    if status != ENC_CHECKED_IN:\n        raise EncounterStateError(status)",
        "    if False:\n        raise EncounterStateError(status)",
    ),
    (
        "start_status_wrong",
        "start_encounter leaves the encounter CHECKED_IN",
        "\"UPDATE encounters SET status = 'IN_PROGRESS', opened_at = ? WHERE encounter_id = ?\", (at, encounter_id)",
        "\"UPDATE encounters SET status = 'CHECKED_IN', opened_at = ? WHERE encounter_id = ?\", (at, encounter_id)",
    ),
    (
        "start_opened_at_wrong",
        "start_encounter writes closed_at instead of opened_at",
        "\"UPDATE encounters SET status = 'IN_PROGRESS', opened_at = ? WHERE encounter_id = ?\"",
        "\"UPDATE encounters SET status = 'IN_PROGRESS', closed_at = ? WHERE encounter_id = ?\"",
    ),
    # -- prescribe ------------------------------------------------------------
    (
        "prescribe_allergy_dropped",
        "allergy check is disabled",
        "    if normalized_drug in allergy_set:\n        raise AllergyConflict(drug)",
        "    if False:\n        raise AllergyConflict(drug)",
    ),
    (
        "prescribe_allergy_case_sensitive",
        "drug is not lowercased before the allergy check",
        "    allergy_set = {item for item in allergies.split(\",\") if item}\n"
        "    normalized_drug = drug.strip().lower()",
        "    allergy_set = {item for item in allergies.split(\",\") if item}\n"
        "    normalized_drug = drug.strip()",
    ),
    (
        "prescribe_state_dropped",
        "prescribe does not require IN_PROGRESS",
        "    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if status != ENC_IN_PROGRESS:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM prescriptions WHERE rx_id = ?\", (rx_id,)).fetchone() is not None:",
        "    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if False:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM prescriptions WHERE rx_id = ?\", (rx_id,)).fetchone() is not None:",
    ),
    (
        "prescribe_duplicate_dropped",
        "DuplicatePrescription is never raised",
        "        raise DuplicatePrescription(rx_id)",
        "        pass",
    ),
    (
        "prescribe_dose_guard_dropped",
        "dose range check is disabled",
        "    if isinstance(dose_mg, bool) or not isinstance(dose_mg, int) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):",
        "    if False:",
    ),
    (
        "prescribe_dose_bool_allowed",
        "True/False is accepted as a valid dose",
        "    if isinstance(dose_mg, bool) or not isinstance(dose_mg, int) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):",
        "    if not isinstance(dose_mg, int) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):",
    ),
    (
        "prescribe_dose_float_allowed",
        "a float dose such as 1.5 is accepted",
        "    if isinstance(dose_mg, bool) or not isinstance(dose_mg, int) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):",
        "    if isinstance(dose_mg, bool) or not (MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG):",
    ),
    (
        "prescribe_dose_min_off_by_one",
        "MIN_DOSE_MG lowered from 1 to 0",
        "MIN_DOSE_MG = 1",
        "MIN_DOSE_MG = 0",
    ),
    (
        "prescribe_dose_max_off_by_one",
        "MAX_DOSE_MG raised from 2000 to 2001",
        "MAX_DOSE_MG = 2000",
        "MAX_DOSE_MG = 2001",
    ),
    (
        "prescribe_stores_raw_drug",
        "prescribe stores the drug without normalization",
        "            (rx_id, encounter_id, normalized_drug, dose_mg, at),",
        "            (rx_id, encounter_id, drug, dose_mg, at),",
    ),
    (
        "prescribe_status_wrong",
        "new prescriptions are created COMPLETED",
        "\"VALUES(?, ?, ?, ?, 'ACTIVE', ?)\",",
        "\"VALUES(?, ?, ?, ?, 'COMPLETED', ?)\",",
    ),
    # -- lab orders -----------------------------------------------------------
    (
        "order_lab_state_dropped",
        "order_lab does not require IN_PROGRESS",
        "    _patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if status != ENC_IN_PROGRESS:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM lab_orders WHERE lab_id = ?\", (lab_id,)).fetchone() is not None:",
        "    _patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if False:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM lab_orders WHERE lab_id = ?\", (lab_id,)).fetchone() is not None:",
    ),
    (
        "order_lab_duplicate_dropped",
        "DuplicateLabOrder is never raised",
        "        raise DuplicateLabOrder(lab_id)",
        "        pass",
    ),
    (
        "order_lab_status_wrong",
        "new lab orders are created DONE",
        "\"INSERT INTO lab_orders(lab_id, encounter_id, test_code, status) VALUES(?, ?, ?, 'ORDERED')\",",
        "\"INSERT INTO lab_orders(lab_id, encounter_id, test_code, status) VALUES(?, ?, ?, 'DONE')\",",
    ),
    (
        "lab_number_bool_allowed",
        "_lab_number accepts bool as a numeric result",
        "def _lab_number(value: Any) -> float:\n"
        "    if isinstance(value, bool) or not isinstance(value, (int, float)):\n"
        "        raise InvalidLabValue(value)",
        "def _lab_number(value: Any) -> float:\n"
        "    if not isinstance(value, (int, float)):\n"
        "        raise InvalidLabValue(value)",
    ),
    (
        "lab_number_nan_allowed",
        "_lab_number accepts NaN/Inf",
        "    number = float(value)\n"
        "    if not math.isfinite(number):\n"
        "        raise InvalidLabValue(value)",
        "    number = float(value)\n"
        "    if False:\n"
        "        raise InvalidLabValue(value)",
    ),
    (
        "lab_critical_high_strict",
        "value == ref_high * 1.5 becomes HIGH instead of CRITICAL_HIGH",
        "    if v >= high * CRITICAL_HIGH_RATIO:",
        "    if v > high * CRITICAL_HIGH_RATIO:",
    ),
    (
        "lab_critical_high_constant",
        "CRITICAL_HIGH_RATIO raised from 1.5 to 1.6",
        "CRITICAL_HIGH_RATIO = 1.5",
        "CRITICAL_HIGH_RATIO = 1.6",
    ),
    (
        "lab_high_inclusive",
        "value == ref_high becomes HIGH instead of NORMAL",
        "    elif v > high:",
        "    elif v >= high:",
    ),
    (
        "lab_critical_low_strict",
        "value == ref_low * 0.5 becomes LOW instead of CRITICAL_LOW",
        "    elif v < low and v <= low * CRITICAL_LOW_RATIO:",
        "    elif v < low and v < low * CRITICAL_LOW_RATIO:",
    ),
    (
        "lab_critical_low_zero_bug",
        "ref_low == 0 classifies value 0 as CRITICAL_LOW (degenerate rule)",
        "    elif v < low and v <= low * CRITICAL_LOW_RATIO:",
        "    elif v <= low * CRITICAL_LOW_RATIO:",
    ),
    (
        "lab_critical_low_constant",
        "CRITICAL_LOW_RATIO raised from 0.5 to 0.6",
        "CRITICAL_LOW_RATIO = 0.5",
        "CRITICAL_LOW_RATIO = 0.6",
    ),
    (
        "lab_low_inclusive",
        "value == ref_low becomes LOW instead of NORMAL",
        "    elif v < low:",
        "    elif v <= low:",
    ),
    (
        "lab_notify_only_high",
        "CRITICAL_LOW no longer writes a notification",
        "        if flag in CRITICAL_FLAGS:",
        "        if flag == FLAG_CRITICAL_HIGH:",
    ),
    (
        "lab_notify_dropped",
        "critical results write no notification",
        "        if flag in CRITICAL_FLAGS:",
        "        if False:",
    ),
    (
        "lab_notify_payload_wrong",
        "notification payload omits the test code",
        'f"{test_code}:{flag}"',
        'f"{flag}"',
    ),
    (
        "lab_notify_kind_wrong",
        "notification kind is LAB instead of CRITICAL_LAB",
        "\"VALUES('CRITICAL_LAB', ?, ?, ?, ?)\",",
        "\"VALUES('LAB', ?, ?, ?, ?)\",",
    ),
    (
        "lab_status_not_done",
        "record_lab_result leaves the lab order ORDERED",
        "flag = ?, status = 'DONE' WHERE lab_id = ?\",",
        "flag = ?, status = 'ORDERED' WHERE lab_id = ?\",",
    ),
    (
        "lab_range_equal_bounds_allowed",
        "ref_high == ref_low is accepted",
        "    if low < 0 or high <= low or v < 0:",
        "    if low < 0 or high < low or v < 0:",
    ),
    (
        "lab_range_negative_value_allowed",
        "negative lab values are accepted",
        "    if low < 0 or high <= low or v < 0:",
        "    if low < 0 or high <= low:",
    ),
    (
        "lab_unknown_error_type",
        "unknown lab raises InvalidLabValue instead of UnknownLab",
        "        raise UnknownLab(lab_id)",
        "        raise InvalidLabValue(lab_id)",
    ),
    # -- close encounter / billing -------------------------------------------
    (
        "close_consult_fee_off_by_one",
        "CONSULT_FEE_CENTS raised from 5000 to 5001",
        "CONSULT_FEE_CENTS = 5000",
        "CONSULT_FEE_CENTS = 5001",
    ),
    (
        "close_insurance_pct_off_by_one",
        "INSURANCE_PCT lowered from 70 to 69",
        "INSURANCE_PCT = 70",
        "INSURANCE_PCT = 69",
    ),
    (
        "close_insurance_round_instead_of_floor",
        "eligible uses rounding instead of floor division",
        "    eligible = total * INSURANCE_PCT // 100",
        "    eligible = round(total * INSURANCE_PCT / 100)",
    ),
    (
        "close_cap_ignored",
        "annual insurance cap is ignored",
        "    remaining = max(0, INSURANCE_CAP_CENTS - used)",
        "    remaining = INSURANCE_CAP_CENTS",
    ),
    (
        "close_cap_constant_off_by_one",
        "INSURANCE_CAP_CENTS raised from 500000 to 500001",
        "INSURANCE_CAP_CENTS = 500000",
        "INSURANCE_CAP_CENTS = 500001",
    ),
    (
        "close_used_ignores_issued",
        "only PAID bills count toward the insurance cap",
        "        \"SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')\",\n"
        "        (patient_id,),\n"
        "    ).fetchone()\n"
        "    used = int(used_row[0]) if used_row is not None else 0",
        "        \"SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status = 'PAID'\",\n"
        "        (patient_id,),\n"
        "    ).fetchone()\n"
        "    used = int(used_row[0]) if used_row is not None else 0",
    ),
    (
        "close_no_rx_allowed",
        "encounter can be closed without an ACTIVE prescription",
        "    if not rx_rows:\n        raise EncounterStateError(\"no active prescription\")",
        "    if False:\n        raise EncounterStateError(\"no active prescription\")",
    ),
    (
        "close_unknown_price_skipped",
        "missing drug price is silently skipped",
        "        if price_row is None:\n            raise UnknownDrugPrice(str(drug))",
        "        if price_row is None:\n            continue",
    ),
    (
        "close_patient_cents_wrong",
        "patient_cents ignores insurance",
        "    patient_cents = total - insurance_cents",
        "    patient_cents = total",
    ),
    (
        "close_bill_status_wrong",
        "new bills are created PAID",
        "\"status, created_at, paid_at) VALUES(?, ?, ?, ?, ?, ?, 'ISSUED', ?, NULL)\",",
        "\"status, created_at, paid_at) VALUES(?, ?, ?, ?, ?, ?, 'PAID', ?, NULL)\",",
    ),
    (
        "close_encounter_not_closed",
        "close_encounter leaves the encounter IN_PROGRESS",
        "\"UPDATE encounters SET status = 'CLOSED', closed_at = ? WHERE encounter_id = ?\", (at, encounter_id)",
        "\"UPDATE encounters SET status = 'IN_PROGRESS', closed_at = ? WHERE encounter_id = ?\", (at, encounter_id)",
    ),
    (
        "close_rx_not_completed",
        "close_encounter leaves prescriptions ACTIVE",
        "            \"UPDATE prescriptions SET status = 'COMPLETED' WHERE encounter_id = ? AND status = 'ACTIVE'\",",
        "            \"UPDATE prescriptions SET status = 'ACTIVE' WHERE encounter_id = ? AND status = 'ACTIVE'\",",
    ),
    (
        "close_state_dropped",
        "close_encounter does not require IN_PROGRESS",
        "    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if status != ENC_IN_PROGRESS:\n"
        "        raise EncounterStateError(status)\n"
        "    rx_rows = conn.execute(",
        "    patient_id, _doctor, _dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if False:\n"
        "        raise EncounterStateError(status)\n"
        "    rx_rows = conn.execute(",
    ),
    # -- pay bill -------------------------------------------------------------
    (
        "pay_amount_mismatch_allowed",
        "any amount is accepted for a bill",
        "    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents != due:\n"
        "        raise InvalidPayment((amount_cents, due))",
        "    if False:\n"
        "        raise InvalidPayment((amount_cents, due))",
    ),
    (
        "pay_amount_float_truncation",
        "a float payment is truncated to int and accepted",
        "    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents != due:",
        "    if isinstance(amount_cents, bool) or not isinstance(amount_cents, (int, float)) or int(amount_cents) != due:",
    ),
    (
        "pay_state_dropped",
        "pay_bill does not require status ISSUED",
        "    if status != BILL_ISSUED:\n        raise BillStateError(status)",
        "    if False:\n        raise BillStateError(status)",
    ),
    (
        "pay_not_marked_paid",
        "pay_bill leaves the bill ISSUED",
        "\"UPDATE bills SET status = 'PAID', paid_at = ? WHERE bill_id = ?\", (at, bill_id)",
        "\"UPDATE bills SET status = 'ISSUED', paid_at = ? WHERE bill_id = ?\", (at, bill_id)",
    ),
    (
        "pay_not_stamped",
        "pay_bill stores paid_at as 0.0 instead of now",
        'conn.execute("UPDATE bills SET status = \'PAID\', paid_at = ? WHERE bill_id = ?", (at, bill_id))',
        'conn.execute("UPDATE bills SET status = \'PAID\', paid_at = ? WHERE bill_id = ?", (0.0, bill_id))',
    ),
    # -- cancel appointment ---------------------------------------------------
    (
        "cancel_free_window_strict",
        "cancelling exactly 86400s ahead is charged (strict >)",
        "    if slot_at - at >= CANCEL_FREE_WINDOW_SEC:",
        "    if slot_at - at > CANCEL_FREE_WINDOW_SEC:",
    ),
    (
        "cancel_window_constant",
        "CANCEL_FREE_WINDOW_SEC lowered from 86400.0 to 86000.0",
        "CANCEL_FREE_WINDOW_SEC = 86400.0",
        "CANCEL_FREE_WINDOW_SEC = 86000.0",
    ),
    (
        "cancel_late_fee_constant",
        "CANCEL_LATE_FEE_CENTS lowered from 2000 to 1999",
        "CANCEL_LATE_FEE_CENTS = 2000",
        "CANCEL_LATE_FEE_CENTS = 1999",
    ),
    (
        "cancel_late_status_wrong",
        "late cancellation is recorded as CANCELLED",
        "        new_status, fee = APPT_CANCELLED_LATE, CANCEL_LATE_FEE_CENTS",
        "        new_status, fee = APPT_CANCELLED, CANCEL_LATE_FEE_CENTS",
    ),
    (
        "cancel_state_dropped",
        "cancel_appointment does not require BOOKED",
        "    slot_at, status = float(row[0]), str(row[1])\n"
        "    if status != APPT_BOOKED:\n"
        "        raise AppointmentStateError(status)",
        "    slot_at, status = float(row[0]), str(row[1])\n"
        "    if False:\n"
        "        raise AppointmentStateError(status)",
    ),
    (
        "cancel_status_not_updated",
        "cancel_appointment leaves the appointment BOOKED",
        "conn.execute(\"UPDATE appointments SET status = ? WHERE appt_id = ?\", (new_status, appt_id))",
        "conn.execute(\"UPDATE appointments SET status = ? WHERE appt_id = ?\", ('BOOKED', appt_id))",
    ),
    (
        "cancel_fee_not_written",
        "cancellation_fees row is never written",
        "        conn.execute(\n"
        "            \"INSERT INTO cancellation_fees(appt_id, fee_cents, at) VALUES(?, ?, ?) \"\n"
        "            \"ON CONFLICT(appt_id) DO UPDATE SET fee_cents = excluded.fee_cents, at = excluded.at\",\n"
        "            (appt_id, fee, at),\n"
        "        )",
        "        pass",
    ),
    (
        "cancel_zero_fee_not_recorded",
        "free cancellation records fee_cents=1",
        "            (appt_id, fee, at),",
        "            (appt_id, fee if fee else 1, at),",
    ),
    # -- refer ----------------------------------------------------------------
    (
        "refer_same_dept_case_folded",
        "same-department referral comparison lowercases both sides",
        "    if to_dept == dept:",
        "    if to_dept.lower() == dept.lower():",
    ),
    (
        "refer_same_dept_dropped",
        "SameDeptReferral is never raised",
        "    if to_dept == dept:\n        raise SameDeptReferral(to_dept)",
        "    if False:\n        raise SameDeptReferral(to_dept)",
    ),
    (
        "refer_duplicate_dropped",
        "DuplicateReferral is never raised",
        "        raise DuplicateReferral(referral_id)",
        "        pass",
    ),
    (
        "refer_state_dropped",
        "refer does not require IN_PROGRESS",
        "    patient_id, _doctor, dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if status != ENC_IN_PROGRESS:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM referrals WHERE referral_id = ?\", (referral_id,)).fetchone() is not None:",
        "    patient_id, _doctor, dept, status, _appt = _encounter(conn, encounter_id)\n"
        "    if False:\n"
        "        raise EncounterStateError(status)\n"
        "    if conn.execute(\"SELECT 1 FROM referrals WHERE referral_id = ?\", (referral_id,)).fetchone() is not None:",
    ),
    (
        "refer_created_at_zero",
        "refer ignores now and stores created_at=0.0",
        "            (referral_id, encounter_id, patient_id, dept, to_dept, at),",
        "            (referral_id, encounter_id, patient_id, dept, to_dept, 0.0),",
    ),
    # -- patient summary ------------------------------------------------------
    (
        "summary_critical_includes_high_low",
        "critical_labs counts HIGH/LOW as critical",
        "\"WHERE e.patient_id = ? AND l.flag IN ('CRITICAL_HIGH', 'CRITICAL_LOW')\",",
        "\"WHERE e.patient_id = ? AND l.flag IN ('CRITICAL_HIGH', 'CRITICAL_LOW', 'HIGH', 'LOW')\",",
    ),
    (
        "summary_paid_includes_issued",
        "paid_cents counts unpaid ISSUED bills",
        "        \"SELECT COALESCE(SUM(patient_cents), 0) FROM bills WHERE patient_id = ? AND status = 'PAID'\", (patient_id,)",
        "        \"SELECT COALESCE(SUM(patient_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')\", (patient_id,)",
    ),
    (
        "summary_completed_counts_all",
        "completed_encounters counts open encounters too",
        "            \"SELECT COUNT(*) FROM encounters WHERE patient_id = ? AND status = 'CLOSED'\", (patient_id,)",
        "            \"SELECT COUNT(*) FROM encounters WHERE patient_id = ?\", (patient_id,)",
    ),
    (
        "summary_insurance_only_paid",
        "insurance_cents only counts PAID bills",
        "        \"SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')\",\n"
        "        (patient_id,),\n"
        "    ).fetchone()\n"
        "    return {",
        "        \"SELECT COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status = 'PAID'\",\n"
        "        (patient_id,),\n"
        "    ).fetchone()\n"
        "    return {",
    ),
    (
        "summary_referrals_wrong",
        "referrals count uses patient_id != ?",
        "conn.execute(\"SELECT COUNT(*) FROM referrals WHERE patient_id = ?\", (patient_id,))",
        "conn.execute(\"SELECT COUNT(*) FROM referrals WHERE patient_id != ?\", (patient_id,))",
    ),
    # -- schema / transaction -------------------------------------------------
    (
        "init_db_not_idempotent",
        "init_db uses CREATE TABLE without IF NOT EXISTS",
        "        CREATE TABLE IF NOT EXISTS patients(",
        "        CREATE TABLE patients(",
    ),
    (
        "init_db_index_renamed",
        "idx_bills_patient is created under a different name",
        "        CREATE INDEX IF NOT EXISTS idx_bills_patient ON bills(patient_id);",
        "        CREATE INDEX IF NOT EXISTS idx_bills_patient_v2 ON bills(patient_id);",
    ),
    (
        "schema_dose_check_removed",
        "prescriptions CHECK allows dose_mg 0",
        "dose_mg INTEGER NOT NULL CHECK(dose_mg >= 1 AND dose_mg <= 2000),",
        "dose_mg INTEGER NOT NULL CHECK(dose_mg >= 0 AND dose_mg <= 2000),",
    ),
    (
        "savepoint_rollback_removed",
        "_rollback_savepoint releases without rolling back",
        '    conn.execute("ROLLBACK TO SAVEPOINT emr_write")\n'
        '    conn.execute("RELEASE SAVEPOINT emr_write")',
        '    conn.execute("RELEASE SAVEPOINT emr_write")',
    ),
]


def main() -> int:
    workdir = Path(sys.argv[1]).resolve()
    source = (workdir / MODULE).read_text(encoding="utf-8")
    killed = 0
    results = []
    for label, description, old, new in MUTANTS:
        count = source.count(old)
        if count != 1:
            results.append({
                "label": label, "description": description, "module": MODULE,
                "status": "invalid", "reason": f"anchor matched {count} times", "failed_tests": [],
            })
            continue
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(workdir, copy)
            (copy / MODULE).write_text(source.replace(old, new, 1), encoding="utf-8")
            env = dict(os.environ)
            env["HARBOR_WORKDIR"] = str(copy)
            env["HARBOR_MUTATION_RUN"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", "tests/test_outputs.py", "-q", "-p", "no:cacheprovider",
                     "--tb=no"],
                    cwd=TASK_ROOT, env=env, capture_output=True, text=True, timeout=90,
                )
                is_killed = proc.returncode != 0
                failed = list(dict.fromkeys(FAILED_RE.findall(proc.stdout + "\n" + proc.stderr)))[:12]
                returncode = proc.returncode
                tail = (proc.stdout + proc.stderr)[-600:]
            except subprocess.TimeoutExpired:
                is_killed = True
                failed = ["__timeout__"]
                returncode = -9
                tail = "pytest timed out after 90s"
            killed += int(is_killed)
            row: dict[str, object] = {
                "label": label, "description": description, "module": MODULE,
                "status": "killed" if is_killed else "survived",
                "returncode": returncode, "failed_tests": failed,
            }
            if not is_killed:
                row["output_tail"] = tail
            results.append(row)
    total = len(MUTANTS)
    invalid = [r["label"] for r in results if r["status"] == "invalid"]
    report = {
        "task_id": "16880",
        "python": platform.python_version(),
        "mutants": total,
        "killed": killed,
        "invalid": invalid,
        "kill_rate": round(killed / total, 3) if total else 0.0,
        "results": results,
    }
    out = TASK_ROOT / "docs" / "mutation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"task_id": "16880", "python": report["python"], "mutants": total,
                      "killed": killed, "kill_rate": report["kill_rate"], "invalid": invalid},
                     ensure_ascii=False))
    survived = [r["label"] for r in results if r["status"] == "survived"]
    if survived:
        print("SURVIVED:", survived)
    return 0 if (killed == total and not invalid) else 1


if __name__ == "__main__":
    sys.exit(main())
