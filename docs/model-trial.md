# 模型试做记录 · #16880

- **目的**：交付前验证 `instruction.md` 足以让模型从零实现任务并通过判分（AC5）。
- **试做模型**：`claude`（任务作者同系列模型；在隔离目录 `.trial-16880/` 中仅依据 `instruction.md` 与 `starter/` 桩重新实现，不参考 `solution/` 代码）。
- **试做时间**：2026-12-28T08:36:00Z（UTC）。
- **环境**：Python 3.12.16 · sqlite3 3.46.1 · 无网络（pytest 夹具禁用 socket）。
- **输入**：`instruction.md`（25,014 字符）+ `starter/app/*`（192 字符）；估算 `tokens_in = ceil(chars/4) = 6302`。
- **产出**：`.trial-16880/app/emr_workflow.py`（622 行，22,510 字符）；估算 `tokens_out = ceil(chars/4) = 5628`。
- **判分（全量）**：`HARBOR_WORKDIR=.trial-16880 python3 -m pytest tests/test_outputs.py` → **`45 passed`**（exit 0，pytest 0.23s / 实测 0.52s）。
- **结论**：`instruction.md` 中逐字列出的 10 个数值常量、25 个状态/标志/前缀常量、24 个异常及基类、10 张表 DDL 列序与 CHECK、
  8 个索引、校验通则、14 个公共函数签名与默认值、逐函数判定顺序（先到先抛）、危急值阈值表与等号边界、`ref_low == 0` 退化规则、
  通知 `payload` 格式、计费/向下取整/累计上限公式、取消 86400 秒边界、精确支付、汇总 8 键口径与 SAVEPOINT 回滚规则
  足以复现全部判分行为；无需查看参考解。
- **对抗性 QA 暴露的题面缺口（已在试做前修复）**：初版题面仅 32 行概述，未列常量取值、异常层次、表结构、判定顺序、
  阈值等号边界、通知格式、回滚与 `UnknownLab` —— 见 `docs/PROVENANCE.md`（20 项）。
- **局限**：不是第三方盲测模型；token 为字符数估算（未接真实分词器）。
