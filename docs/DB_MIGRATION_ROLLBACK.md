# 数据库迁移、备份与回滚

## 1. 当前结构（schema_version = 003）

| 表 | 作用 | 关键约束 |
|---|---|---|
| `survey_version` | 问卷版本登记 | `2.0=active`，`1.x=legacy` |
| `dorm` | 一间宿舍一条主记录 | 填写码只存 PBKDF2 哈希 + 盐，含过期/撤销/失败计数 |
| `member` | 匿名成员 | 令牌只存 SHA-256；`withdrawn` 后令牌作废 |
| `member_answer` | 个人原始答案（每字段一行） | `answer_status` 五值：ANSWERED / NA_NOT_APPLICABLE / NA_DONT_KNOW / NA_DECLINE / NULL |
| `dorm_public_answer` | 宿舍公共答案 | `verified_status`：unverified / confirmed / conflicted |
| `public_conflict` | 公共信息异议 | 保留原值、异议值、提出者、状态、处理人；open 唯一 |
| `public_confirmation` | 成员逐字段确认 | 每成员每字段一条 |
| `derived_dorm_feature` | 宿舍派生特征 | 记录 method / formula / source_fields / version / n_valid / computed_at |
| `match_result` | 人物与地点匹配 | `rule_ids_json` + `evidence_json` + `rule_version` + `source` + `selected` |
| `cluster_run` | 聚类实验记录 | dataset、feature_set、scaler、k、seed、metrics、stability、status |
| `cluster_assignment` | 每次运行的宿舍分配 | 仅 completed 时有行 |
| `cluster_sample` | 参与/剔除样本快照 | 含剔除原因，证明未插补 |
| `audit_log` | 审计 | 不含填写码与答案明文 |
| `legacy_import` / `legacy_answer` | 旧问卷原始数据暂存 | 原字段名、原值，逐行逐字段，只读保留 |
| `legacy_field_map` | 旧→V2.0 字段映射 | direct / partial / **not_mappable** |

迁移文件：`app/migrations/001_init.sql`、`002_survey_versions.sql`、`003_rename_niuma.sql`（角色改名，只改已有匹配行的名称与规则 id，不删行）。
迁移在事务外按文件顺序执行并写入 `schema_migration`，可重复运行（幂等）。

## 2. 备份结构

每次 `snapshot()` 生成一个目录：

```
backups/20261201T113232Z_initial-baseline/
├─ sudian.db        sqlite3 backup API 生成的一致性快照
├─ schema.sql       当时的完整 DDL
└─ manifest.json    时间、来源路径、sha256、integrity_check、schema 版本、逐表行数、恢复提示
```

* 创建后立即计算 sha256 并执行 `PRAGMA integrity_check`；两者都写入 manifest。
* `verify()` 重新计算哈希并再跑一次完整性检查，**不通过就拒绝恢复**。

## 3. 常用命令

```bash
python -m app.migrate status                 # 已应用/待应用迁移、表清单、integrity_check
python -m app.migrate backup --label manual  # 手动一致性备份
python -m app.migrate up                     # 应用迁移（自动先 pre-migrate 备份）
python -m app.migrate up --no-backup         # 明确跳过备份（不推荐）
python -m app.migrate backups                # 列出全部备份
python -m app.migrate verify <目录>           # 校验某个备份
python -m app.restore <目录> --force          # 回滚到某个备份
python -m app.restore --latest --force       # 回滚到最新备份
```

## 4. 回滚步骤（含先停服）

1. 停止服务（关闭占用数据库的进程，确保无活动连接）。
2. `python -m app.migrate verify backups/<目标目录>`，确认 `ok: true`。
3. `python -m app.restore backups/<目标目录> --force`。
   * 工具会先对**当前库**再做一次 `pre-restore` 备份，避免回滚本身变成不可逆操作。
   * 若仍有进程占用 `-wal/-shm`，结果里的 `skipped_side_files` 会列出未删除的旁文件。
4. `python -m app.migrate status`，确认 schema 版本与 `integrity_check: ok`。
5. 启动服务，抽查：宿舍数、成员数、公共答案、图鉴结果数量与回滚前一致。

## 5. 回滚演练（真实执行记录）

| 步骤 | 结果 |
|---|---|
| 建立 `initial-baseline` 快照 | `ok:true`，sha256 匹配，17 张表行数已记录 |
| 迁移 002/003 前自动快照 `pre-migrate` | 成功，迁移后 `applied=["001","002","003"]`，`integrity ok` |
| 交付基线快照 `delivery-baseline` | 成功，schema `001+002`（V2.0 基线，业务表 0 行） |
| 自动化用例 `test_snapshot_verify_restore` | 破坏数据 → 恢复 → 成员数/答案数回到快照值，通过 |
| 自动化用例 `test_tampered_backup_rejected` | 篡改 1 字节 → `verify.ok=false` → `restore` 抛错拒绝，通过 |

> 演练在临时库与正式库各做了一次；正式库的交付基线备份位于
> `backups/20261201T113827Z_delivery-baseline`（完整干净状态，可直接作为回滚锚点）。

## 6. 迁移规范（后续版本）

* 只增不改：新版本号新增 `0NN_*.sql`，不修改已发布的迁移文件。
* 任何破坏性变更（删列/改名）必须先写数据搬运脚本 + 备份 + 回滚方案。
* 问卷题目只允许在新 `survey_version` 下新增，`survey_version=2.0` 的题干与编码冻结。
* 迁移后必须跑 `python tools/run_tests.py`，测试会以全新库重放全部迁移。
