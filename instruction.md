# 任务：医疗 EMR 跨模块功能演进：挂号→就诊→处方过敏校验→检验危急值→医保限额计费的一体化状态机

## 1. 背景与目标

一家诊所把挂号、就诊、处方、检验、收费五个模块拼在一起用：被拉黑过敏的药还能开出去、迟到一小时的号还能签到、检验值高到危急却没人收到通知、医保年度额度用完后账单还算成报销、就诊没开始就能关单出账。团队要把这些跨模块联动做成一个**可复现、可判分**的 EMR 演进环境。

你要在 `app/emr_workflow.py` 中实现一个纯标准库 + SQLite 的 EMR 一体化状态机（10 张表、8 个索引、14 个公共函数、24 个异常类、全部常量），它必须严格满足本文档第 3～10 节的全部契约、判定顺序、边界值、排序与回滚规则。判分测试会逐条对照验证。

**任务类型**：跨模块功能演进 · **业务域**：医疗 EMR · **难度**：expert · **超长程（Ultra Long Horizon）**，估算 18 小时 / 72 小时窗口。

---

## 2. 运行环境与约定

- **Python 3.12**，仅标准库 + `sqlite3`（SQLite 单文件数据库，要求 SQLite ≥ 3.35）。运行期**无网络访问**，不导入 `socket`/`urllib`/`http`/`requests`/`httpx` 等任何网络模块，不导入 `time`/`datetime`/`random`/`secrets`/`uuid` 等时钟或随机源（结果必须完全确定）。
- 交付目录 `app/`（包内模块 `emr_workflow.py`，可含 `__init__.py`）；判分时环境变量 `HARBOR_WORKDIR` 指向提交根目录，判分测试把 `HARBOR_WORKDIR` 加入 `sys.path` 后 `import app.emr_workflow`。
- **金额**统一用整数分（cents，`int`）；**时间戳**统一用 Unix 秒（`float`，时区无关）；所有时间由调用方以参数 `now` / `slot_at` 显式传入，实现**不得读取系统时钟**。
- 运行期配置只读环境变量，代码内不得出现任何真实凭证、真实个人数据或生产数据；所有示例患者、医生、药品、检验值均为虚构夹具。
- 全部 SQL 必须**参数化**（`?` 占位符），禁止把运行期值用 f-string 拼进 SQL。
- `init_db` 必须是**幂等**的：重复调用不报错、不丢数据（`CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`）。
- 多表写入（见 §10）必须包在 `SAVEPOINT emr_write` 内，异常时 `ROLLBACK TO SAVEPOINT emr_write` 后重抛，保证零残留。
- 代码内不得 `import tests`、不得读取 `HARBOR_WORKDIR` 或判分文件。

---

## 3. 公共常量（模块级，逐字定义）

| 常量 | 值 | 含义 |
|---|---|---|
| `CHECKIN_GRACE_SEC` | `1800.0` | 签到宽限秒数（`slot_at + 1800.0` 为最后可签到时刻） |
| `CONSULT_FEE_CENTS` | `5000` | 每次关单的基础诊查费（分） |
| `INSURANCE_PCT` | `70` | 医保报销比例（70%） |
| `INSURANCE_CAP_CENTS` | `500000` | 每位患者累计医保报销上限（分，500000 = $5000） |
| `CANCEL_FREE_WINDOW_SEC` | `86400.0` | 提前取消免罚窗口（秒，24 小时） |
| `CANCEL_LATE_FEE_CENTS` | `2000` | 晚取消罚金（分） |
| `MIN_DOSE_MG` | `1` | 单次处方最小剂量（mg） |
| `MAX_DOSE_MG` | `2000` | 单次处方最大剂量（mg） |
| `CRITICAL_HIGH_RATIO` | `1.5` | 危急高值阈值系数 |
| `CRITICAL_LOW_RATIO` | `0.5` | 危急低值阈值系数 |

状态 / 标志 / 前缀常量（字符串值逐字）：

| 常量 | 值 |
|---|---|
| `FLAG_CRITICAL_HIGH` | `"CRITICAL_HIGH"` |
| `FLAG_HIGH` | `"HIGH"` |
| `FLAG_NORMAL` | `"NORMAL"` |
| `FLAG_LOW` | `"LOW"` |
| `FLAG_CRITICAL_LOW` | `"CRITICAL_LOW"` |
| `CRITICAL_FLAGS` | `("CRITICAL_HIGH", "CRITICAL_LOW")`（元组） |
| `APPT_BOOKED` | `"BOOKED"` |
| `APPT_CHECKED_IN` | `"CHECKED_IN"` |
| `APPT_NO_SHOW` | `"NO_SHOW"` |
| `APPT_CANCELLED` | `"CANCELLED"` |
| `APPT_CANCELLED_LATE` | `"CANCELLED_LATE"` |
| `APPT_ACTIVE_STATUSES` | `("BOOKED", "CHECKED_IN")` |
| `ENC_CHECKED_IN` | `"CHECKED_IN"` |
| `ENC_IN_PROGRESS` | `"IN_PROGRESS"` |
| `ENC_CLOSED` | `"CLOSED"` |
| `RX_ACTIVE` | `"ACTIVE"` |
| `RX_COMPLETED` | `"COMPLETED"` |
| `LAB_ORDERED` | `"ORDERED"` |
| `LAB_DONE` | `"DONE"` |
| `BILL_ISSUED` | `"ISSUED"` |
| `BILL_PAID` | `"PAID"` |
| `NOTIF_CRITICAL_LAB` | `"CRITICAL_LAB"` |
| `ENCOUNTER_PREFIX` | `"enc-"` |
| `BILL_PREFIX` | `"bill-"` |
| `SUMMARY_KEYS` | `("appointments", "completed_encounters", "prescriptions", "labs", "critical_labs", "referrals", "paid_cents", "insurance_cents")` |

---

## 4. 异常层次

所有领域异常继承自 `EmrError(Exception)`。除特别说明外，**未注册对象**抛 `Unknown*`，**状态不允许**抛 `*StateError`，**输入格式非法**（空标识符、非字符串、非有限数、bool 冒充数字）抛 `ValueError`。

| 异常类 | 触发条件（详见 §7 各函数） |
|---|---|
| `EmrError` | 基类 |
| `DuplicatePatient` | `register_patient` 的 `patient_id` 已存在 |
| `UnknownPatient` | `book_appointment` / `patient_summary` 的患者不存在 |
| `DuplicateAppointment` | `book_appointment` 的 `appt_id` 已存在（任何状态） |
| `UnknownAppointment` | `check_in` / `cancel_appointment` 的 `appt_id` 不存在 |
| `InvalidSlot` | `book_appointment` 的 `slot_at <= now` |
| `SlotConflict` | 同医生同 `slot_at` 已有 `BOOKED` 或 `CHECKED_IN` 预约 |
| `AppointmentStateError` | 预约当前状态不允许该操作（`check_in` 非 `BOOKED`；`cancel_appointment` 非 `BOOKED`） |
| `CheckInWindowExpired` | `check_in` 时 `now > slot_at + 1800.0`（同时把预约置 `NO_SHOW`） |
| `UnknownEncounter` | 就诊 `encounter_id` 不存在 |
| `EncounterStateError` | 就诊状态不允许该操作；`close_encounter` 无 `ACTIVE` 处方；`record_lab_result` 检验单非 `ORDERED` |
| `Forbidden` | `start_encounter` 的 `doctor_id` 与就诊归属医生不符 |
| `InvalidDose` | `prescribe` 的 `dose_mg` 不是 `int`（含 `bool`）或不在 `1..2000` |
| `DuplicatePrescription` | `prescribe` 的 `rx_id` 已存在 |
| `AllergyConflict` | `prescribe` 的药品（小写）在患者过敏列表中 |
| `DuplicateLabOrder` | `order_lab` 的 `lab_id` 已存在 |
| `UnknownLab` | `record_lab_result` 的 `lab_id` 不存在 |
| `InvalidLabValue` | 检验结果/参考范围非法（负数、`ref_high <= ref_low`、非有限数、非数字、`bool`） |
| `UnknownDrugPrice` | `close_encounter` 时某 `ACTIVE` 处方的药品未配置价格 |
| `UnknownBill` | `pay_bill` 的 `bill_id` 不存在 |
| `BillStateError` | `pay_bill` 的账单状态非 `ISSUED`（已 `PAID` 等） |
| `InvalidPayment` | `pay_bill` 的 `amount_cents` 不是 `int`（含 `bool`）或不等于 `patient_cents` |
| `DuplicateReferral` | `refer` 的 `referral_id` 已存在 |
| `SameDeptReferral` | `refer` 的 `to_dept` 与就诊 `dept` 完全相等 |

---

## 5. 输入校验通则与判定顺序（先到先抛）

**每个函数都按文档写明的顺序逐项检查，命中第一条即抛出对应异常（“先到先抛”）；实现不得调换顺序。** 通则如下：

1. **标识符守卫**（`patient_id`、`name`、`appt_id`、`dept`、`doctor_id`、`encounter_id`、`rx_id`、`drug`、`lab_id`、`test_code`、`bill_id`、`referral_id`、`to_dept`）：
   - 必须是 `str` 且 `value.strip()` 非空；否则抛 `ValueError`。
   - 除明确说明的规范化（过敏列表、药品键小写化）外，**原样存储、不裁剪**。
2. **时间戳守卫**（所有 `now`、`slot_at`）：必须是 `int` 或 `float`（**拒绝 `bool`**，因为 `bool` 是 `int` 子类），且 `math.isfinite` 为真（**拒绝 `NaN`、`Inf`、`-Inf`**）；否则抛 `ValueError`。入库时统一转 `float`。
3. **整型守卫**：`set_drug_price` 的 `price_cents` 必须是 `int`（拒绝 `bool`）且 `>= 0`，否则 `ValueError`；`dose_mg` 非 `int`/越界抛 `InvalidDose`；`amount_cents` 非 `int`/不等抛 `InvalidPayment`。**不得用 `int(...)` 静默截断浮点数**（例如 `2400.9` 不能当作 `2400`）。
4. **NaN / Inf 防护**：任何数值比较在 Python 中对 `NaN` 恒为 `False`，若不做 §5.2 守卫就会绕过 `slot_at <= now`、`now > slot_at + 1800`、`value < ref_low` 等判断。所有数值入参必须先过有限性校验。
5. **过敏规范化**：`register_patient` 的 `allergies` 可为 `None`（视为空）、`list` 或 `tuple`，元素必须全是 `str`（否则 `ValueError`）。归一化 = 每个元素 `strip().lower()`，丢弃空串，去重，**按字典序升序排序**，用英文逗号 `","` 连接；`None`/空列表存为空串 `""`。
6. **药品键规范化**：`set_drug_price` 与 `prescribe` 的药品键均为 `drug.strip().lower()`；`prescribe` 入库的 `drug` 字段就是规范化后的小写值。
7. **字符串比较大小写敏感**：`dept`、`doctor_id`、`to_dept`、`test_code` 等一律**精确比较、不折叠大小写、不裁剪空白**（只有过敏与药品键做小写规范化）。

---

## 6. 表结构（`init_db` 幂等 DDL）

`init_db(conn)` 用 `CREATE TABLE IF NOT EXISTS` 建立以下 **10 张表**，列序、类型、`NOT NULL` 与 `CHECK` 约束必须一致，再建 **8 个索引**（同样 `IF NOT EXISTS`），最后 `conn.commit()`。再次调用 `init_db(conn)` 必须成功且保留已有数据。

```sql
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
```

索引（名称与列必须一致）：

| 索引名 | 表(列) |
|---|---|
| `idx_appointments_doctor_slot` | `appointments(doctor_id, slot_at)` |
| `idx_appointments_patient` | `appointments(patient_id)` |
| `idx_encounters_patient` | `encounters(patient_id)` |
| `idx_prescriptions_encounter` | `prescriptions(encounter_id)` |
| `idx_lab_orders_encounter` | `lab_orders(encounter_id)` |
| `idx_notifications_encounter` | `notifications(encounter_id)` |
| `idx_bills_patient` | `bills(patient_id)` |
| `idx_referrals_patient` | `referrals(patient_id)` |

---

## 7. 公共函数签名与逐函数契约

模块必须导出以下 **14 个公共函数**（签名逐字，含默认值）：

```python
def init_db(conn: sqlite3.Connection) -> None
def register_patient(conn, patient_id: str, name: str, allergies: list[str] | tuple[str, ...] | None = None) -> None
def set_drug_price(conn, drug: str, price_cents: int) -> int
def book_appointment(conn, appt_id: str, patient_id: str, dept: str, doctor_id: str,
                     slot_at: float, now: float) -> dict[str, Any]
def check_in(conn, appt_id: str, now: float) -> str
def start_encounter(conn, encounter_id: str, doctor_id: str, now: float) -> None
def prescribe(conn, rx_id: str, encounter_id: str, drug: str, dose_mg: int, now: float = 0.0) -> str
def order_lab(conn, lab_id: str, encounter_id: str, test_code: str) -> str
def record_lab_result(conn, lab_id: str, value: float, ref_low: float, ref_high: float,
                      now: float = 0.0) -> str
def close_encounter(conn, encounter_id: str, now: float) -> str
def pay_bill(conn, bill_id: str, amount_cents: int, now: float) -> None
def cancel_appointment(conn, appt_id: str, now: float) -> int
def refer(conn, referral_id: str, encounter_id: str, to_dept: str, now: float = 0.0) -> str
def patient_summary(conn, patient_id: str) -> dict[str, Any]
```

### 7.1 `register_patient(conn, patient_id, name, allergies=None)`

判定顺序：
1. 标识符守卫：`patient_id`、`name`（`ValueError`）。
2. `allergies` 类型校验与规范化（§5.5；非 `list`/`tuple` 或元素非 `str` → `ValueError`）。
3. `patient_id` 已存在 → `DuplicatePatient(patient_id)`。
4. `INSERT INTO patients(patient_id, name, allergies)` 写入，`commit()`。返回 `None`。

### 7.2 `set_drug_price(conn, drug, price_cents)`

判定顺序：
1. `drug` 标识符守卫（`ValueError`）。
2. `price_cents` 必须是 `int`（拒绝 `bool`）→ 否则 `ValueError`；`price_cents < 0` → `ValueError`。
3. 键 `key = drug.strip().lower()`；UPSERT：
   `INSERT INTO drug_prices(drug, price_cents) VALUES(?, ?) ON CONFLICT(drug) DO UPDATE SET price_cents = excluded.price_cents`，`commit()`。
4. 返回 `int(price_cents)`（已有价格被覆盖）。

### 7.3 `book_appointment(conn, appt_id, patient_id, dept, doctor_id, slot_at, now)`

判定顺序（先到先抛）：
1. 标识符守卫：`appt_id`、`patient_id`、`dept`、`doctor_id`（`ValueError`）。
2. 时间戳守卫：`slot_at`、`now` 必须有限且非 `bool`（`ValueError`），转 `float`。
3. 患者不存在 → `UnknownPatient(patient_id)`。
4. `appt_id` 已存在（任何状态）→ `DuplicateAppointment(appt_id)`。
5. `slot_at <= now` → `InvalidSlot(slot_at)`（**等号** `slot_at == now` 也抛；必须严格未来）。
6. 冲突检查：存在同 `doctor_id`、同 `slot_at`（REAL 精确相等）且 `status IN ('BOOKED', 'CHECKED_IN')` 的预约 → `SlotConflict((doctor_id, slot_at))`。
   - `CANCELLED`、`CANCELLED_LATE`、`NO_SHOW` **不占号**；不同医生同一时刻允许并行。
7. `SAVEPOINT emr_write` 内 `INSERT INTO appointments(appt_id, patient_id, dept, doctor_id, slot_at, status, created_at) VALUES(..., 'BOOKED', now)`，`commit()`。
8. 返回 `{"appt_id": appt_id, "status": "BOOKED", "slot_at": float(slot_at)}`（恰好 3 个键）。

### 7.4 `check_in(conn, appt_id, now)`

判定顺序：
1. `appt_id` 标识符守卫（`ValueError`）；`now` 时间戳守卫（`ValueError`）。
2. 预约不存在 → `UnknownAppointment(appt_id)`。
3. `status != 'BOOKED'`（`CHECKED_IN`、`NO_SHOW`、`CANCELLED`、`CANCELLED_LATE`）→ `AppointmentStateError(status)`。
4. **过期分支**：`now > slot_at + CHECKIN_GRACE_SEC`（即 `now > slot_at + 1800.0`）：
   - 在 `SAVEPOINT emr_write` 内把预约 `status` 置为 `'NO_SHOW'` 并提交；
   - 然后抛 `CheckInWindowExpired(appt_id)`。**`NO_SHOW` 状态在异常抛出后必须持久保留**（之后 `cancel_appointment` 或再次 `check_in` 都因状态非 `BOOKED` 抛 `AppointmentStateError`）。
5. **成功分支**：`now <= slot_at + 1800.0`（包括早到，`now < slot_at` 也允许；等号 `now == slot_at + 1800.0` 允许签到）：
   - 在 `SAVEPOINT emr_write` 内：预约置 `'CHECKED_IN'`；插入就诊行
     `encounters(encounter_id = "enc-" + appt_id, appt_id, patient_id, doctor_id, dept, status='CHECKED_IN', opened_at=NULL, closed_at=NULL)`；
   - `commit()`，返回 `encounter_id`（即 `ENCOUNTER_PREFIX + appt_id`）。
6. 成功分支中途失败（例如插入就诊失败）必须整体回滚，预约保持 `BOOKED`。

### 7.5 `start_encounter(conn, encounter_id, doctor_id, now)`

判定顺序：
1. `encounter_id`、`doctor_id` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 就诊不存在 → `UnknownEncounter(encounter_id)`。
3. `status != 'CHECKED_IN'` → `EncounterStateError(status)`（**先判状态**）。
4. `encounter.doctor_id != doctor_id` → `Forbidden(doctor_id)`（**后判医生**：状态不符且医生也不符时，抛 `EncounterStateError`）。
5. `SAVEPOINT` 内 `UPDATE encounters SET status = 'IN_PROGRESS', opened_at = now WHERE encounter_id = ?`，`commit()`。返回 `None`。

### 7.6 `prescribe(conn, rx_id, encounter_id, drug, dose_mg, now=0.0)`

判定顺序：
1. `rx_id`、`encounter_id`、`drug` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 就诊不存在 → `UnknownEncounter(encounter_id)`。
3. `status != 'IN_PROGRESS'` → `EncounterStateError(status)`。
4. `rx_id` 已存在 → `DuplicatePrescription(rx_id)`。
5. `dose_mg` 必须是 `int`（拒绝 `bool`、浮点、字符串）且 `MIN_DOSE_MG <= dose_mg <= MAX_DOSE_MG`（`dose_mg == 1` 与 `dose_mg == 2000` 均合法，`0` 与 `2001` 非法）→ 否则 `InvalidDose(dose_mg)`。
6. 过敏检查：读取该患者归一化后的 `allergies`（已小写去重、逗号分隔），令 `normalized_drug = drug.strip().lower()`；若 `normalized_drug` 在过敏集合中 → `AllergyConflict(drug)`（**大小写无关**：患者过敏 `"Penicillin"` 时开 `"PENICILLIN"` 也冲突）。
7. `SAVEPOINT` 内 `INSERT INTO prescriptions(rx_id, encounter_id, drug, dose_mg, status, created_at) VALUES(?, ?, ?, ?, 'ACTIVE', now)`，其中 `drug` 存 `normalized_drug`；`commit()`，返回 `rx_id`。

### 7.7 `order_lab(conn, lab_id, encounter_id, test_code)`

判定顺序：
1. `lab_id`、`encounter_id`、`test_code` 标识符守卫（`ValueError`）。
2. 就诊不存在 → `UnknownEncounter(encounter_id)`。
3. `status != 'IN_PROGRESS'` → `EncounterStateError(status)`。
4. `lab_id` 已存在 → `DuplicateLabOrder(lab_id)`。
5. `SAVEPOINT` 内 `INSERT INTO lab_orders(lab_id, encounter_id, test_code, value, ref_low, ref_high, flag, status) VALUES(?, ?, ?, NULL, NULL, NULL, NULL, 'ORDERED')`，`commit()`，返回 `lab_id`。
6. `test_code` 原样存储（不折叠大小写）。

### 7.8 `record_lab_result(conn, lab_id, value, ref_low, ref_high, now=0.0)`

判定顺序：
1. `lab_id` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 检验单不存在 → `UnknownLab(lab_id)`。
3. `status != 'ORDERED'` → `EncounterStateError(status)`（同一检验单只能出一次结果，出过后状态为 `DONE`）。
4. 数值校验：`value`、`ref_low`、`ref_high` 必须是 `int`/`float`（拒绝 `bool`、字符串、`None`）且有限（拒绝 `NaN`、`Inf`、`-Inf`），否则 `InvalidLabValue`。
5. 范围校验：`ref_low < 0` 或 `ref_high <= ref_low` 或 `value < 0` → `InvalidLabValue((value, ref_low, ref_high))`。失败时检验单保持 `ORDERED` 不变。
6. **危急值判定**（按下列顺序，命中即停；`low = ref_low`，`high = ref_high`）：

   | 条件（先到先判） | `flag` |
   |---|---|
   | `value >= high * 1.5`（即 `value >= high * CRITICAL_HIGH_RATIO`；等号 `value == ref_high * 1.5` 为危急高值） | `CRITICAL_HIGH` |
   | `value > high` | `HIGH` |
   | `value < low and value <= low * 0.5`（需同时严格低于下限；`value == ref_low * 0.5` 且 `ref_low > 0` 为危急低值） | `CRITICAL_LOW` |
   | `value < low` | `LOW` |
   | 其余（含 `value == high`、`value == low` 的闭区间内） | `NORMAL` |

   边界说明：
   - `value == high` → `NORMAL`；`value == high * 1.5` → `CRITICAL_HIGH`；`value` 略小于 `high * 1.5` → `HIGH`。
   - `value == low` → `NORMAL`；`ref_low > 0` 时 `value == low * 0.5` → `CRITICAL_LOW`；略高于 `low * 0.5` → `LOW`。
   - 当 `ref_low == 0` 时，因判定要求 `value < ref_low`，`value == 0` 归为 `NORMAL`（避免把正常 0 值误报为危急低值）。
7. `SAVEPOINT` 内：
   - `UPDATE lab_orders SET value = ?, ref_low = ?, ref_high = ?, flag = ?, status = 'DONE' WHERE lab_id = ?`；
   - 若 `flag in ('CRITICAL_HIGH', 'CRITICAL_LOW')`（`CRITICAL_FLAGS`）：向 `notifications` 插入一行
     `kind='CRITICAL_LAB'`、`patient_id`（就诊患者）、`encounter_id`、`payload = f"{test_code}:{flag}"`（例：`"WBC:CRITICAL_HIGH"`）、`created_at = now`；
   - `HIGH`、`LOW`、`NORMAL` **不写通知**；
   - `commit()`，返回 `flag` 字符串。
8. 通知写入失败时必须回滚：检验单保持 `ORDERED`、`value/ref_low/ref_high/flag` 保持 `NULL`、无通知残留。

### 7.9 `close_encounter(conn, encounter_id, now)`

判定顺序（**所有检查在任何写入之前完成**）：
1. `encounter_id` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 就诊不存在 → `UnknownEncounter(encounter_id)`。
3. `status != 'IN_PROGRESS'` → `EncounterStateError(status)`（`CHECKED_IN`、`CLOSED` 都拒绝；重复关单抛 `EncounterStateError`）。
4. 查询 `SELECT rx_id, drug FROM prescriptions WHERE encounter_id = ? AND status = 'ACTIVE' ORDER BY rx_id ASC`（**确定性排序 `ORDER BY rx_id ASC`**）。无任何 `ACTIVE` 处方 → `EncounterStateError("no active prescription")`。
5. 计费总额：`total = CONSULT_FEE_CENTS`（5000）+ 按 `rx_id ASC` 顺序累加每条 `ACTIVE` 处方对应 `drug_prices.price_cents`；任一药品缺价 → `UnknownDrugPrice(drug)`（小写药品键）。缺价时不得留下任何半成品写入。
6. 已用医保额度：`used = COALESCE(SUM(insurance_cents), 0)`，范围为该患者 `status IN ('ISSUED', 'PAID')` 的全部账单（`ISSUED` 未付也占额度）。
7. 报销计算（整数分，向下取整）：
   - `eligible = total * INSURANCE_PCT // 100`（即 `total * 70 // 100`，向下取整；例：`total = 5001` → `eligible = 3500`，不是四舍五入的 3501）；
   - `remaining = max(0, INSURANCE_CAP_CENTS - used)`；
   - `insurance_cents = min(eligible, remaining)`；
   - `patient_cents = total - insurance_cents`。
   - 上限 `INSURANCE_CAP_CENTS = 500000` 为**每患者累计**（`ISSUED` 与 `PAID` 均计入；不同患者互不影响；模型不按年份归档，视为患者单账本）。
8. `SAVEPOINT emr_write` 内：
   - 插入账单：`bill_id = "bill-" + encounter_id`（即 `BILL_PREFIX + encounter_id`），`status='ISSUED'`，`created_at = now`，`paid_at = NULL`，`total_cents`、`insurance_cents`、`patient_cents` 按第 7 步；
   - `UPDATE prescriptions SET status = 'COMPLETED' WHERE encounter_id = ? AND status = 'ACTIVE'`；
   - `UPDATE encounters SET status = 'CLOSED', closed_at = now WHERE encounter_id = ?`；
   - `commit()`，返回 `bill_id`。
9. 中途任何一步失败必须整体回滚（账单、处方、就诊状态全部保持关单前）。

### 7.10 `pay_bill(conn, bill_id, amount_cents, now)`

判定顺序：
1. `bill_id` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 账单不存在 → `UnknownBill(bill_id)`。
3. `status != 'ISSUED'` → `BillStateError(status)`（已 `PAID` 再付抛此错）。
4. `amount_cents` 必须是 `int`（拒绝 `bool`、浮点、字符串）且**恰好等于** `patient_cents` → 否则 `InvalidPayment((amount_cents, patient_cents))`。少付、多付、负数、`2400.9` 都抛 `InvalidPayment`。
5. `SAVEPOINT` 内 `UPDATE bills SET status = 'PAID', paid_at = now WHERE bill_id = ?`，`commit()`。返回 `None`。

### 7.11 `cancel_appointment(conn, appt_id, now)`

判定顺序：
1. `appt_id` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 预约不存在 → `UnknownAppointment(appt_id)`。
3. `status != 'BOOKED'` → `AppointmentStateError(status)`（`CHECKED_IN`、`NO_SHOW`、`CANCELLED`、`CANCELLED_LATE` 都拒绝）。
4. 免罚判断：`slot_at - now >= CANCEL_FREE_WINDOW_SEC`（即 `slot_at - now >= 86400.0`；**等号 `slot_at - now == 86400.0` 免罚**）：
   - 免罚：新状态 `CANCELLED`，`fee = 0`；
   - 否则（`slot_at - now < 86400.0`，包括 `now > slot_at` 的负数差值）：新状态 `CANCELLED_LATE`，`fee = CANCEL_LATE_FEE_CENTS = 2000`。
5. `SAVEPOINT` 内：
   - `UPDATE appointments SET status = ? WHERE appt_id = ?`；
   - 写入 `cancellation_fees(appt_id, fee_cents, at = now)`（**免罚与罚金都写一行**，免罚时 `fee_cents = 0`；已存在则 UPSERT 覆盖）；
   - `commit()`，返回 `fee`（`0` 或 `2000`）。
6. 取消后的预约不再占用医生时段：同医生同 `slot_at` 可再次 `book_appointment`（新 `appt_id`）。
7. 中途失败（如写 `cancellation_fees` 失败）必须回滚预约状态。

### 7.12 `refer(conn, referral_id, encounter_id, to_dept, now=0.0)`

判定顺序：
1. `referral_id`、`encounter_id`、`to_dept` 标识符守卫；`now` 时间戳守卫（`ValueError`）。
2. 就诊不存在 → `UnknownEncounter(encounter_id)`。
3. `status != 'IN_PROGRESS'` → `EncounterStateError(status)`。
4. `referral_id` 已存在 → `DuplicateReferral(referral_id)`。
5. `to_dept == encounter.dept`（**精确字符串相等、区分大小写、不裁剪空白**）→ `SameDeptReferral(to_dept)`。
6. `SAVEPOINT` 内 `INSERT INTO referrals(referral_id, encounter_id, patient_id, from_dept, to_dept, created_at) VALUES(?, ?, ?, encounter.dept, to_dept, now)`，`commit()`，返回 `referral_id`。

### 7.13 `patient_summary(conn, patient_id)`

判定顺序：
1. `patient_id` 标识符守卫（`ValueError`）；患者不存在 → `UnknownPatient(patient_id)`。
2. 返回一个 `dict`，**键序与 `SUMMARY_KEYS` 完全一致**，恰好 8 个键：

| 键 | 口径（SQL 语义） |
|---|---|
| `appointments` | `COUNT(*) FROM appointments WHERE patient_id = ?`（**所有状态**都计，含取消/爽约） |
| `completed_encounters` | `COUNT(*) FROM encounters WHERE patient_id = ? AND status = 'CLOSED'` |
| `prescriptions` | 该患者全部就诊下的所有处方行数（`prescriptions JOIN encounters`，任何状态都计） |
| `labs` | 该患者全部就诊下的所有检验单行数（`lab_orders JOIN encounters`，任何状态都计） |
| `critical_labs` | 上述检验单中 `flag IN ('CRITICAL_HIGH', 'CRITICAL_LOW')` 的行数（`HIGH`/`LOW` 不计） |
| `referrals` | `COUNT(*) FROM referrals WHERE patient_id = ?` |
| `paid_cents` | `COALESCE(SUM(patient_cents), 0) FROM bills WHERE patient_id = ? AND status = 'PAID'` |
| `insurance_cents` | `COALESCE(SUM(insurance_cents), 0) FROM bills WHERE patient_id = ? AND status IN ('ISSUED', 'PAID')` |

3. 所有计数/金额都是 `int`；无数据时为 `0`。

---

## 8. 跨模块状态机总览

```
appointments:  BOOKED ──check_in(按时)──▶ CHECKED_IN
                 │                            │
                 ├─check_in(超时)──▶ NO_SHOW   │  (encounters 由 check_in 创建: CHECKED_IN)
                 └─cancel_appointment──▶ CANCELLED / CANCELLED_LATE

encounters:    CHECKED_IN ──start_encounter(医生匹配)──▶ IN_PROGRESS ──close_encounter──▶ CLOSED
                                                                │
                                                                ├─ prescribe  → prescriptions(ACTIVE → close 时 COMPLETED)
                                                                ├─ order_lab  → lab_orders(ORDERED → record_lab_result → DONE)
                                                                └─ refer      → referrals
bills:         (close_encounter 创建) ISSUED ──pay_bill(金额精确)──▶ PAID
notifications: record_lab_result 遇 CRITICAL_HIGH / CRITICAL_LOW 时写入 CRITICAL_LAB
```

跨模块联动要点：
- 过敏校验跨 `patients.allergies`（挂号时归一化）与 `prescriptions`（开方时校验）。
- 危急值跨 `lab_orders` → `notifications`。
- 计费跨 `prescriptions`（ACTIVE、按 `rx_id ASC`）→ `drug_prices` → `bills` → `patient_summary`。
- 状态封闭性：`CLOSED` 就诊不能再开方、开检验、转诊或再次关单；`PAID` 账单不能重付；`CANCELLED`/`NO_SHOW` 预约不能签到或取消；同一 `appt_id`/`rx_id`/`lab_id`/`referral_id` 永不复用。

---

## 9. 排序、tie-break 与确定性

- `close_encounter` 读取 `ACTIVE` 处方用 `ORDER BY rx_id ASC`（确定性顺序，缺价时按 `rx_id` 升序第一个缺价药品抛 `UnknownDrugPrice`）。
- `notifications` 的 `notification_id` 为 `INTEGER PRIMARY KEY AUTOINCREMENT`，查询通知用 `ORDER BY notification_id ASC` 即为写入顺序（tie-break 由自增主键保证）。
- `patient_summary` 的字典键顺序固定为 `SUMMARY_KEYS`；所有聚合用 `COALESCE(..., 0)` 保证空表返回 0。
- 全部函数只依赖入参 `now`，不读系统时钟、不用随机数，同一输入序列在任意机器上产生完全相同的结果（含 `created_at`、`opened_at`、`closed_at`、`paid_at`、`at`）。

---

## 10. 事务与回滚（多表写入原子性）

以下函数存在多表/多步写入，必须整体成功或整体回滚（`SAVEPOINT emr_write` → 失败 `ROLLBACK TO SAVEPOINT emr_write` + `RELEASE SAVEPOINT emr_write` 后重抛 → 成功 `RELEASE SAVEPOINT emr_write` + `commit()`）：

| 函数 | 写入步骤 |
|---|---|
| `check_in` | ① `appointments.status` → `CHECKED_IN`；② `INSERT encounters` |
| `check_in`（过期） | `appointments.status` → `NO_SHOW`（提交后抛 `CheckInWindowExpired`，状态保留） |
| `prescribe` | `INSERT prescriptions` |
| `order_lab` | `INSERT lab_orders` |
| `record_lab_result` | ① `UPDATE lab_orders`（结果/flag/DONE）；② `INSERT notifications`（仅危急值） |
| `close_encounter` | ① `INSERT bills`；② `UPDATE prescriptions` → `COMPLETED`；③ `UPDATE encounters` → `CLOSED` |
| `pay_bill` | `UPDATE bills` → `PAID` |
| `cancel_appointment` | ① `UPDATE appointments`；② `INSERT/UPSERT cancellation_fees` |
| `refer` | `INSERT referrals` |
| `book_appointment` | `INSERT appointments` |

验证方式：在测试中用 SQLite 触发器（`CREATE TRIGGER ... BEFORE INSERT/UPDATE ... BEGIN SELECT RAISE(ABORT, 'boom'); END;`）让第 ②/③ 步失败，断言第 ① 步的表内状态零变化；移除触发器后同 ID 可重试成功。

---

## 11. 判分方式与交付物

判分命令：

```sh
HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v
```

判分包含：
- **包级检查**：`task.yaml` / `instruction.md` / `milestones.json`（6 里程碑 + 显式 `edges` + 遥测字段）/ 布局与可执行位 / 测试与变异报告 / 审计记录 / 来源与许可 / 环境清单与自检 / README AC 对照 / 禁网与确定性 / starter 桩 / 结果产物 / 参考解安全扫描。
- **行为与边界**：常量与异常层次、`init_db` 幂等与表结构/CHECK/索引、标识符与数值守卫（空串/空白/非 str/`bool`/`NaN`/`Inf`）、挂号/签到宽限/冲突/取消窗口/过敏大小写/剂量边界/检验阈值与危急通知/医保上限与向下取整/精确支付/转诊/汇总口径/回滚/文件连接隔离/端到端全流程。
- 参考解必须全量通过；空提交（`starter/` 的 `NotImplementedError` 桩）必须失败；变异测试 `min_kill_rate: 1.0`；`ruff` 与 `mypy` 0 问题。

交付物：
- `app/emr_workflow.py`：上述 14 个公共函数、24 个异常类、全部常量与 10 表 8 索引 DDL。
- 参考解注入脚本 `solution/solve.sh`（把参考实现复制到给定 workdir 的 `app/`）。
- 任务包结构校验 `scripts/validate_structure.py`、变异测试 `scripts/mutation_check.py`、里程碑回放 `scripts/run_milestones.py`、一键门禁 `scripts/run.sh`。
- `docs/` 下的来源许可、可追溯记录、模型试做、反作弊审计、依赖图、实测结果、变异报告、遥测日志。
