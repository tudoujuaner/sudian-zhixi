# 测试记录（自动生成）

- 生成时间：2026-12-24T19:25:40+08:00
- 运行环境：Python 3.14.7 · Windows 11
- 用例总数：116，通过 116，失败 0
- 说明：本文件由 `python tools/run_tests.py` 生成，数字来自真实运行，不是手填。

## 验收测试对照（交接包第 11 章）

| 测试ID | 验收内容 | 用例数 | 结果 |
|---|---|---|---|
| T01 | 单人流程：匿名宿舍创建、P/M 填写、提交、single 视角标记 | 1 | 通过 |
| T02 | 多人加入：随机码、同一 dorm_id、哈希存储、轮换失效、错误码拒绝 | 7 | 通过 |
| T03 | 公共信息核对：确认、异议、保留原值、采纳更正、非创建者禁止编辑 | 3 | 通过 |
| T04 | 个人隐私：他人逐题答案不可读、管理员鉴权、小样本隐藏、跨宿舍隔离 | 5 | 通过 |
| T05 | 成员退出：答案清除、汇总重算、令牌失效、管理员删除 | 2 | 通过 |
| T06 | 缺失值：不知道/不愿回答/不适用/未填写分别存储，不转 0 | 2 | 通过 |
| T07 | 电量：不插补、P22 不参与电量、可核实来源判定、人均日耗计算 | 3 | 通过 |
| T08 | 样本单位：多人填写仍只有一行宿舍样本 | 2 | 通过 |
| T09 | 匹配追溯：规则号、版本、证据组、直接/辅助、触发字段与观察值 | 3 | 通过 |
| T10 | 无证据处理：空答案不产生结果、弱证据只给候选、手动项永不自动匹配 | 3 | 通过 |
| T11 | 聚类稳定性：种子敏感性、Bootstrap ARI、K 比较、样本不足记录 | 3 | 通过 |
| T12 | 数据导出：四类导出可用、匿名 ID、无令牌/填写码泄漏 | 2 | 通过 |

## 其他测试

| 组 | 用例数 | 结果 |
|---|---|---|
| 规格一致性 · 问卷 V2.0 | 8 | 通过 |
| 规格一致性 · 候选池与规则结构 | 8 | 通过 |
| 备份 / 校验 / 回滚 | 2 | 通过 |
| V2.1 · 牛马改名 | 5 | 通过 |
| V2.1 · 必填一致性 | 4 | 通过 |
| V2.1 · 冷宫 / 地下王国 | 4 | 通过 |
| V2.1 · 狼狗羊企鹅区分 | 5 | 通过 |
| V2.1 · 猪圈 / 垃圾堆人工确认 | 3 | 通过 |
| V2.1 · M40 自由文本脱敏 | 5 | 通过 |
| V2.1 · 聚类样本单位 | 3 | 通过 |
| 规则场景 · 牛马 | 3 | 通过 |
| 规则场景 · 狼 | 3 | 通过 |
| 规则场景 · 狗 | 3 | 通过 |
| 规则场景 · 羊 | 3 | 通过 |
| 规则场景 · 企鹅 | 3 | 通过 |
| 规则场景 · 身份仅手动 | 2 | 通过 |
| 规则场景 · 摸鱼大师 | 2 | 通过 |
| 规则场景 · 流浪歌手 | 2 | 通过 |
| 规则场景 · 扫地僧 | 2 | 通过 |
| 规则场景 · 猪圈/垃圾堆人工确认 | 3 | 通过 |
| 规则场景 · 冷宫 | 3 | 通过 |
| 规则场景 · 地下王国 | 2 | 通过 |
| 规则场景 · 地点池 | 2 | 通过 |

## 明细

| 组 | 用例 | 结果 | 耗时(s) |
|---|---|---|---|
| BackupRestoreTest | `test_snapshot_verify_restore)` | ✅ 通过 | 0.356 |
| BackupRestoreTest | `test_tampered_backup_rejected)` | ✅ 通过 | 0.267 |
| ColdPalaceRuleTest | `test_insufficient_single_member)` | ✅ 通过 | 0.144 |
| ColdPalaceRuleTest | `test_negative_active_social_dorm)` | ✅ 通过 | 0.281 |
| ColdPalaceRuleTest | `test_positive)` | ✅ 通过 | 0.274 |
| DirtyPlaceRuleTest | `test_clean_dorm_has_no_dirty_place)` | ✅ 通过 | 0.289 |
| DirtyPlaceRuleTest | `test_manual_confirmation_flow)` | ✅ 通过 | 0.159 |
| DirtyPlaceRuleTest | `test_never_matched_and_requires_confirm)` | ✅ 通过 | 0.302 |
| DogRuleTest | `test_insufficient_help_without_interaction)` | ✅ 通过 | 0.118 |
| DogRuleTest | `test_negative_coordinator)` | ✅ 通过 | 0.13 |
| DogRuleTest | `test_positive)` | ✅ 通过 | 0.122 |
| GoofOffRuleTest | `test_negative_low_activity_only)` | ✅ 通过 | 0.119 |
| GoofOffRuleTest | `test_positive_switch_between_task_and_leisure)` | ✅ 通过 | 0.122 |
| ManualOnlyIdentityTest | `test_all_manual_only_even_with_tempting_evidence)` | ✅ 通过 | 0.121 |
| ManualOnlyIdentityTest | `test_manual_selection_still_possible)` | ✅ 通过 | 0.127 |
| NiumaRuleTest | `test_insufficient_single_dimension)` | ✅ 通过 | 0.116 |
| NiumaRuleTest | `test_negative_short_focus)` | ✅ 通过 | 0.108 |
| NiumaRuleTest | `test_positive)` | ✅ 通过 | 0.123 |
| PenguinRuleTest | `test_insufficient_group_only)` | ✅ 通过 | 0.113 |
| PenguinRuleTest | `test_negative_passive_only)` | ✅ 通过 | 0.113 |
| PenguinRuleTest | `test_positive)` | ✅ 通过 | 0.119 |
| PlaceCatalogTest | `test_imperial_kitchen_auto)` | ✅ 通过 | 0.258 |
| PlaceCatalogTest | `test_names_and_counts)` | ✅ 通过 | 0.068 |
| SheepRuleTest | `test_insufficient_no_group_activity)` | ✅ 通过 | 0.123 |
| SheepRuleTest | `test_negative_active_contributor)` | ✅ 通过 | 0.128 |
| SheepRuleTest | `test_positive)` | ✅ 通过 | 0.118 |
| SingerRuleTest | `test_negative_no_music)` | ✅ 通过 | 0.117 |
| SingerRuleTest | `test_positive_singing)` | ✅ 通过 | 0.12 |
| SweepingMonkRuleTest | `test_negative_desk_tidy_only)` | ✅ 通过 | 0.113 |
| SweepingMonkRuleTest | `test_positive)` | ✅ 通过 | 0.107 |
| UndergroundKingdomTest | `test_manual_options_flagged)` | ✅ 通过 | 0.115 |
| UndergroundKingdomTest | `test_never_auto)` | ✅ 通过 | 0.283 |
| WolfRuleTest | `test_insufficient_coordination_only)` | ✅ 通过 | 0.111 |
| WolfRuleTest | `test_negative_help_only)` | ✅ 通过 | 0.122 |
| WolfRuleTest | `test_positive)` | ✅ 通过 | 0.114 |
| CatalogTest | `test_catalog_is_clean)` | ✅ 通过 | 0.061 |
| CatalogTest | `test_identity_pool)` | ✅ 通过 | 0.067 |
| CatalogTest | `test_manual_only_identities)` | ✅ 通过 | 0.069 |
| CatalogTest | `test_meta_endpoint)` | ✅ 通过 | 0.071 |
| CatalogTest | `test_no_duplicate_rule_ids)` | ✅ 通过 | 0.068 |
| CatalogTest | `test_place_pool)` | ✅ 通过 | 0.07 |
| CatalogTest | `test_rule_structure)` | ✅ 通过 | 0.067 |
| CatalogTest | `test_species_pool_exact)` | ✅ 通过 | 0.071 |
| SurveyDefinitionTest | `test_conditional_logic)` | ✅ 通过 | 0.072 |
| SurveyDefinitionTest | `test_exact_prompts)` | ✅ 通过 | 0.069 |
| SurveyDefinitionTest | `test_field_inventory)` | ✅ 通过 | 0.07 |
| SurveyDefinitionTest | `test_intro_disclosure)` | ✅ 通过 | 0.063 |
| SurveyDefinitionTest | `test_matrix_definitions)` | ✅ 通过 | 0.063 |
| SurveyDefinitionTest | `test_missing_option_codes)` | ✅ 通过 | 0.065 |
| SurveyDefinitionTest | `test_required_and_optional)` | ✅ 通过 | 0.065 |
| SurveyDefinitionTest | `test_survey_json_for_ui)` | ✅ 通过 | 0.067 |
| T01 | `test_single_flow)` | ✅ 通过 | 0.135 |
| T02 | `test_admin_key_attempts_are_rate_limited)` | ✅ 通过 | 0.072 |
| T02 | `test_join_attempts_are_rate_limited_per_client)` | ✅ 通过 | 1.299 |
| T02 | `test_join_code_hashed_not_stored)` | ✅ 通过 | 0.307 |
| T02 | `test_join_code_rotation_invalidates_old)` | ✅ 通过 | 0.361 |
| T02 | `test_join_same_dorm)` | ✅ 通过 | 0.27 |
| T02 | `test_multi_creator_blank_alias_records_a05)` | ✅ 通过 | 0.162 |
| T02 | `test_wrong_code_rejected)` | ✅ 通过 | 0.253 |
| T03 | `test_confirm_and_dispute)` | ✅ 通过 | 0.309 |
| T03 | `test_keep_original)` | ✅ 通过 | 0.218 |
| T03 | `test_non_creator_cannot_edit_public)` | ✅ 通过 | 0.203 |
| T04 | `test_admin_required_for_raw_export)` | ✅ 通过 | 0.212 |
| T04 | `test_member_cannot_read_other_answers)` | ✅ 通过 | 0.27 |
| T04 | `test_member_cannot_touch_other_dorm)` | ✅ 通过 | 0.268 |
| T04 | `test_public_fields_cannot_leak_into_member_answers)` | ✅ 通过 | 0.128 |
| T04 | `test_small_group_masks_details)` | ✅ 通过 | 0.25 |
| T05 | `test_admin_delete_member)` | ✅ 通过 | 0.235 |
| T05 | `test_withdraw)` | ✅ 通过 | 0.353 |
| T06 | `test_distinct_status_codes)` | ✅ 通过 | 0.165 |
| T06 | `test_never_coerced_to_zero)` | ✅ 通过 | 0.12 |
| T07 | `test_estimate_source_not_verifiable)` | ✅ 通过 | 0.125 |
| T07 | `test_no_imputation_and_p22_not_used)` | ✅ 通过 | 0.126 |
| T07 | `test_per_capita_calculation)` | ✅ 通过 | 0.151 |
| T08 | `test_members_do_not_inflate)` | ✅ 通过 | 0.206 |
| T08 | `test_multi_members_one_row)` | ✅ 通过 | 0.6 |
| T09 | `test_manual_selection_marked)` | ✅ 通过 | 0.099 |
| T09 | `test_person_evidence_traceable)` | ✅ 通过 | 0.055 |
| T09 | `test_place_evidence_traceable)` | ✅ 通过 | 0.073 |
| T10 | `test_empty_answers_no_forced_match)` | ✅ 通过 | 0.05 |
| T10 | `test_low_evidence_is_candidate_not_matched)` | ✅ 通过 | 0.072 |
| T10 | `test_manual_only_never_matched)` | ✅ 通过 | 0.061 |
| T11 | `test_dataset_a_requires_verifiable_electricity)` | ✅ 通过 | 0.573 |
| T11 | `test_full_run_records_metrics)` | ✅ 通过 | 0.501 |
| T11 | `test_insufficient_sample_is_recorded)` | ✅ 通过 | 0.06 |
| T12 | `test_all_exports)` | ✅ 通过 | 0.074 |
| T12 | `test_export_requires_admin)` | ✅ 通过 | 0.041 |
| DatasetUnitTest | `test_dataset_a_excludes_missing_electricity_and_b_keeps)` | ✅ 通过 | 0.068 |
| DatasetUnitTest | `test_feature_sets_differ_only_by_electricity)` | ✅ 通过 | 0.037 |
| DatasetUnitTest | `test_multi_member_dorm_one_row_in_both_datasets)` | ✅ 通过 | 0.154 |
| DirtyPlaceConfirmTest | `test_manual_confirmation_marks_manual)` | ✅ 通过 | 0.056 |
| DirtyPlaceConfirmTest | `test_strong_evidence_still_candidate)` | ✅ 通过 | 0.058 |
| DirtyPlaceConfirmTest | `test_without_evidence_no_dirty_place)` | ✅ 通过 | 0.055 |
| FreeTextPrivacyTest | `test_bundle_notes_mention_free_text)` | ✅ 通过 | 0.056 |
| FreeTextPrivacyTest | `test_member_can_still_read_own_text)` | ✅ 通过 | 0.046 |
| FreeTextPrivacyTest | `test_redact_helper_patterns)` | ✅ 通过 | 0.038 |
| FreeTextPrivacyTest | `test_standard_exports_exclude_free_text)` | ✅ 通过 | 0.059 |
| FreeTextPrivacyTest | `test_text_notes_export_is_redacted)` | ✅ 通过 | 0.059 |
| NiumaRenameTest | `test_catalog_has_niuma_not_niu)` | ✅ 通过 | 0.038 |
| NiumaRenameTest | `test_match_result_uses_niuma)` | ✅ 通过 | 0.049 |
| NiumaRenameTest | `test_meta_endpoint_uses_niuma)` | ✅ 通过 | 0.032 |
| NiumaRenameTest | `test_migration_rewrites_legacy_rows)` | ✅ 通过 | 0.037 |
| NiumaRenameTest | `test_rule_renamed_and_features_kept)` | ✅ 通过 | 0.031 |
| RequiredVisibilityTest | `test_member_required_flags_match_spec)` | ✅ 通过 | 0.033 |
| RequiredVisibilityTest | `test_p08_na_keeps_p09_p10_out_of_required)` | ✅ 通过 | 0.037 |
| RequiredVisibilityTest | `test_p09_p10_not_required_without_p08)` | ✅ 通过 | 0.039 |
| RequiredVisibilityTest | `test_p09_p10_required_once_p08_answered)` | ✅ 通过 | 0.038 |
| RestoredPlacesTest | `test_cold_palace_matches_quiet_detached_dorm)` | ✅ 通过 | 0.089 |
| RestoredPlacesTest | `test_cold_palace_needs_two_members)` | ✅ 通过 | 0.052 |
| RestoredPlacesTest | `test_pool_contains_both)` | ✅ 通过 | 0.04 |
| RestoredPlacesTest | `test_underground_kingdom_manual_only)` | ✅ 通过 | 0.056 |
| RoleDistinctionTest | `test_dog_needs_help_not_coordination)` | ✅ 通过 | 0.052 |
| RoleDistinctionTest | `test_penguin_needs_active_contribution)` | ✅ 通过 | 0.057 |
| RoleDistinctionTest | `test_rule_definitions_are_distinct)` | ✅ 通过 | 0.037 |
| RoleDistinctionTest | `test_sheep_is_passive_participation)` | ✅ 通过 | 0.049 |
| RoleDistinctionTest | `test_wolf_needs_coordination)` | ✅ 通过 | 0.053 |

## 复现方式

```
python tools/run_tests.py          # 生成本文件
python -m unittest discover -s tests -t . -v
```

测试全部在临时数据库上运行，不会触碰 `data/sudian.db`。