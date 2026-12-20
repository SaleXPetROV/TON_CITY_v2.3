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
| C7 | Zero-level capture/lease не создаёт повторный бонус и не позволяет возвратом сохранить grant. | Tested | 7/7 | пройдено |
| C8 | Referral/partner activation подтверждается real-funded событием и антифрод-проверкой. | Tested | 3/3 | пройдено |
| C9 | P2P сохраняет real/bonus split покупателя по всем каналам. | Tested | 14/14 | пройдено |
| C10 | Season score исключает linked/self trades; counterparty share и review payout действуют. | Tested | 4/4 | пройдено |
| C11 | Minute tick работает по активным business owners, projection и batch. | Tested | 3/3 | пройдено |
| H1 | Tender break — одноразовый CAS state transition; escrow не уходит ниже нуля. | Tested | 2/2 | пройдено |
| H2 | Withdraw и все real spends учитывают escrow/pending holds. | Tested | 3/3 | пройдено |
| H3 | Admin buyout имеет reserve/CAS и одноразовый settlement. | Tested | 0/3 | НЕ ПРОЙДЕНО |
| H4 | Resale plot удалён или защищён CAS; один buyer — один plot. | Tested | 3/3 | пройдено |
| H5 | Minigame seed доверенный; reward caps и device-group anti-abuse включены. | Not started | 4/4 | пройдено |
| H6 | City maker всегда имеет treasury/per-user/resource caps; бюджет и единицы stock корректны. | Tested | 0/4 | НЕ ПРОЙДЕНО |
| H7 | Credit collateral уникален; principal/interest и repayment источник прозрачны; нет микроплатежного обхода overdue. | Tested | 4/4 | пройдено |
| H8 | Partner payout имеет unique period key и ledger. | Tested | 2/2 | пройдено |
| H9 | profit_ton имеет работающий consumer или честно удалён из рецептов/UI. | In progress | 4/4 | пройдено |
| H10 | T3 progression монотонен или каждое исключение обосновано симуляцией. | In progress | 3/3 | пройдено |
| H11 | vr_experience supply/demand сбалансирован; нет искусственного постоянного bottleneck. | In progress | 1/2 | НЕ ПРОЙДЕНО |
| H12 | T3 upgrade materials достижимы в разумном горизонте по full-map simulation. | In progress | 1/1 | пройдено |
| H13 | Reconciliation включает все обязательства, escrow, rewards, bonuses и liabilities. | Tested | 3/3 | пройдено |
| H14 | Есть масштабируемая карта/районы и понятный доступ к экономике для растущей аудитории. | In progress | 2/2 | пройдено |
| H15 | Referral leaderboard работает через индексируемые счётчики/агрегацию, не O(N²). | Not started | 2/2 | пройдено |
| M1 | Referral split не печатает real из City market tax; база расчёта — real-funded amount. | Tested | 3/4 | НЕ ПРОЙДЕНО |
| M2 | Manual deposit credit подтверждается chain tx и 2FA; статусы сверки атомарны. | Tested | 9/9 | пройдено |
| M3 | Admin balance/resource edits — ledgered, atomic, permissioned и audit logged. | Tested | 2/2 | пройдено |
| M4 | City plot sale уникален, атомарен, ledgered; дублирующие покупки невозможны. | Tested | 2/2 | пройдено |
| M5 | Все debits используют условный guard; задолженность оформляется отдельно. | In progress | 4/4 | пройдено |
| M6 | Rental finish/release читает актуальное состояние после CAS. | Tested | 1/1 | пройдено |
| M7 | Один актуальный inventory state распределяет inputs по бизнесам без двойного расхода. | Tested | 2/2 | пройдено |
| M8 | Апгрейд по payback конкурентен покупке нового бизнеса после экономической симуляции. | In progress | 1/3 | НЕ ПРОЙДЕНО |
| M9 | wear_reduction применяется единообразно; repair не затирается фоновым `$set`. | Tested | 3/3 | пройдено |
| M10 | Каждый заявленный sink реально списывает ресурс либо удалён из UI/справочника. | Not started | 3/3 | пройдено |
| M11 | Суммарные production/input/critical multipliers ограничены и объяснены игроку. | In progress | 3/3 | пройдено |
| M12 | Единый источник BUSINESS_LEVELS; API, tick, Willy и справочник совпадают. | Tested | 8/8 | пройдено |
| M13 | Разорван циклический старт chips/repair_kits при сохранении реального спроса. | In progress | 4/4 | пройдено |
| M14 | Admin config version хранится централизованно, кэш синхронизирован, есть rollback. | Tested | 3/3 | пройдено |
| M15 | B2B payout только от фактической выручки/комиссии с cap и anti-self-trade. | In progress | 4/4 | пройдено |
| M16 | Task verify имеет unique completion key и выдаёт reward один раз за период. | Tested | 4/4 | пройдено |
| M17 | Reference prices/payback учитывают реальные валидные сделки и low-liquidity fallback. | Tested | 3/3 | пройдено |
| M18 | City maker выбирает лоты по цене/условиям, масштабирует stock по бюджету и спросу. | In progress | 0/2 | НЕ ПРОЙДЕНО |
| M19 | Публичные APIs пагинированы, имеют DTO whitelist, projection, indexes и cache. | Not started | 3/3 | пройдено |
| L1 | Удалены неиспользуемые/сломанные endpoints или заменены безопасными контрактами. | Code complete | 4/4 | пройдено |
| L2 | Quest/alliance limits атомарны; роспуск альянса не распределяет сверх казны. | Not started | 6/6 | пройдено |
| L3 | Полный ledger включает доходы Города и все финансовые каналы. | In progress | 2/2 | пройдено |
| L4 | Доставка учитывает ёмкость, возраст груза и одинаковые правила порчи. | Not started | 3/3 | пройдено |
| L5 | Авто-подача контракта привязана к конкретным бизнесам и reserved inputs. | Not started | 1/1 | пройдено |
| L6 | Trash collect и admin lot refund защищены от повторного исполнения. | Tested | 2/2 | пройдено |
| L7 | Reward выдаётся с учётом warehouse capacity; overflow виден и не теряется. | Tested | 1/1 | пройдено |
| L8 | Founder Pass liabilities полностью покрыты; выплаты соответствуют опубликованной формуле. | In progress | 3/3 | пройдено |

Упавшие тесты:
- H3: `tests.tz.test_tz_h::test_h3_fifty_parallel_execute_same_request_pays_once`
- H3: `tests.tz.test_tz_h::test_h3_parallel_distinct_requests_never_oversell_or_overpay`
- H3: `tests.tz.test_tz_h::test_h3_insufficient_budget_never_completes`
- H6: `tests.tz.test_tz_h::test_h6_treasury_never_negative_with_any_flags[False]`
- H6: `tests.tz.test_tz_h::test_h6_treasury_never_negative_with_any_flags[True]`
- H6: `tests.tz.test_tz_h::test_h6_parallel_lots_do_not_bypass_per_user_and_device_cap`
- H6: `tests.tz.test_tz_h::test_h6_bonus_purchase_round_trip_creates_no_real`
- H11: `tests.tz.test_tz_h::test_h11_vr_simulated_for_levels_and_activity_shares_and_matches_config`
- M1: `tests.tz.test_tz_m1::test_m1_city_buyback_pays_no_referral`
- M8: `tests.tz.test_tz_m1::test_m8_every_upgrade_step_has_positive_marginal_payback_in_simulation`
- M8: `tests.tz.test_tz_m1::test_m8_upgrade_payback_competitive_with_new_l1_in_simulation`
- M18: `tests.tz.test_tz_ml::test_m18_best_price_first_among_5000_and_treasury_cap`
- M18: `tests.tz.test_tz_ml::test_m18_stock_target_scales_with_demand_and_sellers`

Итого: НЕ ПРОЙДЕНО — 6, пройдено — 47
