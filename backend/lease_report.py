"""Reports for a free (level-0) business lease — owner's rules (20 Dec 2026):

* at the end of the lease: what the player did (shifts started, produced, sold, buyers, the share of the output sold,
  the bonus earned after expenses) and what the same result would have been with the business as their own (level 1);
* during the lease, at 22:00 МСК on lease days 1 and 2: the lease vs. ownership card with the bonus earned so far.

A level-0 business produces like a level-1 one, so «owning it» means the same money on the REAL balance: the
comparison always counts the earned bonus as real money. Every number is the player's own (business counters,
market trades, the lease income), never a demo figure.

The report is one localized document (`blocks` + `actions`): the app draws it in the notification centre, Telegram
gets the same text; the buttons open the map, the «For sale» list or «My businesses».
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from core.dtutils import to_aware
from core.timeutil import MSK

logger = logging.getLogger(__name__)

EVENING_HOUR_MSK = 22
EVENING_REPORTS = 2           # lease days 1 and 2
EVENING_MIN_AGE_H = 6         # a lease taken at 21:30 gets its first card the next evening

LANGS = ("en", "ru", "es", "zh", "fr", "de", "ja", "ko", "id")

# label → texts in LANGS order
_T: Dict[str, tuple] = {
    "final_title": ("🏆 Your first business venture is complete!", "🏆 Ваша первая предпринимательская деятельность завершена!",
                    "🏆 ¡Tu primera actividad empresarial ha terminado!", "🏆 您的第一次创业经营已完成！",
                    "🏆 Votre première activité d’entrepreneur est terminée !", "🏆 Ihre erste unternehmerische Tätigkeit ist abgeschlossen!",
                    "🏆 初めての事業経営が完了しました！", "🏆 첫 사업 운영이 끝났습니다!", "🏆 Kegiatan usaha pertama Anda selesai!"),
    "final_intro": ("You ran {biz} for the whole lease — {days} days.", "Вы управляли предприятием {biz} весь срок аренды — {days} дн.",
                    "Dirigiste {biz} durante todo el alquiler: {days} días.", "您在整个租期内经营了 {biz}——{days} 天。",
                    "Vous avez dirigé {biz} pendant toute la location — {days} jours.", "Sie haben {biz} die ganze Mietzeit geführt — {days} Tage.",
                    "{biz} をリース期間中ずっと運営しました（{days}日間）。", "{biz}을(를) 임대 기간 내내 운영했습니다 — {days}일.",
                    "Anda menjalankan {biz} selama masa sewa — {days} hari."),
    "achievements": ("Your achievements", "Ваши достижения", "Tus logros", "您的成就", "Vos résultats", "Ihre Ergebnisse",
                     "あなたの実績", "나의 성과", "Pencapaian Anda"),
    "metric": ("Metric", "Показатель", "Indicador", "指标", "Indicateur", "Kennzahl", "指標", "지표", "Indikator"),
    "result": ("Result", "Результат", "Resultado", "结果", "Résultat", "Ergebnis", "結果", "결과", "Hasil"),
    "shifts": ("Shifts started", "Запущено смен", "Turnos iniciados", "已启动班次", "Postes lancés", "Gestartete Schichten",
               "開始したシフト", "시작한 교대", "Shift dimulai"),
    "of": ("{a} of {b}", "{a} из {b}", "{a} de {b}", "{a} / {b}", "{a} sur {b}", "{a} von {b}", "{a} / {b}", "{a} / {b}", "{a} dari {b}"),
    "produced": ("Resources produced", "Произведено ресурсов", "Recursos producidos", "生产的资源", "Ressources produites",
                 "Produzierte Ressourcen", "生産した資源", "생산한 자원", "Sumber daya diproduksi"),
    "sold": ("Resources sold", "Продано ресурсов", "Recursos vendidos", "售出的资源", "Ressources vendues", "Verkaufte Ressourcen",
             "販売した資源", "판매한 자원", "Sumber daya terjual"),
    "buyers": ("Unique buyers", "Уникальных покупателей", "Compradores únicos", "独立买家", "Acheteurs uniques", "Einzelne Käufer",
               "ユニーク購入者", "고유 구매자", "Pembeli unik"),
    "sell_pct": ("Share of output sold", "Реализовано продукции", "Producción vendida", "产品售出比例", "Production vendue",
                 "Verkaufter Anteil", "販売できた割合", "판매된 생산량", "Produksi terjual"),
    "earned": ("Bonus earned after expenses", "Заработано бонусных средств после расходов", "Bonificación ganada tras gastos",
               "扣除支出后赚取的奖励", "Bonus gagné après dépenses", "Bonus nach Ausgaben verdient", "経費差引後のボーナス収益",
               "비용 차감 후 번 보너스", "Bonus diperoleh setelah biaya"),
    "cmp_title": ("💎 What would owning the business have changed?", "💎 Что изменилось бы при владении бизнесом?",
                  "💎 ¿Qué habría cambiado siendo dueño del negocio?", "💎 如果拥有这家企业会有什么不同？",
                  "💎 Qu’est-ce qui aurait changé en étant propriétaire ?", "💎 Was hätte sich als Eigentümer geändert?",
                  "💎 ビジネスを所有していたら何が変わった？", "💎 사업을 소유했다면 무엇이 달라졌을까요?",
                  "💎 Apa bedanya jika Anda memiliki bisnis ini?"),
    "col_l0": ("Lease L0", "Аренда L0", "Alquiler L0", "租赁 L0", "Location L0", "Miete L0", "リース L0", "임대 L0", "Sewa L0"),
    "col_l1": ("Owner L1", "Владение L1", "Propiedad L1", "拥有 L1", "Propriété L1", "Eigentum L1", "所有 L1", "소유 L1", "Milik L1"),
    "productivity": ("Productivity", "Производительность", "Productividad", "生产效率", "Productivité", "Produktivität",
                     "生産性", "생산성", "Produktivitas"),
    "net": ("Result after expenses", "Результат после расходов", "Resultado tras gastos", "扣除支出后的结果", "Résultat après dépenses",
            "Ergebnis nach Ausgaben", "経費差引後の結果", "비용 차감 후 결과", "Hasil setelah biaya"),
    "real_bal": ("Real balance", "Реальный баланс", "Saldo real", "真实余额", "Solde réel", "Echtes Guthaben", "リアル残高",
                 "실제 잔액", "Saldo nyata"),
    "bonus_bal": ("Bonus balance", "Бонусный баланс", "Saldo de bonificación", "奖励余额", "Solde bonus", "Bonusguthaben",
                  "ボーナス残高", "보너스 잔액", "Saldo bonus"),
    "pot_title": ("Your potential result for this lease", "Ваш потенциальный результат за этот срок",
                  "Tu resultado potencial en este periodo", "您在这段时间的潜在收益", "Votre résultat potentiel sur cette période",
                  "Ihr mögliches Ergebnis für diesen Zeitraum", "この期間に得られたはずの結果", "이 기간의 예상 결과",
                  "Potensi hasil Anda selama periode ini"),
    "pot_real": ("{city} real $CITY", "{city} реальных $CITY", "{city} $CITY reales", "{city} 真实 $CITY", "{city} $CITY réels",
                 "{city} echte $CITY", "{city} リアル $CITY", "{city} 실제 $CITY", "{city} $CITY nyata"),
    "pot_note": ("With the same market conditions and activity.", "При сохранении тех же рыночных условий и активности.",
                 "Con las mismas condiciones de mercado y actividad.", "在相同的市场条件和活跃度下。",
                 "Dans les mêmes conditions de marché et d’activité.", "Bei gleichen Marktbedingungen und gleicher Aktivität.",
                 "同じ市場条件と活動量の場合。", "같은 시장 상황과 활동을 유지할 때.", "Dengan kondisi pasar dan aktivitas yang sama."),
    "gets_title": ("Buying a business gives you:", "Приобретая бизнес, вы получите:", "Al comprar un negocio obtienes:",
                   "购买企业后您将获得：", "En achetant une entreprise, vous obtenez :", "Mit dem Kauf eines Unternehmens erhalten Sie:",
                   "ビジネスを購入すると：", "사업을 구매하면 얻는 것:", "Dengan membeli bisnis, Anda mendapat:"),
    "get1": ("Permanent ownership of the business.", "Постоянное владение предприятием.", "Propiedad permanente del negocio.",
             "永久拥有企业。", "La propriété permanente de l’entreprise.", "Dauerhaftes Eigentum am Unternehmen.",
             "ビジネスの永久所有。", "사업의 영구 소유.", "Kepemilikan bisnis secara permanen."),
    "get2": ("Level-1 productivity.", "Производительность первого уровня.", "Productividad de nivel 1.", "1 级生产效率。",
             "La productivité du niveau 1.", "Produktivität der Stufe 1.", "レベル1の生産性。", "레벨 1 생산성.", "Produktivitas level 1."),
    "get3": ("Revenue you can withdraw.", "Возможность получать выводимую выручку.", "Ingresos que puedes retirar.",
             "可提现的收入。", "Des revenus que vous pouvez retirer.", "Auszahlbare Einnahmen.", "出金できる売上。",
             "출금 가능한 수익.", "Pendapatan yang bisa ditarik."),
    "get4": ("Further upgrades.", "Возможность дальнейшей прокачки.", "Mejoras posteriores.", "后续升级。",
             "Des améliorations ultérieures.", "Weitere Upgrades.", "さらなるレベルアップ。", "추가 업그레이드.", "Peningkatan lebih lanjut."),
    "get5": ("A starter kit of inputs for the first shift.", "Стартовый комплект ресурсов на первую смену.",
             "Un kit inicial de recursos para el primer turno.", "首个班次的初始资源包。", "Un kit de ressources pour le premier poste.",
             "Ein Startpaket Ressourcen für die erste Schicht.", "最初のシフト用のスターター資源。", "첫 교대용 시작 자원.",
             "Paket awal sumber daya untuk shift pertama."),
    "get6": ("The right to sell the business to another player.", "Возможность продать предприятие другому игроку.",
             "Poder vender el negocio a otro jugador.", "可将企业出售给其他玩家。", "La possibilité de vendre l’entreprise à un autre joueur.",
             "Das Recht, das Unternehmen an andere Spieler zu verkaufen.", "他のプレイヤーへのビジネス売却。",
             "다른 플레이어에게 사업을 판매할 수 있음.", "Bisa menjual bisnis ke pemain lain."),
    "clawback": ("The bonus earned during the lease was taken back with the business: {city} $CITY.",
                 "Бонус, заработанный за время аренды, списан вместе с бизнесом: {city} $CITY.",
                 "La bonificación ganada durante el alquiler se retiró con el negocio: {city} $CITY.",
                 "租期内赚取的奖励已随企业一起收回：{city} $CITY。",
                 "Le bonus gagné pendant la location a été retiré avec l’entreprise : {city} $CITY.",
                 "Der während der Miete verdiente Bonus wurde mit dem Unternehmen eingezogen: {city} $CITY.",
                 "リース中に得たボーナスはビジネスとともに回収されました：{city} $CITY。",
                 "임대 기간에 번 보너스가 사업과 함께 회수되었습니다: {city} $CITY.",
                 "Bonus yang diperoleh selama sewa ditarik bersama bisnis: {city} $CITY."),
    "cleared": ("Your lots were taken off the market and the resources left on the warehouse were written off with the lease.",
                "Ваши лоты сняты с торговли, а ресурсы со склада списаны вместе с арендой.",
                "Tus lotes se retiraron del mercado y los recursos del almacén se dieron de baja con el alquiler.",
                "您的挂单已从市场撤下，仓库中的资源随租约一起注销。",
                "Vos lots ont été retirés du marché et les ressources de l’entrepôt radiées avec la location.",
                "Ihre Angebote wurden vom Markt genommen und die Ressourcen im Lager mit der Miete abgeschrieben.",
                "出品は取引から取り下げられ、倉庫の資源はリースとともに抹消されました。",
                "등록한 매물은 거래에서 내려졌고 창고의 자원은 임대와 함께 소멸되었습니다.",
                "Lot Anda ditarik dari pasar dan sumber daya di gudang dihapus bersama sewa."),
    "btn_buy": ("Buy {biz} — {price} $CITY", "Приобрести {biz} — {price} $CITY", "Comprar {biz} — {price} $CITY",
                "购买 {biz} — {price} $CITY", "Acheter {biz} — {price} $CITY", "{biz} kaufen — {price} $CITY",
                "{biz} を購入 — {price} $CITY", "{biz} 구매 — {price} $CITY", "Beli {biz} — {price} $CITY"),
    "btn_other": ("Choose another business", "Выбрать другое предприятие", "Elegir otro negocio", "选择其他企业",
                  "Choisir une autre entreprise", "Anderes Unternehmen wählen", "別のビジネスを選ぶ", "다른 사업 선택",
                  "Pilih bisnis lain"),
    "btn_map": ("Back to the map", "Вернуться на карту", "Volver al mapa", "返回地图", "Retour à la carte", "Zurück zur Karte",
                "マップに戻る", "지도로 돌아가기", "Kembali ke peta"),
    "ev_title": ("📊 Lease vs. ownership: your income", "📊 Сравнение доходов во время аренды", "📊 Alquiler o propiedad: tus ingresos",
                 "📊 租赁期间的收入对比", "📊 Location ou propriété : vos revenus", "📊 Miete oder Eigentum: Ihre Einnahmen",
                 "📊 リース中の収入比較", "📊 임대 중 수입 비교", "📊 Perbandingan pendapatan selama sewa"),
    "status": ("Status: lease · level 0", "Статус: Аренда · Уровень 0", "Estado: alquiler · nivel 0", "状态：租赁 · 0 级",
               "Statut : location · niveau 0", "Status: Miete · Stufe 0", "状態：リース · レベル0", "상태: 임대 · 레벨 0",
               "Status: sewa · level 0"),
    "left": ("Time left: {left}", "Осталось времени: {left}", "Tiempo restante: {left}", "剩余时间：{left}", "Temps restant : {left}",
             "Verbleibende Zeit: {left}", "残り時間：{left}", "남은 시간: {left}", "Sisa waktu: {left}"),
    "col_l0e": ("L0 — lease", "L0 — Аренда", "L0 — alquiler", "L0 — 租赁", "L0 — location", "L0 — Miete", "L0 — リース",
                "L0 — 임대", "L0 — sewa"),
    "col_l1e": ("L1 — owner", "L1 — Владение", "L1 — propiedad", "L1 — 拥有", "L1 — propriété", "L1 — Eigentum", "L1 — 所有",
                "L1 — 소유", "L1 — milik"),
    "per_shift": ("Output per shift", "Выпуск продукции за смену", "Producción por turno", "每班产量", "Production par poste",
                  "Ausstoß pro Schicht", "1シフトの生産量", "교대당 생산량", "Produksi per shift"),
    "real_money": ("Real money income", "Получение реальных средств", "Ingresos en dinero real", "获得真实资金",
                   "Revenus en argent réel", "Einnahmen in echtem Geld", "リアルマネーの収入", "실제 자금 수령",
                   "Pendapatan uang nyata"),
    "upgrades": ("Upgrades", "Возможность прокачки", "Mejoras", "可升级", "Améliorations", "Upgrades", "レベルアップ",
                 "업그레이드", "Peningkatan"),
    "resale": ("Resale of the business", "Возможность перепродажи бизнеса", "Reventa del negocio", "转售企业",
               "Revente de l’entreprise", "Weiterverkauf des Unternehmens", "ビジネスの転売", "사업 재판매", "Menjual kembali bisnis"),
    "term": ("Ownership term", "Срок владения", "Plazo de propiedad", "拥有期限", "Durée de possession", "Besitzdauer",
             "所有期間", "소유 기간", "Masa kepemilikan"),
    "term_l0": ("{hours} h", "{hours} ч", "{hours} h", "{hours} 小时", "{hours} h", "{hours} Std.", "{hours}時間", "{hours}시간",
                "{hours} jam"),
    "term_l1": ("Forever", "Бессрочно", "Indefinido", "永久", "Illimitée", "Unbefristet", "無期限", "무기한", "Selamanya"),
    "ev_earned": ("💰 During the lease you earned {city} bonus $CITY.", "💰 За время аренды вы заработали {city} бонусных $CITY.",
                  "💰 Durante el alquiler ganaste {city} $CITY de bonificación.", "💰 租赁期间您赚取了 {city} 奖励 $CITY。",
                  "💰 Pendant la location, vous avez gagné {city} $CITY bonus.", "💰 Während der Miete haben Sie {city} Bonus-$CITY verdient.",
                  "💰 リース中に {city} ボーナス $CITY を稼ぎました。", "💰 임대 기간에 보너스 {city} $CITY를 벌었습니다.",
                  "💰 Selama sewa Anda memperoleh {city} $CITY bonus."),
    "ev_l1": ("Owning a level-1 business, the same work would have brought {city} $CITY on your REAL balance.",
              "При владении бизнесом первого уровня ваш результат за этот период составил бы {city} $CITY — на реальном балансе.",
              "Con un negocio propio de nivel 1, el mismo trabajo habría dado {city} $CITY en tu saldo REAL.",
              "如果拥有 1 级企业，同样的经营会让您的真实余额获得 {city} $CITY。",
              "Avec une entreprise de niveau 1 à vous, le même travail aurait rapporté {city} $CITY sur votre solde RÉEL.",
              "Mit einem eigenen Unternehmen der Stufe 1 hätte dieselbe Arbeit {city} $CITY auf Ihr ECHTES Guthaben gebracht.",
              "レベル1のビジネスを所有していれば、同じ働きで {city} $CITY がリアル残高に入っていました。",
              "레벨 1 사업을 소유했다면 같은 운영으로 실제 잔액에 {city} $CITY가 들어왔을 것입니다.",
              "Dengan bisnis level 1 milik sendiri, kerja yang sama menghasilkan {city} $CITY di saldo NYATA Anda."),
    "per_day": ("Productivity: {n} units/day", "Производительность: {n} ед./сутки", "Productividad: {n} uds/día", "生产效率：{n} 单位/天",
                "Productivité : {n} unités/jour", "Produktivität: {n} Einheiten/Tag", "生産性：{n} 単位/日", "생산성: {n} 단위/일",
                "Produktivitas: {n} unit/hari"),
    "btn_upgrade": ("Upgrade to Lv. 1 for {price} $CITY", "Прокачать на ур. 1 за {price} $CITY", "Mejorar al nv. 1 por {price} $CITY",
                    "以 {price} $CITY 升到 1 级", "Passer au niv. 1 pour {price} $CITY", "Auf Stufe 1 für {price} $CITY",
                    "{price} $CITY でレベル1にアップ", "{price} $CITY로 레벨 1 업그레이드", "Naikkan ke lv. 1 seharga {price} $CITY"),
}


def tr(key: str, lang: str, **v: Any) -> str:
    row = _T[key]
    try:
        text = row[LANGS.index(lang)]
    except ValueError:
        text = row[0]
    for k, val in v.items():
        text = text.replace("{" + k + "}", str(val))
    return text


def _num(x: float) -> str:
    """1 234 / 18,33 style without trailing zeros (the app's $CITY format)."""
    x = round(float(x or 0), 2)
    s = f"{x:,.2f}".replace(",", " ").rstrip("0").rstrip(".")
    return s.replace(".", ",") if s else "0"


async def collect(db, biz: Dict[str, Any], user: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """The player's real numbers for this lease (up to `now`)."""
    import business_config as bc
    from core.business_rules import SHIFT_DURATION_HOURS
    from zero_lease import ZERO_LEASE_DAYS
    bt = biz.get("business_type")
    cfg = bc.BUSINESSES.get(bc.BUSINESS_KEY_MAP.get(bt, bt)) or bc.BUSINESSES.get(bt) or {}
    produces = cfg.get("produces") or ""
    inputs = list(bc.get_consumption_breakdown(bt, 1) or {})
    start = to_aware(biz.get("built_at")) or (now - timedelta(days=ZERO_LEASE_DAYS))
    end = min(now, to_aware(biz.get("expires_at")) or now)
    lease_h = ZERO_LEASE_DAYS * 24
    from zero_business import user_identifiers
    from zero_lease import zero_upgrade_cost_ton
    ids = list(user_identifiers(user))
    window = {"$gte": start.isoformat(), "$lte": end.isoformat()}
    # sales of the business's own product; expenses = the inputs the player bought for it
    sold_units, buyers, bought_city = 0.0, set(), 0.0
    async for t in db.market_trades.find({"seller_id": {"$in": ids}, "resource": produces, "ts": window},
                                         {"_id": 0, "units": 1, "buyer_id": 1}):
        sold_units += float(t.get("units") or 0)
        if t.get("buyer_id"):
            buyers.add(t["buyer_id"])
    async for t in db.market_trades.find({"buyer_id": {"$in": ids}, "resource": {"$in": inputs}, "ts": window},
                                         {"_id": 0, "total_city": 1}):
        bought_city += float(t.get("total_city") or 0)
    produced = float((biz.get("produced_total") or {}).get(produces) or 0)
    income_city = float(biz.get("lease_income_total") or 0) * 1000
    net_city = max(0.0, income_city - bought_city)
    per_shift = bc.get_production(bt, 1) * SHIFT_DURATION_HOURS / 24
    return {
        "business_type": bt, "produces": produces,
        "lease_days": ZERO_LEASE_DAYS, "lease_hours": lease_h,
        "hours_left": max(0.0, ((to_aware(biz.get("expires_at")) or now) - now).total_seconds() / 3600),
        "shifts": int(biz.get("shifts_started") or 0), "shifts_max": int(lease_h // SHIFT_DURATION_HOURS),
        "produced": round(produced, 2), "sold": round(sold_units, 2), "buyers": len(buyers),
        "sell_pct": min(100, round(100 * sold_units / produced)) if produced > 0 else None,
        "income_city": round(income_city, 2), "spent_city": round(bought_city, 2), "net_city": round(net_city, 2),
        "per_shift": round(per_shift, 2), "per_day": round(bc.get_production(bt, 1), 2),
        "price_city": round(zero_upgrade_cost_ton(biz) * 1000, 2),     # the price the lease warnings name
    }


def final_doc(biz: Dict[str, Any], d: Dict[str, Any], lang: str, taken_ton: float = 0.0,
              cleared: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The end-of-lease report (owner's mock-up 1 + 2)."""
    from zero_lease import _biz_name
    name = _biz_name(biz, lang)
    net = _num(d["net_city"])
    blocks: List[Dict[str, Any]] = [
        {"p": tr("final_intro", lang, biz=name, days=d["lease_days"])},
        {"h": tr("achievements", lang)},
        {"table": {"head": [tr("metric", lang), tr("result", lang)], "rows": [
            [tr("shifts", lang), tr("of", lang, a=d["shifts"], b=d["shifts_max"])],
            [tr("produced", lang), _num(d["produced"])],
            [tr("sold", lang), _num(d["sold"])],
            [tr("buyers", lang), str(d["buyers"])],
            [tr("sell_pct", lang), "—" if d["sell_pct"] is None else f"{d['sell_pct']}%"],
            [tr("earned", lang), f"{net} $CITY"],
        ]}},
        {"h": tr("cmp_title", lang)},
        {"table": {"head": [tr("metric", lang), tr("col_l0", lang), tr("col_l1", lang)], "rows": [
            [tr("productivity", lang), "100%", "100%"],
            [tr("net", lang), net, net],
            [tr("real_bal", lang), "0", net],
            [tr("bonus_bal", lang), net, "0"],
        ]}},
        {"h": tr("pot_title", lang)},
        {"big": tr("pot_real", lang, city=net)},
        {"p": tr("pot_note", lang)},
        {"p": tr("gets_title", lang)},
        {"list": [tr(f"get{i}", lang) for i in range(1, 7)]},
    ]
    if taken_ton:
        blocks.append({"note": tr("clawback", lang, city=_num(taken_ton * 1000))})
    if cleared and any(cleared.get(k) for k in ("lots", "orders", "contracts", "resources")):
        blocks.append({"note": tr("cleared", lang)})
    buy = [{"label": tr("btn_buy", lang, biz=name, price=_num(d["price_city"])), "path": "/ton-island?sale=1",
            "start": "go-sale", "intent": "primary"}] if d["price_city"] else []
    actions = buy + [{"label": tr("btn_other", lang), "path": "/ton-island?sale=1", "start": "go-sale"},
                     {"label": tr("btn_map", lang), "path": "/ton-island", "start": "go-map"}]
    return {"kind": "zero_lease_report", "phase": "final", "title": tr("final_title", lang), "blocks": blocks,
            "actions": actions}


def _kv(text: str, **extra: Any) -> Dict[str, Any]:
    """«Label: value» as a block whose label is bold."""
    label, colon, value = re.match(r"([^:：]+)([:：])\s*(.*)", text, re.S).groups()
    return {"kv": [label + colon, value], **extra}


def evening_doc(biz: Dict[str, Any], d: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """The in-lease card (owner's mock-up 3)."""
    from core.notif_i18n import fmt_hours_left, resource_label
    from zero_lease import _biz_name
    name = _biz_name(biz, lang)
    icon = biz.get("icon") or ""
    res = resource_label(d["produces"], lang, icon=False) if d["produces"] else ""
    net = _num(d["net_city"])
    yes, no = "✅", "❌"
    blocks = [
        {"h": f"{icon} {name}{' — ' + res if res else ''}".strip(), "gap": True},
        _kv(tr("status", lang)),
        _kv(tr("left", lang, left=fmt_hours_left(d["hours_left"], lang))),
        _kv(tr("per_day", lang, n=_num(d["per_day"])), bullet=True),
        # in Telegram the numbers go one under another (`split`), ❌ / ✅ stay on one line
        {"table": {"split": [0, 4], "head": [tr("metric", lang), tr("col_l0e", lang), tr("col_l1e", lang)], "rows": [
            [tr("per_shift", lang), _num(d["per_shift"]), _num(d["per_shift"])],
            [tr("real_money", lang), no, yes],
            [tr("upgrades", lang), no, yes],
            [tr("resale", lang), no, yes],
            [tr("term", lang), tr("term_l0", lang, hours=d["lease_hours"]), tr("term_l1", lang)],
        ]}},
        {"quote": tr("ev_earned", lang, city=net) + "\n" + tr("ev_l1", lang, city=net)},
    ]
    actions = [{"label": tr("btn_upgrade", lang, price=_num(d["price_city"])), "path": "/my-businesses?upgrade=1",
                "start": "go-upgrade", "intent": "primary"}] if d["price_city"] else []
    return {"kind": "zero_lease_report", "phase": "evening", "title": tr("ev_title", lang), "blocks": blocks,
            "actions": actions}


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def plain_text(doc: Dict[str, Any], html: bool = False) -> str:
    """The same report as text: Telegram (HTML) and the in-app fallback for old clients."""
    b = (lambda s: f"<b>{_esc(s)}</b>") if html else (lambda s: s)
    e = _esc if html else (lambda s: s)
    out: List[str] = []
    for blk in doc.get("blocks") or []:
        if "h" in blk:
            out.append("\n" + b(blk["h"]) + ("\n" if blk.get("gap") else ""))
        elif "kv" in blk:
            label, value = blk["kv"]
            out.append(f"{'• ' if blk.get('bullet') else ''}{b(label)}{'' if label.endswith('：') else ' '}{e(value)}")
        elif "p" in blk:
            out.append(e(blk["p"]))
        elif "big" in blk:
            out.append(b(blk["big"]))
        elif "note" in blk or "quote" in blk:
            out.append("\n" + e(blk.get("note") or blk.get("quote")))
        elif "list" in blk:
            out.extend("• " + e(x) for x in blk["list"])
        elif "table" in blk:
            head, split = blk["table"]["head"], blk["table"].get("split")
            for i, row in enumerate(blk["table"]["rows"]):
                if split is not None and i in split:
                    out.append(f"• {e(row[0])}:\n   - {e(head[1])} {e(row[1])}\n   - {e(head[2])} {e(row[2])}")
                elif split is not None:
                    out.append(f"• {e(row[0])}: {e(head[1])} {e(row[1])} · {e(head[2])} {e(row[2])}")
                elif len(row) == 2:
                    out.append(f"• {e(row[0])}: {b(row[1])}")
                else:
                    out.append(f"• {e(row[0])}: {e(head[1])} {b(row[1])} · {e(head[2])} {b(row[2])}")
    return "\n".join(out).strip()


async def _markup(db, doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Telegram buttons: each opens the Mini App inside Telegram on the action's page (core/miniapp_links.py PAGES)."""
    if not doc.get("actions"):
        return None
    from core.miniapp_links import miniapp_url
    return {"inline_keyboard": [[{"text": a["label"], "url": await miniapp_url(db, start=a["start"])}]
                                for a in doc["actions"]]}


async def send(db, user: Dict[str, Any], doc: Dict[str, Any]) -> None:
    from core.notify import notify_user
    await notify_user(
        db, user, title=doc["title"], message=plain_text(doc), telegram_message=plain_text(doc, html=True),
        type_key="zero_lease_report", priority="high", payload=doc, reply_markup=await _markup(db, doc),
        pretranslated=True)


def evening_day(biz: Dict[str, Any], now: datetime) -> Optional[str]:
    """The МСК day whose 22:00 card is due now for this lease, or None (once a day, 2 in all, not in the first hours
    of the lease and not after it)."""
    local = now.astimezone(MSK)
    if local.hour != EVENING_HOUR_MSK:
        return None
    start, end = to_aware(biz.get("built_at")), to_aware(biz.get("expires_at"))
    if not start or not end or now >= end or (now - start) < timedelta(hours=EVENING_MIN_AGE_H):
        return None
    sent = list(biz.get("lease_evening_days") or [])
    day = local.date().isoformat()
    if day in sent or len(sent) >= EVENING_REPORTS:
        return None
    return day


async def send_evening(db, biz: Dict[str, Any], user: Dict[str, Any], now: datetime) -> bool:
    """One 22:00 card, claimed by a guarded update first so two workers never send it twice."""
    from core.notif_i18n import user_lang
    day = evening_day(biz, now)
    if not day:
        return False
    got = await db.businesses.update_one(
        {"id": biz["id"], "lease_evening_days": {"$ne": day},
         f"lease_evening_days.{EVENING_REPORTS - 1}": {"$exists": False}},
        {"$push": {"lease_evening_days": day}})
    if not got.modified_count:
        return False
    await send(db, user, evening_doc(biz, await collect(db, biz, user, now), user_lang(user)))
    return True
