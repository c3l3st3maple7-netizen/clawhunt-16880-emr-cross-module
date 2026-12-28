# 可追溯性 / Provenance · #16880

| 项 | 内容 |
|---|---|
| 任务 ID | 16880 |
| 标题 | 医疗 EMR 跨模块功能演进：挂号→就诊→处方过敏校验→检验危急值→医保限额计费的一体化状态机 |
| 类型 / 领域 | 跨模块功能演进 · 医疗 EMR · expert · Ultra Long Horizon（估算 18h / 72h 窗口） |
| 作者 | maple-api（原创，2026-12-25 初版；2026-12-28 对抗性 QA 加固） |
| 初版位置 | 本地 PoC `bids-20261225-b5/16880`（归档，不改动） |
| 加固版本 | `poc-16880`（本仓库，公开 GitHub 仓库交付） |
| 构造方式 | 依据题面规格从零编写参考解、判分测试、变异体、遥测回放与审计记录；未使用任何第三方代码、题面或数据集 |
| 外部素材 | 无。所有患者、医生、科室、药品、检验项目、挂号/处方/检验/转诊编号与时间戳均为测试内联生成的虚构夹具 |
| 真实数据 / 凭证 / 隐私 | 无（审计脚本对 61 个夹具字面量与凭证形态做静态扫描，0 命中） |
| 运行期依赖 | Python 3.12 标准库 + sqlite3（PSF License / Public Domain） |
| 判分工具依赖 | pytest、ruff、mypy、PyYAML（MIT 系许可，仅开发/判分） |
| 授权 | 见根目录 `LICENSE` 与 `docs/SOURCES.md`：允许买方用于 AI 模型训练与评测、改写加工与再分发 |
| 复现产物 | `docs/test-results.txt`（`sh scripts/run.sh` 原样输出，绝对路径已脱敏）、`docs/mutation_report.json`（104 变异体）、`docs/run-telemetry.jsonl`（6 行）、`docs/audit_record.json` |
| 提交历史 | 公开仓库 `clawhunt-16880-emr-cross-module` 的 Git 提交保留每一步构造记录 |

## 对抗性 QA 加固记录（2026-12-28）

| # | 发现（初版真实缺陷） | 处置 |
|---|---|---|
| 1 | 初版 `instruction.md` 仅 32 行 / 4,529 字符概述：未列常量取值、22 个异常及基类、10 张表 DDL 列序与 CHECK、索引、函数签名与默认值、各函数判定顺序、危急值等号边界、通知 `payload` 格式、计费取整/上限公式、汇总口径、回滚与排序 → 仅依据题面的模型必然漏实现或口径不一致 | 重写 `instruction.md`（25,014 字符）：逐字列全 35 常量、24 异常、10 表 DDL、8 索引、14 函数签名与判定顺序、阈值表、边界与 SAVEPOINT；`test_instruction_documents_public_api`（125 符号 + 30 短语）与 `validate_structure.py`（100+ 符号）每次 gate 复核 |
| 2 | `init_db` 无任何索引、无 CHECK 约束（状态/剂量/金额/转诊同科室均可写入非法值） | 新增 8 个索引（`idx_appointments_doctor_slot` 等）与全部 CHECK（状态枚举、`dose_mg 1..2000`、金额非负、`from_dept <> to_dept`）；`test_init_db_idempotent_and_schema` 锁定 10 表精确列序、8 索引名与 9 类非法插入的 `IntegrityError` |
| 3 | `book_appointment` 未校验 `NaN`/`Inf`/`bool`：`slot_at=NaN` 时 `NaN <= now` 恒为假 → **无限期预约被接受**且 SQLite 把 NaN 存成 NULL；`now=NaN` 使 `created_at` 为 NULL；`slot_at=True` 被当作 1.0 | 新增 `_require_finite`（拒 `bool`、`NaN`、`Inf`、非数字 → `ValueError`）用于所有 `now`/`slot_at`；`test_identifier_and_number_guards` 逐函数覆盖 7 类非法值并断言零入库 |
| 4 | `record_lab_result` 的 `value=NaN` 绕过全部阈值比较 → 返回 `NORMAL` 并入库 NULL；`ref_low=NaN`/`ref_high=Inf` 被接受；`value=True` 当作 1.0 | 新增 `_lab_number`（非 int/float、`bool`、`NaN`/`Inf` → `InvalidLabValue`）；`test_record_lab_result_invalid_values_and_unknown_lab` 覆盖 12 类非法输入并断言检验单保持 `ORDERED`、无通知 |
| 5 | **`ref_low == 0` 退化**：字面规则 `value <= ref_low * 0.5` 在 `ref_low=0, value=0` 时把正常 0 值误判为 `CRITICAL_LOW` 并写危急通知（假警报） | `CRITICAL_LOW` 增加 `value < ref_low` 前提（对 `ref_low > 0` 与字面规则完全等价）；`test_record_lab_result_flag_boundaries` 锁定 `ref_low=0` 时 0 → `NORMAL`、5 → `NORMAL`、10 → `NORMAL`、10.01 → `HIGH`；变异体 `lab_critical_low_zero_bug` 被杀 |
| 6 | `prescribe` 的 `dose_mg` 校验漏洞：`True`（bool 是 int 子类）被接受为 1mg；`1.5` 通过 `1 <= 1.5 <= 2000` 后被 `int()` 静默截断成 1 入库；`NaN` 通过范围检查后在 `int(nan)` 处抛 `ValueError`（异常类型错）；`"100"` 抛 `TypeError`（500 泄漏） | 改为 `isinstance(dose_mg, bool) or not isinstance(dose_mg, int) or not (1 <= dose_mg <= 2000)` → 一律 `InvalidDose`；`test_prescribe_dose_bounds_and_validation_order` 覆盖 10 类非法剂量（0/-5/2001/True/False/1.5/"100"/None/NaN/Inf） |
| 7 | `pay_bill` 用 `int(amount_cents) != int(patient_cents)`：`2400.9` 被截断成 2400 → **少付 0.9 被接受**；`True` 被当作 1；浮点/字符串行为未定义 | 严格 `int`（拒 `bool`）且精确等于 `patient_cents` → `InvalidPayment`；`test_pay_bill_validation` 覆盖 11 类非法金额并断言账单仍 `ISSUED`、`paid_at` 为 NULL |
| 8 | `set_drug_price` 的 `price_cents=True` 被接受为 1、`1.5` 被 `int()` 截断成 1；`drug="   "` 仅判 `not drug` 不拦截空白 | `_require_identifier` + `_require_int` + `price_cents >= 0` → `ValueError`；`test_set_drug_price_upsert` 与 `test_identifier_and_number_guards` 锁定 |
| 9 | `register_patient` 接受空白 `patient_id`/`name`；过敏列表元素非 `str` 时 `.strip()` 抛 `AttributeError`（500 泄漏）；把字符串当过敏列表会逐字符拆开 | 标识符守卫 + `allergies` 必须为 `list`/`tuple` 且元素全为 `str`（否则 `ValueError`）；`test_register_patient_normalization_and_duplicate` 验证去重、去空白、小写、字典序与 5 类非法输入零入库 |
| 10 | `record_lab_result` 对不存在的 `lab_id` 抛 `InvalidLabValue(lab_id)`——用“值非法”描述“资源不存在”，与全模块 `Unknown*` 约定矛盾 | 新增 `UnknownLab` 异常（24 个异常类），顺序 `UnknownLab → EncounterStateError → InvalidLabValue`；`test_record_lab_result_invalid_values_and_unknown_lab` 锁定 |
| 11 | 多表写入无事务保护：`check_in`（UPDATE appointments + INSERT encounters）、`record_lab_result`（UPDATE lab + INSERT notifications）、`close_encounter`（INSERT bill + UPDATE prescriptions + UPDATE encounters）、`cancel_appointment`（UPDATE appt + INSERT cancellation_fees）— 中途失败（触发器 ABORT）时先写入的行留在未提交事务里，调用方一旦 commit 就留下半完成状态 | 全部包进 `SAVEPOINT emr_write`，异常 `ROLLBACK TO SAVEPOINT emr_write` 后重抛；4 条触发器 ABORT 测试验证零残留、移除触发器后同 ID 可重试；变异体 `savepoint_rollback_removed` 被杀 |
| 12 | 各函数判定顺序未定义：`start_encounter` 状态与医生、`prescribe` 重复与剂量、`refer` 重复与同科室、`check_in` 状态与窗口、`book_appointment` 患者/重复/时段/冲突——实现间异常口径必然漂移 | `instruction.md` 逐函数写明“先到先抛”顺序；`test_book_appointment_validation_order`、`test_start_encounter_state_and_forbidden_order`、`test_close_encounter_validation_order`、`test_refer_rules`（重复先于同科室）等逐条锁定；变异体 `start_forbidden_before_state` 被杀 |
| 13 | `refer` 签名无 `now` 参数，`created_at` 硬编码 `0.0`；`to_dept="   "` 空白被接受；`to_dept`/`dept` 大小写比较语义未定义 | 新增向后兼容的可选参数 `now: float = 0.0`（有限性校验）并写入 `created_at`；空白 `to_dept` → `ValueError`；精确比较（区分大小写、不裁剪）写入题面并用 `test_refer_rules`（`dept_gen` 允许、`DEPT_GEN` 拒绝）锁定；变异体 `refer_same_dept_case_folded` 被杀 |
| 14 | `cancel_appointment` 的免罚等号边界（`slot_at - now == 86400.0`）与“免罚也写 `cancellation_fees`（`fee_cents=0`）”未文档化、无测试；取消后时段是否释放未测 | 题面写明边界与费用行语义；`test_cancel_appointment_window_fees_and_rebook` 锁定 86400.0→0、86399.99→2000、过期后取消→2000、CHECKED_IN 拒绝、取消后同医生同 slot 可重订；变异体 `cancel_free_window_strict`/`cancel_zero_fee_not_recorded` 被杀 |
| 15 | `check_in` 过期分支先持久化 `NO_SHOW` 再抛 `CheckInWindowExpired`——行为未文档化，也未验证之后的取消/再签到被拒绝；成功分支中途失败的回滚未测 | 题面专列过期分支与持久化要求；`test_check_in_grace_boundaries_and_no_show`（2800.0 等号允许、4800.01 过期 `NO_SHOW` 持久、之后 `AppointmentStateError`）与 `test_check_in_rollback_on_encounter_insert_failure` 锁定 |
| 16 | 医保计费仅有一个 3 连单测：`//` 向下取整边界（非整数 70%）、恰好触及 500000 上限、部分剩余额度、`ISSUED` 是否占额度、患者隔离、改价后关单取现价——均无覆盖 | 补齐：`total=5001 → eligible=3500`（非 3500.7 四舍五入）、`505000×3` 超额归零、`500000 → 350000+150000` 部分剩余、`714286 → 500000` 恰好封顶、P1 用尽不影响 P2、关单前改价取现价；`test_insurance_cap_accumulation_and_patient_isolation`、`test_price_change_before_close_uses_current_price`、`test_close_encounter_bill_math_rounding_and_status` |
| 17 | `close_encounter` 对 `UnknownDrugPrice` 的“零写入”保证未测；`ACTIVE` 过滤（COMPLETED 处方不收费）未测；`bill_id`/`encounter_id` 前缀与状态流转未逐项断言 | 题面写明“所有检查在写入前完成”；`test_close_encounter_validation_order` 断言缺价后无账单、就诊仍 `IN_PROGRESS`、处方仍 `ACTIVE`；`test_close_encounter_ignores_completed_prescriptions` 预置 COMPLETED 无价处方验证不收费；`test_close_encounter_bill_math_rounding_and_status` 锁定 `bill-enc-…`、`ISSUED`、`paid_at=NULL`、`CLOSED`、`COMPLETED` |
| 18 | `record_lab_result` 通知格式与顺序隐式：`kind='CRITICAL_LAB'`、`payload="{test_code}:{flag}"`、`created_at=now`、仅危急值写通知、`ORDER BY notification_id ASC` | 写入题面并用 `test_record_lab_result_notifications_and_state` 锁定（4 张检验单 → 2 条通知精确元组与顺序；`HIGH`/`NORMAL` 零通知）；变异体 `lab_notify_payload_wrong`/`lab_notify_only_high`/`lab_notify_dropped` 被杀 |
| 19 | `patient_summary` 口径隐式：`appointments` 是否计取消/爽约、`completed_encounters` 是否只计 `CLOSED`、`critical_labs` 是否含 `HIGH`/`LOW`、`paid_cents` 与 `insurance_cents` 的账单状态范围、键序——无测试覆盖 | 题面逐键写出 SQL 语义与 `SUMMARY_KEYS` 顺序；`test_patient_summary_empty_rich_and_isolation` 用混合状态夹具（取消/爽约/已签到未关单/4 张检验含 HIGH/ISSUED 未付/PAID）断言 8 键精确值与患者隔离；变异体 `summary_critical_includes_high_low`/`summary_completed_counts_all`/`summary_insurance_only_paid`/`summary_referrals_wrong` 被杀 |
| 20 | 初版判分测试仅 16 条、变异仅 3 个、`audit_record.json` 为 `pending`、无模型试做/反作弊审计/环境清单/许可/依赖图/遥测/CI/README AC 对照 | 扩充为 **45 条测试**（14 条包级 + 31 条行为/边界/对抗）、**104 个语义变异体**全部被杀（`docs/mutation_report.json` 记录每个变异体的 `description`/`module`/`failed_tests`）、7 项反作弊审计（`docs/anti-cheat-audit.md`）、洁净室模型试做（622 行 / 45 passed，`docs/model-trial.md`）、`environment/`、`LICENSE`、`docs/{PROVENANCE,model-trial,anti-cheat-audit,dag}.md`、`docs/run-telemetry.jsonl`、`.github/workflows/ci.yml` 全量补齐 |

## 评测维度加固（新增覆盖）

- **边界值**：`slot_at == now` 拒绝、`slot_at = now + 0.0001` 允许；签到 `now == slot_at + 1800.0` 允许、`+0.01` 过期；`dose_mg` 0/1/2000/2001；危急值 `30.0`（`1.5×20`）/`29.999`/`20.0`/`20.001`/`10.0`/`9.999`/`5.0`（`0.5×10`）/`5.001`/`0.0`；`ref_low=0` 退化；取消 `slot_at - now == 86400.0` 免罚、`+0.01` 罚 2000；投保 `total * 70 // 100` 向下取整（5001→3500）与恰好封顶（714286→500000）；支付 `due-1`/`due+1`/`due+0.9`/`-due`/`0`/`True`/`"2400"`。
- **事务 / 幂等**：`check_in` 插入就诊 ABORT、`record_lab_result` 通知 ABORT、`close_encounter` 更新就诊 ABORT、`cancel_appointment` 费用行 ABORT 均零残留且可重试；重复 `init_db` 保留数据；关单/支付后再次操作被状态拒绝。
- **隔离性**：同一 SQLite 文件两个连接验证跨模块可见性（挂号/签到/就诊/处方/检验/通知/账单/支付/汇总）；患者间账单、上限、通知、汇总互不串扰；`referrals` 计数按患者过滤（变异体 `summary_referrals_wrong` 被杀）。
- **安全 / 合规**：`init_db` 10 表 CHECK 拒绝非法状态/剂量/金额/同科室转诊；全 SQL 参数化；无时钟/随机源；禁网夹具下全部通过；参考解零夹具字面量、零凭证形态。

## 已知限制（如实记录）

- `INSURANCE_CAP_CENTS` 按患者累计而非按日历年归档（无年份字段，题面与 README 已注明为单年度账本简化）。
- `refer` 的 `to_dept` 不做科室主数据归一化（精确比较）；`dept` 大小写敏感。
- 并发写竞争未纳入考核（SQLite 单文件、离线环境）；`now` 单调性由调用方保证。
- 模型试做为同系列模型洁净室试做，非第三方盲测；token 为字符数估算。
