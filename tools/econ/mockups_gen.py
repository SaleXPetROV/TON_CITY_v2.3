"""Static mockups of the planned screens (investments + resources) in the app's style.
Writes tools/econ/mockups_html/*.html; screenshots (headless Chrome, 2x) are in docs/mockups/invest_resources/."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "mockups_html")
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
os.makedirs(OUT, exist_ok=True)
BO_CSS = open(os.path.join(ROOT, "frontend/src/components/blackout/blackout.css")).read()

HEAD = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Unbounded:wght@500;700;800&family=Rajdhani:wght@500;600;700&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
<script src="https://cdn.tailwindcss.com/3.4.16"></script>
<script>tailwind.config={theme:{extend:{colors:{void:'#030304',panel:'#0A0A0C','panel-hl':'#141416',cyan:'#00F0FF',amber:'#FFD600',ok:'#00FF94',err:'#FF0055',muted:'#888888',purple:'#a855f7'},
fontFamily:{u:['Unbounded','sans-serif'],r:['Rajdhani','sans-serif'],m:['JetBrains Mono','monospace']}}}}</script>
<style>
body{margin:0;background:#030304;color:#EDEDED;font-family:Rajdhani,sans-serif;font-weight:500;-webkit-font-smoothing:antialiased}
.cap{background:#111827;border-bottom:1px solid #FFD60055;padding:10px 14px;font:600 13px Rajdhani,'Segoe UI',Roboto,sans-serif;color:#cbd5e1}
.cap b{font:700 12px Unbounded;color:#FFD600;margin-right:6px}
.cap .leg{display:block;margin-top:3px;font-size:11.5px;color:#94a3b8}
.cap .leg i{font-style:normal;padding:0 5px;border-radius:4px;font-weight:700}
.phone{width:390px;margin:0 auto;background:radial-gradient(120% 40% at 50% 0%,rgba(0,240,255,.06),transparent 60%),#030304;padding:12px 16px 14px;box-sizing:border-box}
.card{background:rgba(10,10,12,.92);border:1px solid rgba(255,255,255,.10);border-radius:16px}
.h1{font:800 20px/1.1 Unbounded;text-transform:uppercase;letter-spacing:-.01em}
.h2{font:700 15px/1.2 Unbounded}
.num{font-family:'JetBrains Mono',monospace}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border-radius:12px;font:700 14px Rajdhani,'Segoe UI',Roboto,sans-serif;padding:10px 12px}
.new{outline:2px dashed #FFD600;outline-offset:3px;position:relative}
.new::after{content:'НОВОЕ';position:absolute;top:-11px;right:10px;background:#FFD600;color:#000;font:700 9px Unbounded;padding:2px 6px;border-radius:6px;z-index:5}
.chg{outline:2px dashed #00F0FF;outline-offset:3px;position:relative}
.chg::after{content:'ИЗМЕНЕНО';position:absolute;top:-11px;right:10px;background:#00F0FF;color:#000;font:700 9px Unbounded;padding:2px 6px;border-radius:6px;z-index:5}
.bar{height:6px;border-radius:99px;background:rgba(255,255,255,.08);overflow:hidden}.bar>div{height:100%;border-radius:99px}
.nav{margin-top:14px;display:grid;grid-template-columns:repeat(5,1fr);background:rgba(15,15,20,.95);border:1px solid rgba(255,255,255,.1);border-radius:20px;padding:8px 4px}
.nav div{display:flex;flex-direction:column;align-items:center;gap:3px;font:700 9.5px Rajdhani,'Segoe UI',Roboto,sans-serif;color:#888}
.nav div span{font-size:17px;filter:grayscale(1)}
.nav div.on{color:#00F0FF}.nav div.on span{filter:none}
.sheet{background:#0d0d12;border:1px solid rgba(255,255,255,.12);border-radius:22px 22px 16px 16px;padding:16px}
.dim{background:rgba(0,0,0,.55)}
.chip{display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border-radius:999px;border:1px solid rgba(255,255,255,.12);font:700 12px Rajdhani,'Segoe UI',Roboto,sans-serif;color:#cbd5e1}
.chip.on{background:#FFD600;color:#000;border-color:#FFD600}
.inp{background:#141416;border:1px solid rgba(255,255,255,.12);border-radius:12px;padding:9px 12px;font:700 16px 'JetBrains Mono'}
.row{display:flex;justify-content:space-between;gap:8px}
.lbl{font-size:12px;color:#888}
.tg{background:#17212b;border-radius:14px;padding:10px 12px;font:500 14px/1.4 -apple-system,Segoe UI,Roboto,sans-serif;color:#e7edf3}
.tg .btns{display:grid;gap:6px;margin-top:8px}.tg .btns div{background:#2b5278;border-radius:8px;text-align:center;padding:7px;font-weight:600;font-size:13px}
.adm{width:1240px;margin:0 auto;background:#030304;padding:20px;box-sizing:border-box;font-family:Rajdhani,'Segoe UI',Roboto,sans-serif}
table{border-collapse:collapse;width:100%}td,th{padding:7px 8px;border-top:1px solid rgba(255,255,255,.07);text-align:left;font-size:13px}th{color:#888;font-weight:600}
</style></head><body>"""
END = "</body></html>"

LEG = ('<span class="leg"><i style="background:#FFD600;color:#000">жёлтая рамка</i> — новое · '
       '<i style="background:#00F0FF;color:#000">голубая</i> — изменено · остальное как сейчас</span>')


def cap(n, title):
    return f'<div class="cap"><b>{n}</b>{title}{LEG}</div>'


def nav(on):
    items = [("🗺️", "Карта"), ("📦", "Ресурсы"), ("🏢", "Бизнесы"), ("⚖️", "Торговля"), ("💬", "Общение")]
    return '<div class="nav">' + "".join(
        f'<div class="{"on" if l == on else ""}"><span>{i}</span>{l}</div>' for i, l in items) + "</div>"


def page(name, n, title, body, width="phone"):
    html = HEAD + (f'<div style="width:390px;margin:0 auto">{cap(n, title)}<div class="phone">{body}</div></div>'
                   if width == "phone" else f'<div style="width:1240px;margin:0 auto">{cap(n, title)}<div class="adm">{body}</div></div>') + END
    open(os.path.join(OUT, name + ".html"), "w").write(html)


TOPBAR = """<div class="flex gap-2 mb-3">
 <div class="card flex-1 p-2.5 flex items-center gap-2"><div class="w-9 h-9 rounded-full bg-gradient-to-br from-cyan-400 to-blue-600 grid place-items-center font-u text-sm">T</div>
 <div><div class="font-bold text-[15px]">@testuser</div><div class="text-[11px] text-muted">🛡 Без альянса</div></div></div>
 <div class="card w-[110px] p-2.5 bg-gradient-to-br from-indigo-900/70 to-purple-900/60 font-u text-[11px] flex items-center">City Pass</div></div>
<div class="card px-3 py-2 mb-3 flex justify-between items-center"><span class="num font-bold">45,102 <span class="text-amber text-[12px]">$CITY</span></span><span>👛</span></div>"""

# ───────────────────────── 1. business screen (owner) ─────────────────────────
page("01_business", "Макет 1", "«Бизнесы» → экран бизнеса владельца (бизнес построен на вклады)", TOPBAR + """
<div class="flex items-center justify-between"><div class="card w-14 h-14 grid place-items-center text-[9px] font-u text-cyan border-cyan/40">🎯<br>ЗАДАНИЯ</div>
<div class="h1 text-center text-[19px]">Солнечная<br>станция</div><div class="card w-14 h-14 grid place-items-center text-[9px] font-u text-amber border-amber/40">🏪<br>МАРКЕТ</div></div>
<div class="text-center text-[96px] leading-none my-5">☀️</div>
<div class="text-center mb-3"><span class="px-3 py-1 rounded-lg bg-emerald-900/50 text-emerald-300 text-[13px] font-bold">Активен</span></div>
<div class="card new p-3 mb-3 border-amber/40 bg-amber-500/5">
 <div class="row items-center"><div class="font-bold text-[14px]">💼 Вкладчики: 4</div><div class="text-[12px] text-amber font-bold">Подробнее ›</div></div>
 <div class="text-[12.5px] text-slate-300 mt-1">Каждый день в 00:10: <b class="num">34,3</b> выплаты + <b class="num">35,4</b> в копилку = <b class="num text-amber">69,7 $CITY</b></div>
 <div class="row text-[11.5px] text-muted mt-2"><span>Копилка возврата</span><span class="num">1 062 / 3 185 · ещё 60 дн.</span></div>
 <div class="bar mt-1"><div style="width:33%;background:linear-gradient(90deg,#ff9f1c,#FFD600)"></div></div>
</div>
<div class="card p-3 mb-3"><div class="row font-bold"><span>🔧 Прочность:</span><span class="num">100.0%</span></div><div class="bar mt-2" style="height:8px"><div style="width:100%;background:#00F0FF"></div></div></div>
<div class="card p-3 mb-3 text-center font-u text-[13px]">📦 СКЛАД: <span class="num">119/500</span></div>
<div class="grid grid-cols-2 gap-2 mb-3"><div class="card p-3 text-center text-emerald-300 font-bold">⚡ +4.58/ч</div><div class="card p-3 text-center text-cyan font-bold">🍏 −26/сут</div></div>
<div class="grid grid-cols-[72px_1fr_72px] gap-2"><div class="card p-2 text-center text-[9px] font-u text-indigo-300">🔧<br>РЕМОНТ</div>
<div class="card p-2 text-center bg-emerald-950/60 border-emerald-500/30"><div class="text-[10px] font-u text-emerald-300">СМЕНА ИДЁТ</div><div class="num text-emerald-300 text-[18px]">07:59:29</div></div>
<div class="card p-2 text-center text-[9px] font-u text-amber border-amber/40">⬆️<br>АПГРЕЙД</div></div>
""" + nav("Бизнесы"))

# ───────────────────────── 2. upgrade sheet ─────────────────────────
page("02_upgrade_sheet", "Макет 2", "«Апгрейд» → окно улучшения: появляется второй путь — собрать вклады", """
<div class="dim -mx-4 -mt-3 px-4 pt-24 pb-2">
<div class="sheet">
 <div class="w-10 h-1 rounded bg-white/20 mx-auto mb-3"></div>
 <div class="h2">Апгрейд до уровня 2</div><div class="text-[12px] text-muted">Солнечная станция · 1 эшелон</div>
 <div class="card p-3 mt-3 grid grid-cols-2 gap-2 text-[13px]">
  <div><div class="lbl">Стоимость</div><div class="num font-bold">2 380 $CITY</div><div class="num font-bold">+ 1 🔮 Нейро-ядро</div></div>
  <div><div class="lbl">Прибыль в день</div><div class="num font-bold">165 → 232</div><div class="text-emerald-300 font-bold">+68 в день</div></div>
 </div>
 <div class="btn w-full mt-3 bg-amber text-black">⬆️ Улучшить за свои · 2 380 $CITY</div>
 <div class="card new p-3 mt-4 border-amber/30">
  <div class="font-bold text-[14px]">Не хватает $CITY? Соберите вклады</div>
  <div class="text-[12.5px] text-slate-300 mt-1 leading-snug">Игроки оплатят до <b>2 380 $CITY</b> улучшения. Вы делитесь с ними частью прибавки и возвращаете вклад через выбранный срок.</div>
  <div class="btn w-full mt-2 border border-amber/50 text-amber">💼 Собрать вклады на апгрейд</div>
 </div>
</div></div>""")

# ───────────────────────── 3. map lot sheet ─────────────────────────
page("03_map_lot", "Макет 3", "«Карта» → свободный участок: постройка вскладчину", """
<div class="-mx-4 -mt-3 h-[300px] relative overflow-hidden" style="background:linear-gradient(160deg,#06263a,#04111f 60%,#030304)">
 <div class="absolute inset-0 opacity-40" style="background-image:linear-gradient(#0ff2 1px,transparent 1px),linear-gradient(90deg,#0ff2 1px,transparent 1px);background-size:34px 34px;transform:perspective(500px) rotateX(55deg) translateY(-40px) scale(1.6)"></div>
 <div class="absolute left-[150px] top-[130px] w-[70px] h-[46px] border-2 border-amber rounded-md bg-amber/20 grid place-items-center text-2xl">☀️</div>
 <div class="absolute left-4 top-4 card px-3 py-1.5 text-[12px]">🗺️ Центральное ядро</div>
</div>
<div class="sheet -mt-8 relative">
 <div class="w-10 h-1 rounded bg-white/20 mx-auto mb-3"></div>
 <div class="row items-start"><div><div class="h2">Участок A-17</div><div class="text-[12px] text-muted">☀️ Солнечная станция · 1 эшелон · Центральное ядро</div></div><div class="num font-bold text-amber">6 500</div></div>
 <div class="grid grid-cols-3 gap-2 mt-3 text-center text-[12px]"><div class="card p-2"><div class="lbl">Прибыль/день</div><div class="num font-bold">165</div></div><div class="card p-2"><div class="lbl">Окупаемость</div><div class="num font-bold">~39 дн.</div></div><div class="card p-2"><div class="lbl">Производит</div><div class="font-bold">⚡ Энергия</div></div></div>
 <div class="btn w-full mt-3 bg-cyan text-black">Купить за 6 500 $CITY</div>
 <div class="card new p-3 mt-4 border-amber/30">
  <div class="font-bold text-[14px]">💼 Построить вскладчину</div>
  <div class="text-[12.5px] text-slate-300 mt-1">Игроки оплатят до <b>49 %</b> цены (до 3 185 $CITY), остальное — вы. Участок бронируется на время сбора (бронь 1 % — 65 $CITY, не возвращается).</div>
  <div class="btn w-full mt-2 border border-amber/50 text-amber">Собрать вклады на постройку</div>
 </div>
</div>""" + nav("Карта"))

# ───────────────────────── 4. owner wizard ─────────────────────────
page("04_owner_wizard", "Макет 4", "Мастер сбора (владелец): сумма, срок возврата, доля прибыли, проверка безопасности", """
<div class="row items-center mb-3"><div class="text-xl">‹</div><div class="h2">Сбор вкладов</div><div class="w-4"></div></div>
<div class="card new p-3">
 <div class="text-[12px] text-muted">Улучшение · Солнечная станция ур. 1 → 2</div>
 <div class="row mt-1 text-[13px]"><span>Стоимость улучшения</span><b class="num">2 380 $CITY + 1 🔮</b></div>
 <div class="row text-[13px]"><span>Прибавка прибыли</span><b class="num text-emerald-300">+68 в день</b></div>

 <div class="mt-4 lbl">Сколько собрать (до 2 380 — $CITY-часть; нейро-ядро ваше)</div>
 <div class="inp mt-1 row"><span>2 380</span><span class="text-muted text-[13px]">$CITY</span></div>
 <div class="bar mt-2"><div style="width:100%;background:#FFD600"></div></div>

 <div class="mt-4 lbl">Срок возврата вклада</div>
 <div class="flex flex-wrap gap-1.5 mt-1"><span class="chip opacity-40">30 дн.</span><span class="chip">60</span><span class="chip">90</span><span class="chip on">120</span><span class="chip">180</span><span class="chip">365</span></div>
 <div class="text-[11.5px] text-muted mt-1">Минимум для этой суммы — 58 дн.: иначе платежи съедят больше 80 % прибавки</div>

 <div class="mt-4 row lbl"><span>Доля прибавки вкладчикам (всем вместе)</span><b class="text-amber num">15 %</b></div>
 <div class="relative mt-2 h-2 rounded bg-white/10"><div class="absolute left-0 top-0 h-2 rounded bg-amber" style="width:28%"></div><div class="absolute top-[-5px] w-[18px] h-[18px] rounded-full bg-white" style="left:26%"></div></div>
 <div class="row text-[11px] text-muted mt-1"><span>5 %</span><span>рекомендуем 15 %</span><span>макс. 46 %</span></div>

 <div class="grid grid-cols-3 gap-2 mt-4 text-[12px]">
  <div><div class="lbl">Сбор идёт</div><div class="flex gap-1 mt-1"><span class="chip">24ч</span><span class="chip on">48ч</span></div></div>
  <div><div class="lbl">Мин. вклад</div><div class="inp !text-[13px] !py-1.5 mt-1">500</div></div>
  <div><div class="lbl">Макс. на одного</div><div class="inp !text-[13px] !py-1.5 mt-1">1 190</div></div>
 </div>
</div>

<div class="card new p-3 mt-3 border-emerald-400/30">
 <div class="font-bold text-[14px] mb-1">Расчёт (при работе бизнеса 85 %)</div>
 <div class="row text-[13px]"><span>Вкладчикам в день</span><b class="num">8,7</b></div>
 <div class="row text-[13px]"><span>В копилку возврата в день</span><b class="num">19,8</b></div>
 <div class="row text-[13px] border-t border-white/10 pt-1 mt-1"><span>Вы платите в день</span><b class="num text-amber">28,5 из 57,8</b></div>
 <div class="mt-2 px-2 py-1.5 rounded-lg bg-emerald-500/10 text-emerald-300 text-[12.5px] font-bold">✅ 49 % прибавки — безопасно (лимит 80 %)</div>
 <div class="mt-2 text-[12.5px] text-slate-300">Ваша прибыль: сейчас <b class="num">140</b> → пока идёт срок <b class="num">169</b> → после возврата <b class="num">197</b> в день</div>
 <div class="mt-1 text-[12px] text-muted">Игроки увидят: «на 1 000 $CITY ≈ 3,5 в день, вклад вернётся через 120 дн.»</div>
</div>
<div class="text-[11.5px] text-muted mt-2 leading-snug">Нейро-ядро заморожено на складе до конца сбора. Не собралось — всё вернётся. После первого вклада условия менять нельзя.</div>
<div class="btn w-full mt-3 bg-amber text-black new">Открыть сбор</div>""")

# ───────────────────────── 5. trading → investments tab ─────────────────────────
def round_card(icon, name, tier, kind, owner, rel, got, need, pct, left, per1k, days, minv, extra=""):
    return f"""<div class="card p-3 mb-2.5">
 <div class="row items-start"><div class="flex gap-2"><div class="text-3xl">{icon}</div><div><div class="font-bold text-[15px]">{name}</div>
 <div class="text-[11.5px] text-muted">{tier} · {kind}</div></div></div>
 <div class="text-right text-[11px]"><div class="text-slate-300">{owner}</div><div class="text-emerald-300 font-bold">{rel}</div></div></div>
 <div class="row text-[12px] mt-2"><span class="num">{got} / {need}</span><span class="text-muted">⏱ {left}</span></div>
 <div class="bar mt-1"><div style="width:{pct}%;background:linear-gradient(90deg,#ff9f1c,#FFD600)"></div></div>
 <div class="mt-2 rounded-lg bg-white/5 px-2.5 py-1.5 text-[13px]">На <b>1 000 $CITY</b>: <b class="text-emerald-300 num">≈{per1k} в день</b> · вклад вернётся через <b>{days} дн.</b></div>
 <div class="row items-center mt-2"><span class="text-[11.5px] text-muted">Мин. вклад {minv}{extra}</span><span class="btn !py-1.5 !px-4 bg-amber text-black">Вложить</span></div></div>"""


TRADE_HEAD = """<div class="row items-center mb-3"><div class="flex items-center gap-2"><span class="text-cyan text-xl">🛒</span><div><div class="h1 text-[18px]">Торговля</div><div class="text-[12px] text-muted">Покупка и продажа ресурсов</div></div></div><div class="card w-9 h-9 grid place-items-center">↻</div></div>
<div class="grid grid-cols-3 gap-2 mb-3"><div class="btn border border-white/10 !text-[13px]">🛒 Торговля</div><div class="btn border border-purple-500/30 text-purple-400 !text-[13px]">🤝 Контракты (0)</div>
<div class="btn bg-amber text-black !text-[13px] new">💼 Вклады</div></div>"""


def seg(on):
    return '<div class="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/5 mb-3 new">' + "".join(
        f'<div class="text-center py-1.5 rounded-lg text-[13px] font-bold {"bg-white/15 text-white" if s == on else "text-muted"}">{s}</div>'
        for s in ("Сборы", "Мои вклады", "Рынок вкладов")) + "</div>"


page("05_trading_rounds", "Макет 5", "«Торговля» → новая вкладка «Вклады» → открытые сборы (все эшелоны)", TRADE_HEAD + seg("Сборы") + """
<div class="card new p-2.5 mb-3 text-[12.5px] text-slate-300 leading-snug border-amber/25">💡 Вклад работает как депозит в бизнес: выплаты каждый день из прибыли, сам вклад возвращается в конце срока.</div>
<div class="flex gap-1.5 flex-wrap mb-3"><span class="chip on">Все</span><span class="chip">1 эшелон</span><span class="chip">2 эшелон</span><span class="chip">3 эшелон</span><span class="chip">Постройка</span><span class="chip">Улучшение</span></div>
""" + round_card("☀️", "Солнечная станция 1→2", "1 эшелон", "Улучшение", "@sunny_ivan", "надёжность 92 %", "1 380", "2 380", 58, "31:12:05", "3,5", 120, "500") +
     round_card("🏭", "Завод чипов", "2 эшелон", "Постройка · Северный хаб", "@chipmaster", "новый владелец", "4 000", "15 190", 26, "44:03:51", "7,8", 90, "1 000") +
     round_card("🛡️", "Валидатор", "3 эшелон", "Постройка · Центр", "@whale_v", "надёжность 98 %", "92 500", "140 140", 66, "18:40:00", "8,8", 120, "5 000") +
     nav("Торговля"))

# ───────────────────────── 6. invest dialog ─────────────────────────
page("06_invest_dialog", "Макет 6", "Окно вклада (вкладчик): сколько вложить, сколько получит, когда вернётся", """
<div class="dim -mx-4 -mt-3 px-4 pt-10 pb-2"><div class="sheet new">
 <div class="w-10 h-1 rounded bg-white/20 mx-auto mb-3"></div>
 <div class="h2">Вклад: Солнечная станция 1→2</div><div class="text-[12px] text-muted">Улучшение · 1 эшелон · собрано 1 380 из 2 380</div>
 <div class="card p-2.5 mt-3 text-[12px] text-slate-300">⭐ <b>@sunny_ivan</b>: работа бизнеса за 30 дн. 92 % · в игре 214 дн. · выплаты вовремя 100 % · долгов не было</div>
 <div class="lbl mt-3">Сумма вклада (с основного баланса)</div>
 <div class="inp mt-1 row"><span>1 000</span><span class="text-muted text-[13px]">$CITY</span></div>
 <div class="flex gap-1.5 mt-2"><span class="chip">500</span><span class="chip on">1 000</span><span class="chip">макс. 1 000</span></div>
 <div class="card p-3 mt-3 text-[13px] space-y-1">
  <div class="row"><span>Ваша доля прибавки</span><b class="num">6,3 %</b></div>
  <div class="row"><span>Выплаты в день</span><b class="num text-emerald-300">≈3,5 <span class="text-muted text-[11px]">(в идеале 4,1)</span></b></div>
  <div class="row"><span>За 120 дней</span><b class="num text-emerald-300">≈415</b></div>
  <div class="row"><span>Возврат вклада</span><b class="num">1 000 · 29.03.2027</b></div>
  <div class="row border-t border-white/10 pt-1"><span>Комиссия проекта 3 %</span><b class="num">30</b></div>
  <div class="row"><span>Спишется</span><b class="num text-amber">1 030 $CITY</b></div>
 </div>
 <div class="mt-3 text-[12px] text-slate-300 leading-snug rounded-lg bg-red-500/10 border border-red-500/20 p-2.5">⚠️ Выплаты зависят от работы бизнеса и цен на рынке. Если владелец перестанет платить — принудительный возврат, затем изъятие бизнеса: вклад может вернуться не полностью. Проект выплаты не гарантирует.</div>
 <label class="flex gap-2 items-center mt-2 text-[13px]"><span class="w-4 h-4 rounded border border-amber bg-amber text-black grid place-items-center text-[11px]">✓</span>Понимаю риски</label>
 <div class="btn w-full mt-3 bg-amber text-black">Вложить 1 030 $CITY</div>
</div></div>""")

# ───────────────────────── 7. my investments ─────────────────────────
def my_item(icon, name, owner, inv, share, y, total, box, boxpct, ret, status, scol, btn="Забрать вклад"):
    return f"""<div class="card p-3 mb-2.5"><div class="row items-start"><div class="flex gap-2"><div class="text-3xl">{icon}</div><div>
 <div class="font-bold text-[14.5px]">{name}</div><div class="text-[11.5px] text-muted">{owner}</div></div></div>
 <span class="text-[11px] font-bold px-2 py-0.5 rounded-md" style="background:{scol}22;color:{scol}">{status}</span></div>
 <div class="grid grid-cols-4 gap-1 mt-2 text-center text-[11px]"><div><div class="lbl">Вклад</div><b class="num">{inv}</b></div><div><div class="lbl">Доля</div><b class="num">{share}</b></div>
 <div><div class="lbl">Вчера</div><b class="num text-emerald-300">+{y}</b></div><div><div class="lbl">Всего</div><b class="num text-emerald-300">{total}</b></div></div>
 <div class="row text-[11.5px] text-muted mt-2"><span>Копилка возврата</span><span class="num">{box} · {ret}</span></div>
 <div class="bar mt-1"><div style="width:{boxpct}%;background:linear-gradient(90deg,#ff9f1c,#FFD600)"></div></div>
 <div class="flex gap-2 mt-2.5"><span class="btn flex-1 !py-1.5 border border-white/15 !text-[13px]">{btn}</span><span class="btn !py-1.5 border border-white/15 !text-[13px]">Детали</span></div></div>"""


page("07_my_investments", "Макет 7", "«Вклады» → «Мои вклады»: выплаты, копилка возврата, статус", TRADE_HEAD + seg("Мои вклады") + """
<div class="card new p-3 mb-3 grid grid-cols-2 gap-2 text-[12px]"><div><div class="lbl">Вложено</div><b class="num text-[17px]">6 000</b></div><div><div class="lbl">Вернётся</div><b class="num text-[17px]">6 000</b></div>
<div><div class="lbl">Получено всего</div><b class="num text-[17px] text-emerald-300">+812</b></div><div><div class="lbl">Вчера</div><b class="num text-[17px] text-emerald-300">+41,0</b></div></div>
<div class="new">""" + my_item("☀️", "Солнечная станция 1→2", "@sunny_ivan · улучшение", "1 000", "6,3 %", "3,6", "105", "250 / 1 000", 25, "29.03.2027", "Работает", "#00FF94") +
     my_item("🏭", "Завод чипов", "@chipmaster · постройка", "5 000", "8,1 %", "37,4", "707", "1 056 / 5 000", 21, "через 71 дн.", "Долг 52 · +1 %/день", "#FFD600") + """</div>""" + nav("Торговля"))

# ───────────────────────── 8. take money back ─────────────────────────
page("08_withdraw", "Макет 8", "«Забрать вклад»: три способа вернуть деньги (пример: прошло 30 из 120 дней)", """
<div class="dim -mx-4 -mt-3 px-4 pt-14 pb-2"><div class="sheet new">
 <div class="w-10 h-1 rounded bg-white/20 mx-auto mb-3"></div>
 <div class="h2">Забрать вклад</div><div class="text-[12px] text-muted">Солнечная станция 1→2 · вклад 1 000 · прошло 30 из 120 дн.</div>
 <div class="card p-3 mt-3 border-emerald-400/40"><div class="row"><b class="text-[14px]">1. Дождаться конца срока</b><span class="text-[11px] text-emerald-300 font-bold">выгоднее всего</span></div>
  <div class="text-[12.5px] text-slate-300 mt-1">29.03.2027 вернётся <b class="num">1 000</b> автоматически + выплаты ещё 90 дн. (≈311)</div></div>
 <div class="card p-3 mt-2"><b class="text-[14px]">2. Забрать досрочно</b>
  <div class="text-[12.5px] text-slate-300 mt-1">Сейчас: <b class="num">237</b> (накоплено в копилке 250 − 5 %).<br>Остальные <b class="num">750</b> — 29.03.2027. Выплаты прекращаются.</div>
  <div class="btn w-full mt-2 !py-1.5 border border-white/20 !text-[13px]">Забрать 237 сейчас</div></div>
 <div class="card p-3 mt-2"><b class="text-[14px]">3. Продать вклад другому игроку</b>
  <div class="text-[12.5px] text-slate-300 mt-1">Вы назначаете цену — покупателю переходят выплаты и возврат 1 000. Комиссия 3 %.</div>
  <div class="flex gap-2 mt-2"><div class="inp flex-1 !py-1.5 !text-[14px]">1 050</div><span class="btn !py-1.5 bg-amber text-black !text-[13px]">Выставить</span></div>
  <div class="text-[11px] text-muted mt-1">Вы получите 1 018 после продажи</div></div>
 <div class="text-[11.5px] text-muted mt-3 leading-snug">Владелец может вернуть вклад раньше сам — тогда вы получите 1 000 + 50 (5 % за досрочный возврат). Если бизнес простаивает 7 дней или владелец 7 дней в долгу — можно потребовать принудительный возврат.</div>
</div></div>""")

# ───────────────────────── 9. market of stakes ─────────────────────────
def lot(icon, name, inv, ret, days, per, price, yld):
    return f"""<div class="card p-3 mb-2.5"><div class="flex gap-2 items-start"><div class="text-2xl">{icon}</div><div class="flex-1">
 <div class="row"><b class="text-[14px]">{name}</b><b class="num text-amber">{price}</b></div>
 <div class="text-[12px] text-slate-300 mt-0.5">Вернётся <b class="num">{inv}</b> · {ret} · выплаты ещё {days} дн. ≈{per} в день</div>
 <div class="row items-center mt-1.5"><span class="text-[11.5px] text-emerald-300 font-bold">Доход до конца ≈ {yld}</span><span class="btn !py-1 !px-3 border border-amber/50 text-amber !text-[12.5px]">Купить</span></div></div></div></div>"""


page("09_stake_market", "Макет 9", "«Вклады» → «Рынок вкладов»: купить чужой вклад (готовые выплаты + возврат)", TRADE_HEAD + seg("Рынок вкладов") + """
<div class="new">""" + lot("☀️", "Солнечная станция 1→2", "1 000", "29.03.2027", 90, "3,5", "1 050", "+261") +
     lot("🛡️", "Валидатор", "10 000", "28.01.2027", 60, "88", "9 800", "+5 480") +
     lot("🏭", "Завод чипов", "2 000", "08.02.2027", 71, "15,5", "1 900", "+1 200") + "</div>" + nav("Торговля"))

# ───────────────────────── 10. owner panel ─────────────────────────
page("10_owner_panel", "Макет 10", "Владелец → «Вкладчики и копилка» (открывается с плашки на экране бизнеса)", """
<div class="row items-center mb-3"><div class="text-xl">‹</div><div class="h2">Вкладчики</div><div class="w-4"></div></div>
<div class="card new p-3"><div class="text-[12px] text-muted">Постройка · Солнечная станция · сбор 3 185 от 4 игроков</div>
 <div class="grid grid-cols-3 gap-2 mt-2 text-center text-[11.5px]"><div class="card p-2"><div class="lbl">Доля им</div><b class="num">24,5 %</b></div><div class="card p-2"><div class="lbl">Срок</div><b class="num">ещё 60 дн.</b></div><div class="card p-2"><div class="lbl">Долг</div><b class="text-emerald-300">нет ✓</b></div></div>
 <div class="mt-3 text-[13px]">Каждый день в 00:10 с основного баланса:</div>
 <div class="row text-[13px] mt-1"><span>выплаты вкладчикам</span><b class="num">34,3</b></div><div class="row text-[13px]"><span>в копилку возврата</span><b class="num">35,4</b></div>
 <div class="row text-[13px] border-t border-white/10 pt-1 mt-1"><span>итого</span><b class="num text-amber">69,7 из ~140, что даёт бизнес</b></div>
 <div class="row text-[11.5px] text-muted mt-3"><span>Копилка возврата</span><span class="num">1 062 / 3 185</span></div><div class="bar mt-1"><div style="width:33%;background:linear-gradient(90deg,#ff9f1c,#FFD600)"></div></div>
</div>
<div class="card new p-3 mt-3"><div class="lbl">Вкладчики</div>
 <table><tr><th>Игрок</th><th>Вклад</th><th>Доля</th><th>Получил</th></tr>
 <tr><td>@an***a</td><td class="num">1 500</td><td class="num">11,5 %</td><td class="num">483</td></tr>
 <tr><td>@ko***v</td><td class="num">1 000</td><td class="num">7,7 %</td><td class="num">322</td></tr>
 <tr><td>@zz***9</td><td class="num">500</td><td class="num">3,8 %</td><td class="num">161</td></tr>
 <tr><td>@mi***l</td><td class="num">185</td><td class="num">1,4 %</td><td class="num">60</td></tr></table></div>
<div class="card new p-3 mt-3"><b class="text-[14px]">Вернуть все вклады досрочно</b>
 <div class="text-[12.5px] text-slate-300 mt-1">Остаток <b class="num">2 123</b> + 5 % вкладчикам <b class="num">159</b> + комиссия 2 % <b class="num">43</b> = <b class="num text-amber">2 325 $CITY</b>. После этого вся прибыль — ваша.</div>
 <div class="btn w-full mt-2 bg-amber text-black">Вернуть за 2 325 $CITY</div></div>
<div class="text-[11.5px] text-muted mt-3 leading-snug">Пока есть вкладчики: снести бизнес нельзя; продать можно — с фондом выхода (вкладчики 7 дней решают, остаться или забрать вклад).</div>""")

# ───────────────────────── 11. notifications ─────────────────────────
page("11_notifications", "Макет 11", "Уведомления в Telegram (и в приложении): вкладчику и владельцу", """
<div class="text-[12px] text-muted mb-2">Вкладчику</div>
<div class="space-y-2 new">
<div class="tg">💼 <b>Сбор состоялся!</b><br>Солнечная станция улучшена до ур. 2. Ваш вклад 1 000 $CITY, доля 6,3 %. Вклад вернётся 29.03.2027.<div class="btns"><div>Мои вклады</div></div></div>
<div class="tg">📈 Вклады принесли <b>+41,0 $CITY</b> за 28 ноября.</div>
<div class="tg">⚠️ Владелец «Завода чипов» задерживает выплаты: долг 52 $CITY, +1 % в день в вашу пользу. Если долг продержится 7 дней — вклад вернут принудительно.</div>
<div class="tg">✅ Срок вклада закончился: <b>1 000 $CITY</b> вернулись на основной баланс.</div>
</div>
<div class="text-[12px] text-muted mt-4 mb-2">Владельцу</div>
<div class="space-y-2 new">
<div class="tg">🔔 Завтра в 00:10 спишется <b>69,7 $CITY</b> (выплаты + копилка). На основном балансе 45 $CITY — пополните, чтобы не появился долг.<div class="btns"><div>Пополнить</div></div></div>
<div class="tg">⛔ Долг вкладчикам 7 дней. У вас 72 часа, чтобы вернуть вклады (2 123 $CITY), иначе бизнес будет изъят и продан.</div>
</div>""")

# ───────────────────────── 12. admin investments ─────────────────────────
ADM_SIDE = """<div class="card p-3 text-[13px] space-y-1.5 h-fit">""" + "".join(
    f'<div class="px-2 py-1.5 rounded-lg {cls}">{t}</div>' for t, cls in [
        ("📊 Статистика", "text-muted"), ("👥 Игроки", "text-muted"), ("🎮 Аркада", "text-muted"), ("⚡ События", "text-muted"),
        ("💎 Founder Pass", "text-muted"), ("💼 Вклады", "bg-amber text-black font-bold new"), ("🏗️ Стройки", "bg-white/10 text-white font-bold new"), ("💰 Доходы", "text-muted")]) + "</div>"


def field(l, v, s=""):
    return f'<div><div class="lbl">{l}</div><div class="inp !text-[14px] !py-1.5 mt-1 row"><span>{v}</span><span class="text-muted text-[12px]">{s}</span></div></div>'


page("12_admin_invest", "Макет 12", "Админка → новая вкладка «Вклады»: ставки, лимиты, сборы, долги", """
<div class="grid grid-cols-[200px_1fr] gap-4">""" + ADM_SIDE + """<div>
<div class="row items-center"><div class="h1">Вклады в бизнесы</div><div class="flex items-center gap-2 text-[14px]">Функция включена <span class="w-10 h-5 rounded-full bg-emerald-400 relative"><i class="absolute right-0.5 top-0.5 w-4 h-4 rounded-full bg-white"></i></span></div></div>
<div class="grid grid-cols-4 gap-3 mt-4 new">
 <div class="card p-3"><div class="lbl">Собрано за 30 дн.</div><b class="num text-[20px]">412 300</b></div>
 <div class="card p-3"><div class="lbl">Комиссии проекта</div><b class="num text-[20px] text-emerald-300">18 940</b></div>
 <div class="card p-3"><div class="lbl">Выплачено вкладчикам</div><b class="num text-[20px]">61 220</b></div>
 <div class="card p-3"><div class="lbl">Долги владельцев</div><b class="num text-[20px] text-amber">1 340 · 3 бизнеса</b></div></div>
<div class="card p-4 mt-4 new"><div class="h2 mb-3">Ставки и лимиты</div>
<div class="grid grid-cols-4 gap-3">""" + field("Комиссия вклада", "3", "%") + field("С выплат", "5", "%") + field("Досрочный выход", "5", "%") + field("Рынок вкладов", "3", "%") +
     field("Досрочный возврат владельцем", "2 + 5", "% (проекту + вкладчикам)") + field("Принудительный возврат", "5", "%") + field("Отмена сбора", "1 + 1", "%") + field("Бронь участка", "1", "%") +
     field("Лимит платежей владельца", "80", "% прибавки") + field("Потолок вкладчиков", "49", "% прибыли") + field("Срок возврата", "30–365", "дн.") + field("Долг", "1", "% в день") +
     field("Мин. вклад 1 / 2 / 3 эшелон", "500 / 1 000 / 5 000", "") + field("Порог простоя", "30 % · 7", "дн.") + field("Долг до прин. возврата", "7", "дн.") + field("Владелец: аккаунт от", "14", "дн. + 2FA") + """</div></div>
<div class="card p-4 mt-4 new"><div class="row"><div class="h2">Сборы и вклады</div><div class="flex gap-2"><span class="chip on">Идут</span><span class="chip">Действуют</span><span class="chip">Долги</span><span class="chip">Требования</span><span class="chip">Завершены</span></div></div>
<table class="mt-2"><tr><th>Бизнес</th><th>Владелец</th><th>Тип</th><th>Собрано</th><th>Срок</th><th>Доля</th><th>Статус</th><th></th></tr>
<tr><td>☀️ Солнечная станция ур.1→2</td><td>@sunny_ivan</td><td>Улучшение</td><td class="num">1 380 / 2 380</td><td>120 дн.</td><td>15 %</td><td class="text-amber">идёт сбор · 31 ч</td><td class="text-red-400">Отменить</td></tr>
<tr><td>🏭 Завод чипов</td><td>@chipmaster</td><td>Постройка</td><td class="num">4 000 / 15 190</td><td>90 дн.</td><td>24,5 %</td><td class="text-amber">идёт сбор · 44 ч</td><td class="text-red-400">Отменить</td></tr>
<tr><td>🛡️ Валидатор</td><td>@whale_v</td><td>Постройка</td><td class="num">92 500 / 140 140</td><td>120 дн.</td><td>24,5 %</td><td class="text-amber">идёт сбор · 18 ч</td><td class="text-red-400">Отменить</td></tr></table></div>
</div></div>""", width="admin")

# ───────────────────────── R1. blackout ─────────────────────────
def tower(d, floors, on, lit=False, sel=False, names=()):
    n = floors * 4
    import random
    rnd = random.Random(d)
    idx = list(range(n)); rnd.shuffle(idx)
    onset = set(idx[:on if not lit else n])
    nm = "".join(f'<span class="{"first" if i == 0 else ""}">{"👑 " if i == 0 else ""}@{x}</span>' for i, x in enumerate(names))
    win = "".join(f'<i class="{"on" if i in onset else ""}"></i>' for i in range(n))
    return (f'<button class="bo-tower {"is-lit" if lit else ""} {"is-sel" if sel else ""}"><div class="bo-names">{nm}</div><div class="bo-mast"></div>'
            f'<div class="bo-body" style="grid-template-columns:repeat(4,1fr)">{win}</div></button>')


def need(ico, nm, got, nd, have, pct, btns):
    return (f'<div class="bo-need"><div class="bo-need-top"><span class="ico">{ico}</span><span class="nm">{nm}</span><span class="cnt"><b>{got}</b> / {nd}</span></div>'
            f'<div class="bo-bar"><div style="width:{pct}%"></div></div><div class="bo-need-act"><span class="have">У вас: <b>{have}</b></span><div class="btns">{btns}</div></div></div>')


BO = f"""<style>{BO_CSS}
.bo-page{{min-height:auto}} .bo-wrap{{padding:0 16px 16px}}</style>
<div class="bo-page is-dark" style="margin:-12px -16px -14px"><div class="bo-wrap">
<div class="bo-head"><div class="bo-back">‹</div><div><div class="bo-kick">📡 Остров погас</div><h1>Блэкаут</h1></div><div class="bo-clock"><b>13:42:10</b><span>до конца</span></div></div>
<div class="bo-island"><span>Остров зажжён</span><div class="bo-bar big"><div style="width:64%"></div></div><b>64%</b><em>137 участников</em></div>
<div class="bo-sky" style="height:330px"><div class="bo-stars"></div>
{tower(3, 9, 20)}{tower(2, 10, 40, lit=True, names=("nordman", "kira_v", "maks77"))}{tower(1, 13, 30, sel=True)}{tower(4, 11, 26)}<div class="bo-ground"></div></div>
<div class="bo-caps"><div class="bo-cap"><b>Западный район</b><span>55%</span></div><div class="bo-cap is-lit"><b>Северный хаб</b><span>✨ светится</span></div>
<div class="bo-cap is-sel"><b>Центральное ядро</b><span>58%</span><i class="mine">🏠 ваш район</i></div><div class="bo-cap"><b>Восточный район</b><span>59%</span></div></div>
<p class="bo-sub">Сдайте ресурсы в городскую сеть — районы загораются, как только сеть получает всё нужное.</p>
<section class="bo-card"><div class="bo-card-h"><h2>Центральное ядро</h2><span>58%</span></div><div class="bo-label">Нужно району</div>
{need("⚡", "Энергия", "1 240", "2 000", "37", 62, '<button>+10</button><button class="all">⚡ Сдать 37</button>')}
{need("🍏", "Биомасса", "610", "1 200", "11", 51, '<button class="all">⚡ Сдать 11</button>')}
{need("💠", "Кварц", "880", "1 400", "5", 63, '<button class="all">⚡ Сдать 5</button>')}
<div class="bo-link">Купить на рынке →</div></section>
<section class="bo-card chg"><div class="bo-label">💰 Награда, когда район загорится</div>
<div style="font-size:13px;line-height:1.5">100 % стоимости сданного по <b>рыночной цене</b> (медиана сделок за 7 дней, не выше базовой) — бонусными $CITY, но не больше <b style="color:#ffc94a">3 000 $CITY</b> за блэкаут · + XP City Pass · тройке главных поставщиков — имя на башне.</div>
<div style="margin-top:8px"><div class="row" style="font-size:12px;color:#8a93b8"><span>Ваша награда сейчас</span><span>420 / 3 000</span></div><div class="bo-bar"><div style="width:14%"></div></div></div></section>
<div class="bo-two"><section class="bo-card"><div class="bo-label">👑 Главные поставщики · Центральное ядро</div><ol class="bo-board">
<li><span>1</span><b>@whale_v</b><em>2 410</em></li><li><span>2</span><b>@sunny_ivan</b><em>1 380</em></li><li class="me"><span>3</span><b>@testuser · вы</b><em>420</em></li></ol></section>
<section class="bo-card"><div class="bo-label">📡 Сеть сейчас</div><ul class="bo-feed"><li><b>@kira_v</b> +40 ⚡ <span>→ Центральное ядро</span></li><li><b>@maks77</b> +5 💠 <span>→ Восточный район</span></li><li><b>@nordman</b> +120 🍏 <span>→ Западный район</span></li></ul></section></div>
</div></div>"""
page("13_blackout", "Макет 13", "Блэкаут — уже сделан, сейчас выключен. Так он выглядит + что меняю", BO)

# ───────────────────────── R2. warehouse: where to give resources ─────────────────────────
page("14_resources_hub", "Макет 14", "«Ресурсы» → новый блок «Куда сдать ресурсы»", """
<div class="row items-center mb-3"><div class="flex items-center gap-2"><span class="text-amber text-xl">📦</span><div class="h1">Ресурсы</div></div><div class="card w-9 h-9 grid place-items-center">↻</div></div>
<div class="grid grid-cols-2 gap-2 mb-3"><div class="card p-3"><b class="num">1</b><div class="text-[11px] text-muted">Всего бизнесов</div></div><div class="card p-3"><b class="num text-purple-300">53/360</b><div class="text-[11px] text-muted">Всего на складе</div></div></div>
<div class="new card p-3 mb-3 border-amber/25"><div class="h2 mb-2">🔁 Куда сдать ресурсы</div>
 <div class="rounded-xl p-2.5 mb-2" style="background:linear-gradient(90deg,rgba(40,6,18,.9),rgba(12,10,28,.9));border:1px solid rgba(255,93,122,.45)">
  <div class="row"><b>⚡ Блэкаут — идёт сейчас</b><span class="num text-[12px] text-pink-200">13:42:10</span></div>
  <div class="text-[12px] text-slate-300">Нужны ⚡ 💠 🍏 · награда до 3 000 $CITY · у вас подходит 53 ед.</div></div>
 <div class="rounded-xl p-2.5 mb-2 bg-white/5 border border-white/10">
  <div class="row"><b>🏗️ Городская стройка: Морской порт</b><span class="text-[12px] text-amber font-bold">58 %</span></div>
  <div class="text-[12px] text-slate-300">Этап 2 из 3 · нужны ⚡ 🔩 🧊 · награда за этап до 2 000 $CITY</div></div>
 <div class="grid grid-cols-2 gap-2 text-[12.5px]"><div class="rounded-xl p-2.5 bg-white/5 border border-white/10"><b>🤝 Контракты</b><div class="text-muted text-[11.5px]">поставки игрокам</div></div><div class="rounded-xl p-2.5 bg-white/5 border border-white/10"><b>🏪 Рынок</b><div class="text-muted text-[11.5px]">продать за $CITY</div></div></div>
</div>
<div class="row items-center mb-2"><div class="h2">Мои ресурсы</div></div>
<div class="card p-2 grid grid-cols-3 gap-2 text-center"><div class="card p-3">⚡<div class="num font-bold">37</div><div class="text-[11px] text-muted">Энергия</div></div><div class="card p-3">🍏<div class="num font-bold">11</div><div class="text-[11px] text-muted">Биомасса</div></div><div class="card p-3">💠<div class="num font-bold">5</div><div class="text-[11px] text-muted">Кварц</div></div></div>
""" + nav("Ресурсы"))

# ───────────────────────── R3. city construction ─────────────────────────
page("15_construction", "Макет 15", "Новое: «Городская стройка» — постоянное место, куда сдавать ресурсы между блэкаутами", """
<div class="new">
<div class="row items-center mb-2"><div class="text-xl">‹</div><div class="text-center"><div class="text-[11px] text-muted">Городская стройка</div><div class="h1 text-[18px]">Морской порт</div></div><div class="w-4"></div></div>
<div class="rounded-2xl h-[170px] relative overflow-hidden border border-white/10" style="background:linear-gradient(180deg,#071a2e,#0b2a44 55%,#0a3b5c)">
 <div class="absolute bottom-0 inset-x-0 h-12" style="background:repeating-linear-gradient(90deg,#0d4a70 0 18px,#0b4061 18px 36px)"></div>
 <div class="absolute bottom-10 left-6 text-[64px]">🏗️</div><div class="absolute bottom-8 right-8 text-[54px]">🚢</div>
 <div class="absolute top-3 left-3 chip !bg-black/40">Этап 2 из 3</div><div class="absolute top-3 right-3 chip !bg-black/40">⏱ 4 дн. 06 ч</div></div>
<div class="row mt-3 text-[13px]"><span class="text-muted">Этап 2 · причалы</span><b class="num text-amber">58 %</b></div>
<div class="bar mt-1" style="height:8px"><div style="width:58%;background:linear-gradient(90deg,#ff9f1c,#FFD600)"></div></div>
<div class="card p-3 mt-3 text-[13px] border-emerald-400/25">🎁 <b>Когда порт достроят</b>: доставки по контрактам на 20 % быстрее для всего города, порт появится на карте.</div>
<div class="card p-3 mt-3"><div class="lbl mb-1">Нужно на этап</div>
 <div class="py-2 border-b border-white/10"><div class="row text-[14px]"><span>⚡ Энергия</span><span class="num text-muted"><b class="text-white">8 200</b> / 12 000</span></div><div class="bar mt-1"><div style="width:68%;background:#FFD600"></div></div>
 <div class="row items-center mt-2 text-[12px]"><span class="text-muted">У вас: <b class="text-white">37</b></span><span class="btn !py-1 !px-3 bg-amber text-black !text-[12.5px]">Сдать 37</span></div></div>
 <div class="py-2 border-b border-white/10"><div class="row text-[14px]"><span>🔩 Металл</span><span class="num text-muted"><b class="text-white">2 900</b> / 6 000</span></div><div class="bar mt-1"><div style="width:48%;background:#FFD600"></div></div>
 <div class="row items-center mt-2 text-[12px]"><span class="text-muted">У вас: <b class="text-white">0</b></span><span class="text-pink-300">Нет на складе — купите на рынке</span></div></div>
 <div class="py-2"><div class="row text-[14px]"><span>🧊 Холод</span><span class="num text-muted"><b class="text-white">1 300</b> / 3 000</span></div><div class="bar mt-1"><div style="width:43%;background:#FFD600"></div></div></div></div>
<div class="card p-3 mt-3 text-[12.5px] leading-snug"><div class="lbl">Награда за этап</div>100 % рыночной стоимости сданного бонусными $CITY (до 2 000 за этап) + XP City Pass. Топ-10 этапа — имена на табличке порта навсегда. Сдано не сгорает: этап ждёт, пока город его закончит.</div>
<div class="grid grid-cols-2 gap-2 mt-3"><div class="card p-3"><div class="lbl">Ваш вклад в этап</div><b class="num text-[17px] text-amber">420 $CITY</b><div class="text-[11px] text-muted">место 14 · до топ-10 ещё 180</div></div>
<div class="card p-3"><div class="lbl">Дальше в планах</div><div class="text-[12.5px]">☀️ Солнечная ферма<br>🖥️ Дата-центр острова</div></div></div>
</div>""" + nav("Ресурсы"))

# ───────────────────────── R4. admin events ─────────────────────────
page("16_admin_resources", "Макет 16", "Админка: «Блэкаут» (изменения) и новая вкладка «Стройки»", """
<div class="grid grid-cols-[200px_1fr] gap-4">""" + ADM_SIDE.replace("bg-amber text-black font-bold new", "text-muted").replace("bg-white/10 text-white font-bold new", "bg-amber text-black font-bold new") + """<div>
<div class="card p-4 chg"><div class="row items-center"><div class="h2">⚡ Блэкаут острова</div><div class="flex gap-2 text-[13px] items-center">Включён <span class="w-10 h-5 rounded-full bg-emerald-400"></span> · Авто каждые <b>4</b> дн.</div></div>
<div class="grid grid-cols-4 gap-3 mt-3">""" + field("Длительность", "24", "ч") + field("Награда", "100", "% стоимости") + field("Стоимость по", "рынку 7 дн.", "≤ базовой") + field("Лимит награды на игрока", "3 000", "$CITY") +
     field("Возврат, если не зажгли", "60", "%") + field("Бонус района", "+5 % · 3", "дн.") + field("Штраф района", "−10 % · 7", "дн.") + field("Топ на башне", "3", "игрока") + """</div>
<div class="text-[12px] text-muted mt-2">Голубое — новое: награда считается по рыночной цене (не выше базовой) и ограничена на игрока; так «купил дёшево — сдал дорого» не работает.</div></div>
<div class="card p-4 mt-4 new"><div class="row items-center"><div class="h2">🏗️ Городские стройки</div><span class="btn !py-1.5 bg-amber text-black !text-[13px]">+ Новая стройка</span></div>
<table class="mt-2"><tr><th>Стройка</th><th>Этап</th><th>Прогресс</th><th>Нужно (масштаб по игрокам)</th><th>Награда за этап</th><th>Бонус после постройки</th><th>Статус</th></tr>
<tr><td>🚢 Морской порт</td><td>2 / 3</td><td>58 %</td><td>⚡ 12 000 · 🔩 6 000 · 🧊 3 000</td><td>100 % · до 2 000</td><td>Доставки −20 % времени</td><td class="text-amber">идёт</td></tr>
<tr><td>☀️ Солнечная ферма</td><td>0 / 3</td><td>—</td><td>⚡ · 💠 · 🔩</td><td>100 % · до 2 000</td><td>Энергия +3 % у всех</td><td class="text-muted">в очереди</td></tr>
<tr><td>🖥️ Дата-центр острова</td><td>0 / 4</td><td>—</td><td>💾 · 🔢 · 🧊</td><td>100 % · до 2 000</td><td>Ремонт −5 %</td><td class="text-muted">в очереди</td></tr></table>
<div class="grid grid-cols-4 gap-3 mt-3">""" + field("Строек одновременно", "1", "") + field("Срок этапа (для таймера)", "7", "дн.") + field("Имена на табличке", "топ-10", "") + field("Отмена стройки", "возврат 100 %", "ресурсов") + """</div></div>
</div></div>""", width="admin")
print("ok", sorted(os.listdir(OUT)))
