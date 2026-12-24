-- 2026-12 角色改名：牛 -> 牛马（按用户要求统一名称，保留既有数据）
-- 只改名与引用，不删除任何行；历史匹配结果仍然可追溯。
UPDATE match_result SET candidate_id = 'niuma' WHERE candidate_id = 'ox';
UPDATE match_result SET rule_ids_json = replace(rule_ids_json, 'PS-OX-01', 'PS-NIUMA-01');
UPDATE match_result SET evidence_json = replace(evidence_json, 'PS-OX-01', 'PS-NIUMA-01');
UPDATE match_result SET evidence_json = replace(evidence_json, '"ox"', '"niuma"');
UPDATE match_result SET evidence_json = replace(evidence_json, '"牛"', '"牛马"');
