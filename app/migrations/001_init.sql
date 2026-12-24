-- 宿电智析 V2.0 初始结构
-- 约定：所有时间戳为 UTC ISO-8601；所有主键为文本；
-- 原始答案（member_answer / dorm_public_answer）永不被派生值覆盖。

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migration (
    version     TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at  TEXT NOT NULL
);

-- 一间宿舍一条主记录。填写码只存 PBKDF2 哈希，不存明文。
CREATE TABLE IF NOT EXISTS dorm (
    dorm_id             TEXT PRIMARY KEY,
    dorm_alias          TEXT NOT NULL,
    survey_version      TEXT NOT NULL DEFAULT '2.0',
    mode                TEXT NOT NULL CHECK (mode IN ('single', 'multi')),
    status              TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'closed', 'declined', 'revoked')),
    join_code_hash      TEXT,
    join_code_salt      TEXT,
    join_code_created_at TEXT,
    join_code_expires_at TEXT,
    join_code_revoked   INTEGER NOT NULL DEFAULT 0,
    join_code_iterations INTEGER,
    failed_join_attempts INTEGER NOT NULL DEFAULT 0,
    join_locked_until   TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dorm_status ON dorm (status, survey_version);

-- 匿名成员。member_id 为系统生成；anon_code 仅在同一宿舍内可读（M-01）。
CREATE TABLE IF NOT EXISTS member (
    member_id    TEXT PRIMARY KEY,
    dorm_id      TEXT NOT NULL REFERENCES dorm (dorm_id) ON DELETE CASCADE,
    anon_code    TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'submitted', 'withdrawn')),
    is_creator   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    submitted_at TEXT,
    withdrawn_at TEXT,
    UNIQUE (dorm_id, anon_code)
);

CREATE INDEX IF NOT EXISTS idx_member_dorm ON member (dorm_id, status);

-- 个人答案：一条记录一个字段。answer_status 保存缺失原因码。
CREATE TABLE IF NOT EXISTS member_answer (
    member_id     TEXT NOT NULL REFERENCES member (member_id) ON DELETE CASCADE,
    field_id      TEXT NOT NULL,
    value_json    TEXT,
    answer_status TEXT NOT NULL CHECK (answer_status IN (
                      'ANSWERED', 'NA_NOT_APPLICABLE', 'NA_DONT_KNOW',
                      'NA_DECLINE', 'NULL')),
    choice_code   TEXT,
    answered_at   TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (member_id, field_id)
);

CREATE INDEX IF NOT EXISTS idx_member_answer_field ON member_answer (field_id);

-- 宿舍公共答案：每间宿舍每字段一条，带核对状态。
CREATE TABLE IF NOT EXISTS dorm_public_answer (
    dorm_id         TEXT NOT NULL REFERENCES dorm (dorm_id) ON DELETE CASCADE,
    field_id        TEXT NOT NULL,
    value_json      TEXT,
    answer_status   TEXT NOT NULL CHECK (answer_status IN (
                        'ANSWERED', 'NA_NOT_APPLICABLE', 'NA_DONT_KNOW',
                        'NA_DECLINE', 'NULL')),
    choice_code     TEXT,
    source_member_id TEXT,
    verified_status TEXT NOT NULL DEFAULT 'unverified'
                    CHECK (verified_status IN ('unverified', 'confirmed', 'conflicted')),
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (dorm_id, field_id)
);

-- 公共信息异议记录：保留原值 / 异议值 / 提出者 / 处理状态。
CREATE TABLE IF NOT EXISTS public_conflict (
    conflict_id       TEXT PRIMARY KEY,
    dorm_id           TEXT NOT NULL REFERENCES dorm (dorm_id) ON DELETE CASCADE,
    field_id          TEXT NOT NULL,
    original_value_json TEXT,
    original_choice_code TEXT,
    proposed_value_json  TEXT,
    proposed_choice_code TEXT,
    raised_by         TEXT NOT NULL REFERENCES member (member_id) ON DELETE CASCADE,
    status            TEXT NOT NULL DEFAULT 'open'
                      CHECK (status IN ('open', 'resolved_keep_original',
                                        'resolved_accept_proposal', 'dismissed')),
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    resolved_by       TEXT,
    resolution_note   TEXT
);

CREATE INDEX IF NOT EXISTS idx_public_conflict_dorm ON public_conflict (dorm_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_public_conflict_open
    ON public_conflict (dorm_id, field_id, raised_by)
    WHERE status = 'open';

-- 公共字段的确认记录（成员确认某个字段与本人所知一致）。
CREATE TABLE IF NOT EXISTS public_confirmation (
    dorm_id     TEXT NOT NULL REFERENCES dorm (dorm_id) ON DELETE CASCADE,
    field_id    TEXT NOT NULL,
    member_id   TEXT NOT NULL REFERENCES member (member_id) ON DELETE CASCADE,
    decision    TEXT NOT NULL CHECK (decision IN ('confirmed', 'disputed')),
    created_at  TEXT NOT NULL,
    PRIMARY KEY (dorm_id, field_id, member_id)
);

-- 宿舍层派生特征：记录公式、来源字段、方法、版本与计算时间。
CREATE TABLE IF NOT EXISTS derived_dorm_feature (
    dorm_id      TEXT NOT NULL REFERENCES dorm (dorm_id) ON DELETE CASCADE,
    feature_id   TEXT NOT NULL,
    value_num    REAL,
    value_json   TEXT,
    method       TEXT NOT NULL,
    formula      TEXT NOT NULL,
    source_fields TEXT NOT NULL,
    version      TEXT NOT NULL,
    n_valid      INTEGER NOT NULL,
    computed_at  TEXT NOT NULL,
    PRIMARY KEY (dorm_id, feature_id)
);

-- 匹配结果：人物（member）与地点（dorm）均可追溯。
CREATE TABLE IF NOT EXISTS match_result (
    match_id      TEXT PRIMARY KEY,
    subject_id    TEXT NOT NULL,
    subject_type  TEXT NOT NULL CHECK (subject_type IN ('member', 'dorm')),
    candidate_id  TEXT NOT NULL,
    candidate_kind TEXT NOT NULL CHECK (candidate_kind IN ('species', 'identity', 'place')),
    score         REAL NOT NULL DEFAULT 0,
    evidence_json TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN (
                      'matched', 'candidate', 'manual_only', 'insufficient_evidence')),
    rule_ids_json TEXT NOT NULL,
    rule_version  TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'auto'
                  CHECK (source IN ('auto', 'manual')),
    selected      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_match_subject ON match_result (subject_id, subject_type);
CREATE UNIQUE INDEX IF NOT EXISTS uq_match_candidate
    ON match_result (subject_id, subject_type, candidate_kind, candidate_id);
CREATE INDEX IF NOT EXISTS idx_match_selected
    ON match_result (subject_id, subject_type, candidate_kind, selected);

-- 聚类实验记录：每次运行一条，含数据集、特征集、K、种子、指标与稳定性。
CREATE TABLE IF NOT EXISTS cluster_run (
    run_id           TEXT PRIMARY KEY,
    dataset_name     TEXT NOT NULL CHECK (dataset_name IN ('A', 'B')),
    dataset_version  TEXT NOT NULL,
    feature_set_json TEXT NOT NULL,
    scaler           TEXT NOT NULL,
    k                INTEGER NOT NULL DEFAULT 0,
    seed             INTEGER,
    n_samples        INTEGER NOT NULL DEFAULT 0,
    n_features       INTEGER NOT NULL DEFAULT 0,
    metrics_json     TEXT NOT NULL,
    stability_json   TEXT,
    status           TEXT NOT NULL CHECK (status IN (
                        'pending', 'completed', 'failed', 'insufficient_sample')),
    notes            TEXT,
    created_at       TEXT NOT NULL,
    finished_at      TEXT
);

-- 每次运行的宿舍分配结果。
CREATE TABLE IF NOT EXISTS cluster_assignment (
    run_id  TEXT NOT NULL REFERENCES cluster_run (run_id) ON DELETE CASCADE,
    dorm_id TEXT NOT NULL,
    label   INTEGER NOT NULL,
    PRIMARY KEY (run_id, dorm_id)
);

-- 参与聚类的样本快照（含剔除原因），保证可追溯且不插补。
CREATE TABLE IF NOT EXISTS cluster_sample (
    run_id        TEXT NOT NULL REFERENCES cluster_run (run_id) ON DELETE CASCADE,
    dorm_id       TEXT NOT NULL,
    included      INTEGER NOT NULL,
    exclusion_reason TEXT,
    values_json   TEXT,
    PRIMARY KEY (run_id, dorm_id)
);

-- 审计日志：不含填写码明文与个人答案明文。
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    actor_kind  TEXT NOT NULL CHECK (actor_kind IN ('member', 'admin', 'system')),
    actor_id    TEXT,
    action      TEXT NOT NULL,
    subject     TEXT,
    detail_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log (at);

-- 旧字段 -> V2.0 字段映射表。无法核对的映射标记 not_mappable。
CREATE TABLE IF NOT EXISTS legacy_field_map (
    legacy_field_id    TEXT PRIMARY KEY,
    legacy_prompt      TEXT NOT NULL,
    legacy_source      TEXT NOT NULL,
    v2_field_id        TEXT,
    mapping_status     TEXT NOT NULL
                       CHECK (mapping_status IN ('direct', 'partial', 'not_mappable')),
    note               TEXT,
    version            TEXT NOT NULL,
    recorded_at        TEXT NOT NULL
);

-- 问卷版本登记：旧版数据结构保留可追溯，新版使用独立版本号。
CREATE TABLE IF NOT EXISTS survey_version (
    survey_version TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('active', 'legacy', 'archived')),
    notes          TEXT,
    recorded_at    TEXT NOT NULL
);

-- 旧问卷原始数据暂存区：逐字段保留原值与原始列名，永不改写。
-- V2.0 数据只写入 member_answer / dorm_public_answer，与旧数据物理隔离。
CREATE TABLE IF NOT EXISTS legacy_import (
    import_id      TEXT PRIMARY KEY,
    source_file    TEXT NOT NULL,
    survey_version TEXT NOT NULL,
    file_sha256    TEXT NOT NULL,
    n_rows         INTEGER NOT NULL DEFAULT 0,
    n_fields       INTEGER NOT NULL DEFAULT 0,
    imported_at    TEXT NOT NULL,
    imported_by    TEXT,
    notes          TEXT
);

CREATE TABLE IF NOT EXISTS legacy_answer (
    import_id  TEXT NOT NULL REFERENCES legacy_import (import_id) ON DELETE CASCADE,
    row_ref    TEXT NOT NULL,
    field_id   TEXT NOT NULL,
    raw_value  TEXT,
    PRIMARY KEY (import_id, row_ref, field_id)
);

CREATE INDEX IF NOT EXISTS idx_legacy_answer_field ON legacy_answer (field_id);

