# Harbor 任务环境 · #16880 医疗 EMR 跨模块功能演进：挂号→就诊→处方过敏校验→检验危急值→医保限额计费的一体化状态机

- 类型：跨模块功能演进 · 领域：医疗 EMR · 难度：expert · 超长程（Ultra Long Horizon，估算 18h / 72h 窗口）
- 运行时：Python 3.12.16 + SQLite（标准库 `sqlite3` 单文件），**无网络、无第三方运行期依赖**
- 入口：`sh scripts/run.sh`（版本 → 结构校验 → 空提交必失败 → 参考解注入 → 变异测试 → 参考解 pytest -v → ruff → mypy）

## 目录（1:1 文件清单）

| 路径 | 说明 |
|---|---|
| `task.yaml` | Harbor 任务定义（id=16880、expert、harbor、grading 开关） |
| `instruction.md` | 完整任务说明（背景、逐字 35 常量/24 异常/10 表 DDL/8 索引、校验通则与先到先抛顺序、14 个公共函数签名与判定顺序、危急值阈值表、计费与医保上限公式、回滚规则、边界与判分） |
| `milestones.json` | 6 个里程碑拆解、`depends_on` + 显式 `edges`（8 条）、每里程碑检查点/检查命令、遥测字段与 `log_path` |
| `docs/dag.md` | 依赖图（Mermaid）+ 里程碑检查点表 + 遥测说明 |
| `environment/README.md` | 运行时/网络/依赖说明与复现步骤 |
| `environment/requirements-dev.txt` | 仅判分工具：`pytest>=8`、`ruff>=0.5`、`mypy>=1.10`、`PyYAML>=6.0` |
| `environment/check_env.py` | 运行时自检（Python ≥ 3.12、sqlite ≥ 3.35、关键文件与判分工具齐全） |
| `starter/app/{__init__,emr_workflow}.py` | 空提交骨架（192 字节 `NotImplementedError` 桩） |
| `solution/solve.sh` + `solution/app/{__init__,emr_workflow}.py` | 参考解注入脚本与完整参考实现（730 行） |
| `tests/test_outputs.py` | 判分测试（45 条：14 条包级检查 + 31 条行为/边界/对抗性用例，含禁网夹具） |
| `scripts/run.sh` | 一键 gates（`100755`），结果写入 `docs/test-results.txt`（已脱敏绝对路径） |
| `scripts/validate_structure.py` | 结构/DAG/遥测/审计/许可/变异/确定性/参数化 SQL/输入守卫/SAVEPOINT/幂等 DDL/文档符号 静态校验 |
| `scripts/mutation_check.py` | 变异测试：104 个语义变异体全部被杀 → `docs/mutation_report.json`（含每个变异体的失败用例名） |
| `scripts/run_milestones.py` | 按拓扑序回放里程碑检查并写 `docs/run-telemetry.jsonl` |
| `docs/SOURCES.md` / `docs/PROVENANCE.md` / `LICENSE` | 来源与授权说明、可追溯与 20 项对抗性 QA 加固记录、授权全文 |
| `docs/audit_record.json` / `docs/model-trial.md` / `docs/anti-cheat-audit.md` | 模型试做（completed/passed）与反作弊审计（7 项 pass） |
| `docs/test-results.txt` / `docs/mutation_report.json` / `docs/run-telemetry.jsonl` | 实测产物（每次 gate 重新生成） |
| `.github/workflows/ci.yml` | GitHub Actions：Python 3.12 上跑 `check_env.py` + `sh scripts/run.sh` + 遥测回放 |
| `.gitignore` | 排除缓存、venv、试做目录、临时 DB |

## 复现（干净环境）

```sh
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r environment/requirements-dev.txt
python environment/check_env.py
sh scripts/run.sh
python3 scripts/run_milestones.py
```

退出码 0 且最后一行输出 `ALL GATES PASSED` 表示环境可稳定复现（`docs/test-results.txt` 保存已脱敏原样输出）。

## 实测结果（Python 3.12.16，见 `docs/test-results.txt`）

- 结构校验：`ok: true`（6 milestones / 8 dag_edges / acyclic / telemetry_rows 6 / mutants 104）
- 空提交：退出码非 0（starter 桩下 31 条行为用例全部报错）
- 参考解：`45 passed`
- 变异测试：**104/104 killed，kill_rate 1.0**
- `ruff`：`All checks passed!` · `mypy`：`Success: no issues found in 2 source files`
- 模型试做（洁净室，仅依据 `instruction.md` + `starter/`）：`45 passed`（622 行，tokens 估算 in 6302 / out 5628，见 `docs/audit_record.json`）

## 验收标准（AC）1:1 对照

| # | 验收标准 | 交付物 / 机制 | 测试 / 证据 |
|---|---|---|---|
| 1 | 一个 Harbor 任务环境「医疗 EMR·跨模块功能演进」：任务说明、环境、参考解、判分测试齐全，环境可稳定复现 | `task.yaml`、`instruction.md`（25,014 字符）、`environment/`、`solution/`、`tests/`、`scripts/run.sh`（100755） | `test_task_yaml_and_layout`、`test_environment_manifest`、`test_environment_self_check`、`test_instruction_documents_public_api`；`sh scripts/run.sh` 退出 0 |
| 2 | 参考解通过判分，空提交不通过 | `solution/solve.sh` 注入参考实现；starter 为 `NotImplementedError` 桩 | `scripts/run.sh` 第 2/7 步（空提交 exit 1）与第 5/7 步（参考解 45 passed） |
| 3 | 测试经变异测试验证并附结果 | `scripts/mutation_check.py` 104 个语义变异体 → `docs/mutation_report.json`（含每个变异体 description / module / failed_tests） | `test_mutation_report`（mutants 104, killed 104, kill_rate 1.0） |
| 4 | 附里程碑拆解、依赖图、各里程碑检查点 | `milestones.json`（6 里程碑 + 8 条显式 `edges`）、`docs/dag.md`（Mermaid）、`docs/run-telemetry.jsonl`（6 行 8 字段） | `test_milestones_dag`、`test_telemetry_records`、`scripts/run_milestones.py` 6/6 exit 0 |
| 5 | 交付前完成一次模型试做与反作弊审计并附记录 | `docs/audit_record.json`、`docs/model-trial.md`、`docs/anti-cheat-audit.md` | `test_audit_record_schema`（completed/passed、tokens、7 项检查全 pass） |
| 6 | 附来源与授权说明 | `docs/SOURCES.md`、`docs/PROVENANCE.md`、`LICENSE` | `test_sources_license`（原创/AI 训练/授权/许可/不含任何真实生产数据；LICENSE 含 AI training/evaluation/modify/redistribute） |

## 任务实现摘要（参考解 · `app/emr_workflow.py`）

- 表：`patients`、`drug_prices`、`appointments`、`encounters`、`prescriptions`、`lab_orders`、`notifications`、`bills`、`cancellation_fees`、`referrals`（`init_db` 幂等 `CREATE TABLE/INDEX IF NOT EXISTS`；8 个索引；全部 SQL 参数化；列级 CHECK 约束）。
- 校验：`_require_identifier`（非空 `str`，不裁剪）、`_require_finite`（拒 `bool`、拒 `NaN`/`Inf`）、`_require_int`（拒 `bool`）、`_lab_number`（`InvalidLabValue`）、过敏列表 `strip().lower()` 去重升序逗号串、药品键 `strip().lower()`。
- 挂号/签到：`book_appointment` 先到先抛（标识符 → 时间戳 → `UnknownPatient` → `DuplicateAppointment` → `InvalidSlot`（`slot_at <= now`）→ `SlotConflict`（同医生同 `slot_at` 且 `BOOKED`/`CHECKED_IN`））；`check_in` 在 `now > slot_at + 1800.0` 时先把预约置 `NO_SHOW` 并提交再抛 `CheckInWindowExpired`；等号边界允许；早到允许；成功建 `enc-{appt_id}` 就诊（`CHECKED_IN`）。
- 就诊/处方/检验：`start_encounter` 状态先于医生 `Forbidden`；`prescribe` 剂量严格 `int` 且 1..2000 → `InvalidDose`，过敏大小写无关 → `AllergyConflict`，药品存小写；`order_lab` 建 `ORDERED`；`record_lab_result` 严格 `UnknownLab` → `EncounterStateError` → `InvalidLabValue`（含 NaN/Inf/bool）→ 阈值表（`>=1.5×` 危急高、`>` 高、`<low 且 <=0.5×` 危急低、`<low` 低、闭区间正常）→ 危急写 `CRITICAL_LAB` 通知 `"{test_code}:{flag}"`（`ORDER BY notification_id ASC`）。
- 计费/支付/取消/转诊/汇总：`close_encounter` 先全部校验零写入（`UnknownDrugPrice` 不落账单），`total = 5000 + Σ ACTIVE 药价（ORDER BY rx_id ASC）`，`eligible = total * 70 // 100`，`remaining = max(0, 500000 - used)`（`ISSUED`+`PAID` 均计），`patient_cents = total - insurance_cents`，建 `bill-{encounter_id}` 并置 `CLOSED`/`COMPLETED`；`pay_bill` 严格 `int` 精确相等；`cancel_appointment` `slot_at - now >= 86400.0` 免罚 0 否则 2000，均写 `cancellation_fees`，取消后释放医生时段；`refer` 精确科室比较；`patient_summary` 8 键固定口径。
- 事务：所有多表写入包在 `SAVEPOINT emr_write` 中，异常 `ROLLBACK TO SAVEPOINT emr_write` 后重抛（触发器 ABORT 用例验证零残留、移除触发器后同 ID 可重试）。

## 已知范围与限制

- 本任务为离线环境（SQLite 单文件、无网络），不含真实消息队列、缓存或分布式锁；并发写竞争未纳入考核。
- 仅提供 Python 3.12 目标环境（CI 与本地均为 3.12.x）。
- `INSURANCE_CAP_CENTS` 按患者累计（模型不引入年份归档/年度重置），视为单年度账本；如需跨年归档应在业务层扩展。
- 时间戳以调用方传入的 `now` / `slot_at` 为准，不校验单调递增；调用方须保证时间来源可信。
- `refer` 的 `to_dept` 与就诊 `dept` 为精确字符串比较（区分大小写、不裁剪空白），不做科室主数据归一化。
- 模型试做由任务作者同系列模型在隔离目录完成，非第三方盲测；token 数为字符数估算。
