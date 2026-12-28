# 里程碑拆解与依赖图 · #16880

## 依赖图（Mermaid）

```mermaid
graph TD
  M1["M1 环境与表结构骨架<br/>check_env.py + validate_structure.py"]
  M2["M2 患者、药品价与挂号/签到状态机<br/>constants / init_db / guards / register_patient / set_drug_price / book_appointment / check_in"]
  M3["M3 就诊、处方过敏校验与检验危急值<br/>start_encounter / prescribe / order_lab / record_lab_result"]
  M4["M4 诊毕计费、医保限额、支付、取消与转诊汇总<br/>close_encounter / insurance_cap / pay_bill / cancel_appointment / refer / patient_summary"]
  M5["M5 跨模块状态闭合、文件连接隔离与端到端<br/>state_machine / isolation_file / end_to_end"]
  M6["M6 判分测试、变异、审计与文档<br/>sh scripts/run.sh"]
  M1 --> M2
  M2 --> M3
  M3 --> M4
  M3 --> M5
  M4 --> M5
  M3 --> M6
  M4 --> M6
  M5 --> M6
```

## 里程碑与检查点

| 里程碑 | 依赖 | 检查点 | 检查命令 | 估算（分钟） |
|---|---|---|---|---|
| M1 环境与表结构骨架 | — | Python ≥ 3.12、SQLite ≥ 3.35、关键文件齐全；`validate_structure.py` 通过；`init_db` 幂等建 10 表 + 8 索引且列序与 CHECK 一致 | `python3 environment/check_env.py && python3 scripts/validate_structure.py` | 90 |
| M2 患者、药品价与挂号/签到状态机 | M1 | 常量与 24 异常层次；`bool`/`NaN`/`Inf`/空串守卫；`register_patient` 过敏规范化与 `DuplicatePatient`；`set_drug_price` UPSERT；`book_appointment` 冲突（占号/释放）与 `InvalidSlot`；`check_in` 1800 等号边界、`NO_SHOW` 持久化、回滚 | `python3 -m pytest tests/test_outputs.py -k 'constants or init_db or guards or register_patient or set_drug_price or book_appointment or check_in' -q` | 90 |
| M3 就诊、处方过敏校验与检验危急值 | M2 | `start_encounter` 状态先于医生 `Forbidden`；`prescribe` 剂量 1..2000 与大小写无关 `AllergyConflict`；`order_lab`；`record_lab_result` 1.5 倍/0.5 倍等号边界、`ref_low=0` 退化、`UnknownLab`、`CRITICAL_LAB` 通知与回滚 | `python3 -m pytest tests/test_outputs.py -k 'start_encounter or prescribe or order_lab or record_lab_result' -q` | 120 |
| M4 诊毕计费、医保限额、支付、取消与转诊汇总 | M3 | `close_encounter` 无 ACTIVE 处方拒绝、`UnknownDrugPrice` 零写入、70% 向下取整、500000 累计上限、回滚；`pay_bill` 精确整数与状态；cancel 86400 等号边界与 0/2000 费用；refer 精确科室；`patient_summary` 8 键口径 | `python3 -m pytest tests/test_outputs.py -k 'close_encounter or insurance_cap or pay_bill or cancel_appointment or cancel_rollback or refer_rules or patient_summary or price_change' -q` | 120 |
| M5 跨模块状态闭合、文件连接隔离与端到端 | M3, M4 | `CLOSED` 就诊与 `PAID` 账单不可再操作；同一 SQLite 文件双连接跨模块可见性；全流程（挂号→签到→开方→检验→转诊→计费→支付→汇总）一致 | `python3 -m pytest tests/test_outputs.py -k 'state_machine or isolation_file or end_to_end' -q` | 90 |
| M6 判分测试、变异、审计与文档 | M3, M4, M5 | 空提交失败、参考解全量通过、全部变异被杀、ruff/mypy 0、模型试做与反作弊审计 completed/passed、遥测 6/6 | `sh scripts/run.sh` | 150 |

依赖边（8 条）：M1→M2, M2→M3, M3→M4, M3→M5, M4→M5, M3→M6, M4→M6, M5→M6（与 `milestones.json` 的 `edges` 一致）。

## 遥测记录

`scripts/run_milestones.py` 按拓扑序回放每个里程碑的检查命令，并写出 `docs/run-telemetry.jsonl`；
每行包含 `milestone_id, timestamp, started_at, finished_at, wait_ms, tokens_in, tokens_out, agent_turns`
（另附 `check`, `exit_code`, `duration_ms`, `mode`）。回放为确定性 shell / pytest 工作，不调用 LLM，
因此 token 与 turn 计数为 0；`wait_ms` 记录检查前的外部等待（回放无等待，为 0）；
`started_at` / `finished_at` / `timestamp` 为真实 UTC 时间戳，`duration_ms` 为实测耗时。
