# Проверка приёмки по ТЗ (53 пункта)

Файл создаёт `tools/tz_check.py`, вручную не править.

| ID | Критерий закрытия (ТЗ, раздел 11) | Статус Codex | Тесты | Итог |
|---|---|---|---|---|
| C1 | Отключены старые денежные collect endpoints; проверены логи и затронутые аккаунты. | Tested | 2/2 | пройдено |
| C2 | Удалён старый ресурсный collect/XP endpoint; единственный источник — economic tick. | Tested | 1/1 | пройдено |
| C3 | Добавлен production carry/fixed-point; входы и выпуск атомарны. | Tested | 23/23 | пройдено |
| C4 | Tutorial grant одноразовый; нет snapshot restore всего склада; торговля блокируется в процессе обучения. | Tested | 4/4 | пройдено |
| C5 | Unique promo claim index; atomic max_uses; повторная активация идемпотентна. | Tested | 3/3 | пройдено |
| C6 | Устаревший `/economy/trade` удалён либо переведён на общий атомарный trade service. | Tested | 2/2 | пройдено |
| C7 | Zero-level capture/lease не создаёт повторный бонус и не позволяет возвратом сохранить grant. | Tested | 6/7 | НЕ ПРОЙДЕНО |
| C8 | Referral/partner activation подтверждается real-funded событием и антифрод-проверкой. | Tested | 3/3 | пройдено |
| C9 | P2P сохраняет real/bonus split покупателя по всем каналам. | Tested | 12/14 | НЕ ПРОЙДЕНО |
| C10 | Season score исключает linked/self trades; counterparty share и review payout действуют. | Tested | 4/4 | пройдено |
| C11 | Minute tick работает по активным business owners, projection и batch. | Tested | 3/3 | пройдено |
| H1 | Tender break — одноразовый CAS state transition; escrow не уходит ниже нуля. | Tested | 2/2 | пройдено |
| H2 | Withdraw и все real spends учитывают escrow/pending holds. | Tested | 3/3 | пройдено |
| H3 | Admin buyout имеет reserve/CAS и одноразовый settlement. | Tested | 3/3 | пройдено |
| H4 | Resale plot удалён или защищён CAS; один buyer — один plot. | Tested | 2/3 | НЕ ПРОЙДЕНО |
| H5 | Minigame seed доверенный; reward caps и device-group anti-abuse включены. | Not started | 2/4 | НЕ ПРОЙДЕНО |
| H6 | City maker всегда имеет treasury/per-user/resource caps; бюджет и единицы stock корректны. | Tested | 4/4 | пройдено |
| H7 | Credit collateral уникален; principal/interest и repayment источник прозрачны; нет микроплатежного обхода overdue. | Tested | 4/4 | пройдено |
| H8 | Partner payout имеет unique period key и ledger. | Tested | 2/2 | пройдено |
| H9 | profit_ton имеет работающий consumer или честно удалён из рецептов/UI. | In progress | 3/4 | НЕ ПРОЙДЕНО |
| H10 | T3 progression монотонен или каждое исключение обосновано симуляцией. | In progress | 0/3 | НЕ ПРОЙДЕНО |
| H11 | vr_experience supply/demand сбалансирован; нет искусственного постоянного bottleneck. | In progress | 0/2 | НЕ ПРОЙДЕНО |
| H12 | T3 upgrade materials достижимы в разумном горизонте по full-map simulation. | In progress | 0/1 | НЕ ПРОЙДЕНО |
| H13 | Reconciliation включает все обязательства, escrow, rewards, bonuses и liabilities. | Tested | 2/3 | НЕ ПРОЙДЕНО |
| H14 | Есть масштабируемая карта/районы и понятный доступ к экономике для растущей аудитории. | In progress | 1/2 | НЕ ПРОЙДЕНО |
| H15 | Referral leaderboard работает через индексируемые счётчики/агрегацию, не O(N²). | Not started | 1/2 | НЕ ПРОЙДЕНО |
| M1 | Referral split не печатает real из City market tax; база расчёта — real-funded amount. | Tested | 4/4 | пройдено |
| M2 | Manual deposit credit подтверждается chain tx и 2FA; статусы сверки атомарны. | Tested | 9/9 | пройдено |
| M3 | Admin balance/resource edits — ledgered, atomic, permissioned и audit logged. | Tested | 1/2 | НЕ ПРОЙДЕНО |
| M4 | City plot sale уникален, атомарен, ledgered; дублирующие покупки невозможны. | Tested | 2/2 | пройдено |
| M5 | Все debits используют условный guard; задолженность оформляется отдельно. | In progress | 2/4 | НЕ ПРОЙДЕНО |
| M6 | Rental finish/release читает актуальное состояние после CAS. | Tested | 1/1 | пройдено |
| M7 | Один актуальный inventory state распределяет inputs по бизнесам без двойного расхода. | Tested | 2/2 | пройдено |
| M8 | Апгрейд по payback конкурентен покупке нового бизнеса после экономической симуляции. | In progress | 0/3 | НЕ ПРОЙДЕНО |
| M9 | wear_reduction применяется единообразно; repair не затирается фоновым `$set`. | Tested | 2/3 | НЕ ПРОЙДЕНО |
| M10 | Каждый заявленный sink реально списывает ресурс либо удалён из UI/справочника. | Not started | 0/3 | НЕ ПРОЙДЕНО |
| M11 | Суммарные production/input/critical multipliers ограничены и объяснены игроку. | In progress | 1/3 | НЕ ПРОЙДЕНО |
| M12 | Единый источник BUSINESS_LEVELS; API, tick, Willy и справочник совпадают. | Tested | 7/8 | НЕ ПРОЙДЕНО |
| M13 | Разорван циклический старт chips/repair_kits при сохранении реального спроса. | In progress | 1/4 | НЕ ПРОЙДЕНО |
| M14 | Admin config version хранится централизованно, кэш синхронизирован, есть rollback. | Tested | 2/3 | НЕ ПРОЙДЕНО |
| M15 | B2B payout только от фактической выручки/комиссии с cap и anti-self-trade. | In progress | 2/4 | НЕ ПРОЙДЕНО |
| M16 | Task verify имеет unique completion key и выдаёт reward один раз за период. | Tested | 3/4 | НЕ ПРОЙДЕНО |
| M17 | Reference prices/payback учитывают реальные валидные сделки и low-liquidity fallback. | Tested | 3/3 | пройдено |
| M18 | City maker выбирает лоты по цене/условиям, масштабирует stock по бюджету и спросу. | In progress | 1/2 | НЕ ПРОЙДЕНО |
| M19 | Публичные APIs пагинированы, имеют DTO whitelist, projection, indexes и cache. | Not started | 0/3 | НЕ ПРОЙДЕНО |
| L1 | Удалены неиспользуемые/сломанные endpoints или заменены безопасными контрактами. | Code complete | 4/4 | пройдено |
| L2 | Quest/alliance limits атомарны; роспуск альянса не распределяет сверх казны. | Not started | 4/6 | НЕ ПРОЙДЕНО |
| L3 | Полный ledger включает доходы Города и все финансовые каналы. | In progress | 0/2 | НЕ ПРОЙДЕНО |
| L4 | Доставка учитывает ёмкость, возраст груза и одинаковые правила порчи. | Not started | 1/3 | НЕ ПРОЙДЕНО |
| L5 | Авто-подача контракта привязана к конкретным бизнесам и reserved inputs. | Not started | 0/1 | НЕ ПРОЙДЕНО |
| L6 | Trash collect и admin lot refund защищены от повторного исполнения. | Tested | 2/2 | пройдено |
| L7 | Reward выдаётся с учётом warehouse capacity; overflow виден и не теряется. | Tested | 1/1 | пройдено |
| L8 | Founder Pass liabilities полностью покрыты; выплаты соответствуют опубликованной формуле. | In progress | 1/3 | НЕ ПРОЙДЕНО |

Упавшие тесты:
- C7: `tests.tz.test_tz_c::test_c9_owner_rule_level0_buyer_pays_seller_in_bonus`
- C9: `tests.tz.test_tz_c::test_c9_level0_seller_conversion_keeps_real_ledger_balanced`
- C9: `tests.tz.test_tz_c::test_c9_owner_rule_level0_buyer_pays_seller_in_bonus`
- H4: `tests.tz.test_tz_h::test_h4_losing_buyers_get_409_conflict`
- H5: `tests.tz.test_tz_h::test_h5_seed_not_revealed_to_client_before_finish`
- H5: `tests.tz.test_tz_h::test_h5_device_cluster_shares_daily_chest_budget`
- H9: `tests.tz.test_tz_h::test_h9_cyber_cafe_not_loss_making_under_base_demand`
- H10: `tests.tz.test_tz_h::test_h10_t3_output_strictly_grows_with_level`
- H10: `tests.tz.test_tz_h::test_h10_every_t3_upgrade_adds_value_in_simulation`
- H10: `tests.tz.test_tz_h::test_h10_t3_upgrade_payback_within_product_range`
- H11: `tests.tz.test_tz_h::test_h11_vr_supply_demand_in_target_corridor_on_real_map`
- H11: `tests.tz.test_tz_h::test_h11_vr_simulated_for_levels_and_activity_shares_and_matches_config`
- H12: `tests.tz.test_tz_h::test_h12_t3_upgrade_materials_reduced_below_audited_level`
- H13: `tests.tz.test_tz_h::test_h13_alliance_treasury_counted_as_liability`
- H14: `tests.tz.test_tz_h::test_h14_engaged_players_grow_from_10k_to_50k_on_current_map`
- H15: `tests.tz.test_tz_h::test_h15_leaderboard_query_is_bounded_and_indexed`
- M3: `tests.tz.test_tz_m1::test_m3_admin_resource_endpoint_cannot_overwrite_concurrent_tick`
- M5: `tests.tz.test_tz_m1::test_m5_t3_buff_activation_races_never_go_negative`
- M5: `tests.tz.test_tz_m1::test_m5_warehouse_spoilage_race_with_sale_never_goes_negative`
- M8: `tests.tz.test_tz_m1::test_m8_every_upgrade_step_has_positive_marginal_payback_in_simulation`
- M8: `tests.tz.test_tz_m1::test_m8_upgrade_payback_competitive_with_new_l1_in_simulation`
- M8: `tests.tz.test_tz_m1::test_m8_server_payback_upgrade_vs_new_l1_ideal_tables`
- M9: `tests.tz.test_tz_m1::test_m9_concurrent_repairs_and_tick_keep_invariants`
- M10: `tests.tz.test_tz_m1::test_m10_repair_kits_declared_are_really_spent_or_refused`
- M10: `tests.tz.test_tz_m1::test_m10_published_maintenance_is_really_charged`
- M10: `tests.tz.test_tz_m1::test_m10_published_decay_rate_matches_real_spoilage_rule`
- M11: `tests.tz.test_tz_ml::test_m11_caps_hold_for_strongest_stack_in_default_configuration`
- M11: `tests.tz.test_tz_ml::test_m11_plan_business_records_capped_effects`
- M12: `tests.tz.test_tz_ml::test_m12_published_recipe_reaches_stored_willy_answers`
- M13: `tests.tz.test_tz_ml::test_m13_pair_starts_on_t1_inputs_with_zero_chips_and_kits`
- M13: `tests.tz.test_tz_ml::test_m13_cold_market_has_start_path_without_counterparty`
- M13: `tests.tz.test_tz_ml::test_m13_plan_cycle_starts_repair_shop_on_t1_stock_only`
- M14: `tests.tz.test_tz_ml::test_m12_published_recipe_reaches_stored_willy_answers`
- M15: `tests.tz.test_tz_ml::test_m15_partner_alt_account_creates_no_income`
- M15: `tests.tz.test_tz_ml::test_m15_payout_has_period_cap`
- M16: `tests.tz.test_tz_ml::test_m16_ad_task_approval_pays_once`
- M18: `tests.tz.test_tz_ml::test_m18_stock_target_scales_with_demand_and_sellers`
- M19: `tests.tz.test_tz_ml::test_m19_public_plots_are_paginated`
- M19: `tests.tz.test_tz_ml::test_m19_public_businesses_dto_hides_private_fields`
- M19: `tests.tz.test_tz_ml::test_m19_spoilage_selects_only_non_empty_warehouses_in_batches`
- L2: `tests.tz.test_tz_ml::test_l2_hundred_quest_claims_stay_under_daily_cap`
- L2: `tests.tz.test_tz_ml::test_l2_hundred_alliance_deposits_stay_under_daily_cap`
- L3: `tests.tz.test_tz_ml::test_l3_city_resale_revenue_is_posted_once`
- L3: `tests.tz.test_tz_ml::test_l3_ledger_entries_carry_operation_id_and_are_idempotent`
- L4: `tests.tz.test_tz_ml::test_l4_repeated_unload_is_idempotent`
- L4: `tests.tz.test_tz_ml::test_l4_gate_cargo_ages_by_utc_timestamp`
- L5: `tests.tz.test_tz_ml::test_l5_one_contract_feeds_only_its_businesses`
- L8: `tests.tz.test_tz_ml::test_l8_liabilities_visible_and_reserve_covers_them`
- L8: `tests.tz.test_tz_ml::test_l8_zero_eligible_profit_means_zero_variable_payout`

Итого: НЕ ПРОЙДЕНО — 29, пройдено — 24
