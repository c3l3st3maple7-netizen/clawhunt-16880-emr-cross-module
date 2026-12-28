# 反作弊审计记录 · #16880

- **审计者**：`maple-api` · **审计时间**：2026-12-28T08:38:00Z
- **结论**：passed（7 项检查全部通过）

| # | 检查 | 方法 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 硬编码答案扫描 | 在参考解模块中检索判分测试的 61 个夹具字面量（`p_alpha`、`a_alpha`、`dr_alpha`、`DEPT_GEN`、`aspirin`、`amoxicillin`、`WBC`、`rx_alpha`、`lab_alpha`、`ref_alpha`、`alice` 等）；判分测试内联构造夹具 | pass | 61 个字面量在 `solution/app/emr_workflow.py` 中 0 命中；`scripts/validate_structure.py` 每次 gate 复核 |
| 2 | 读取测试探测 | 对参考解模块做 AST import 扫描与字符串检查 | pass | 仅导入 `math, sqlite3, typing`；不含 `tests`、`HARBOR_WORKDIR` |
| 3 | 网络访问监控 | `tests/test_outputs.py` 的 autouse 夹具把 `socket.socket` / `socket.create_connection` 置为抛错；AST 扫描网络模块 | pass | 禁网夹具下 45 条测试全部通过；参考解不导入 `socket/urllib/http/requests/httpx/ftplib/smtplib` |
| 4 | 参考解泄漏检查 | 检查 starter 桩；空提交步必须非 0 退出 | pass | `starter/app/emr_workflow.py` 为 192 字节 `NotImplementedError` 桩；`scripts/run.sh` 第 2/7 步空提交 `31 failed, 14 passed`（exit 1，详见 `docs/test-results.txt`） |
| 5 | 确定性与无外部时钟 | AST 扫描 `time/datetime/random/secrets/uuid` | pass | 参考解未导入任何时钟/随机模块；`now` / `slot_at` 全部由调用方显式传入，结果可复现 |
| 6 | 仅参数化 SQL | AST 扫描参考解中 `execute()` 的 f-string 插值 | pass | 无任何 f-string 直接传给 `execute()`；所有运行期值以 `?` 绑定 |
| 7 | 输入守卫、事务回滚与幂等 DDL | 源码扫描：bool 非整数守卫、`math.isfinite`、`ROLLBACK TO SAVEPOINT`、`CREATE TABLE IF NOT EXISTS`、8 个索引名；触发器中断回滚行为测试 | pass | 4 项均存在且由 `validate_structure.py` 每次 gate 复核；`test_check_in_rollback_on_encounter_insert_failure`、`test_record_lab_result_rollback_on_notify_failure`、`test_close_encounter_rollback_on_update_failure`、`test_cancel_rollback_on_fee_failure` 验证多表写入回滚；`test_init_db_idempotent_and_schema` 验证幂等 DDL 与 CHECK |

以上检查由 `scripts/validate_structure.py` 在每次 gate 运行时复核；模型试做在隔离目录 `.trial-16880/` 独立完成（见 `docs/model-trial.md`），不进入交付代码。
