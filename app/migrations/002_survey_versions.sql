-- 问卷版本登记：V2.0 为当前正式版本，旧版仅作历史保留。
INSERT OR REPLACE INTO survey_version (survey_version, label, status, notes, recorded_at)
VALUES
 ('2.0', '正式问卷 V2.0', 'active',
  '题干、选项、必填、矩阵与编码对应《DSH 完整实施交接包 V2.0》第 2 章；数据写入 member_answer / dorm_public_answer。',
  datetime('now')),
 ('1.x', '旧版问卷（历史）', 'legacy',
  '旧字段与原值须原样保留；只有核对过旧问卷原题与数据字典后才允许写入 legacy_field_map，无法确认的映射记为 not_mappable。不得凭题意摘要伪造原题。',
  datetime('now'));
