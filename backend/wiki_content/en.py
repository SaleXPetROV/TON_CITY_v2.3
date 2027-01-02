# GRAM City wiki — English.
A = {
    "quick-start": dict(
        t="Quick start",
        s="Five steps from your first visit to a business of your own for good.",
        b="""GRAM City is an economy game: businesses produce resources, you sell them to the City and to players, and you grow.
1. Take a business for free: Map → «For sale». It is yours for {{lease_days}} days.
2. Start a shift — the business works for {{shift_hours}} hours and puts goods into the warehouse.
3. Sell the goods: Trading → «My» → «Sell resource».
4. Repair the business before durability drops below 50%.
5. Before the lease ends, upgrade the business to level 1 — it stays yours for good.
> Below is a check of your account: what is done and what comes next.""",
    ),
    "account": dict(
        t="Sign-in and account",
        s="How to sign in, link another way in and get access back.",
        b="""Sign in any way you like:
- **Telegram** — one button; inside Telegram the game opens at once.
- **Email and password** — a code from an email may be needed.
- **Google**, a **TON wallet** or a **Passkey**, if you have added one.
- Link several ways in Settings: email, Telegram, wallet. You will not lose access and will play one account both in the browser and in Telegram.
- Forgot the password? Use the forgotten password link on the sign-in screen — a code comes by email.
- Your name, avatar and language are changed in Settings. On the «Security» screen you can sign out on all devices at once.
> A second account on the same device gives no advantage: deals between such accounts do not count for leagues or the season.""",
    ),
    "balances": dict(
        t="Currencies and balances",
        s="$CITY, GRAM and three accounts: main, bonus and frozen.",
        b="""Everything in the game is counted in **$CITY**: 1 GRAM = {{city_per_gram}} $CITY. GRAM is the TON coin — top up with TON only.
- **Main** account — you top it up and withdraw from it. Sales of businesses of level 1 and higher land here.
- **Bonus** — game rewards and sales of a level-0 business. Spent in the game, cannot be withdrawn.
- **Frozen** — money held for your deals: tenders, rentals. It comes back or goes out with the deal.
> Every purchase takes the bonus account first, then the main one. Bonuses get used, and what you can withdraw stays with you.""",
        show=["Tap the balance — all three accounts and the top-up and withdraw buttons open."],
    ),
    "earning": dict(
        t="Ways to earn",
        s="Sales, contracts, rentals and growing your business.",
        b="""- **Selling resources** on the market — to players and the City. The main income.
- **Tenders** — a daily supply deal: the resource goes out by itself, money comes in without lots.
- **Rental** — rent out a business of level 1 or higher by the day.
- **Upgrades** — the higher the level, the more goods per shift.
- **Chains** — tier-1 resources feed tier-2 businesses, and those feed tier 3. Buy inputs cheaper, sell goods higher.
> Mind the tax: every sale pays a tax by the resource's tier — see [[taxes|Taxes]].""",
    ),
    "interface": dict(
        t="The interface",
        s="The bottom menu, the ☰ menu and the «?» button on screens.",
        b="""At the bottom — five sections:
- **Map** — cities and plots.
- **Warehouse** — your resources and boosters.
- **Businesses** — your production: shifts, repairs, upgrades.
- **Trading** — the market, your lots, tenders.
- **Community** — leagues, alliances, chat.
The ☰ menu holds the Wiki, History, Game rewards, Marketplace, Settings, Help, Rules and Roadmap.
> Every screen except «Businesses» has a «?» button in its header — it opens the articles about that screen.""",
        show=["The five sections of the game. On a computer they are in the left sidebar.", "The ☰ menu: Wiki, History, Settings, Help and more."],
    ),
    "first-days": dict(
        t='The plan for your first 3 days',
        s='What to do so that the free business stays yours for good.',
        b="""The free business is yours for {{lease_days}} days. To keep it:
1. Take a business on the map.
2. Start a shift and get the first batch of goods.
3. Sell the goods.
4. Start a shift every {{shift_hours}} hours — we will remind you.
5. Repair when durability drops.
6. Before the lease ends, upgrade the business to level 1 with $CITY from the main account.
> The reward for the plan is a tier-3 resource of your choice. It goes to the warehouse: it cannot be sold; switch its buff on yourself whenever you like (it cannot be spent on an upgrade).""",
    ),
    "notifications": dict(
        t="Notifications and settings",
        s="What to remind you about, quiet hours, the Telegram bot and language.",
        b="""In Settings choose what to be reminded about: the end of a shift, wear below 50%, the warehouse before spoilage, prices, sales.
- **Quiet hours** — no notifications at night.
- **Telegram bot** — notifications also come to Telegram.
- **«First days»** — tips for newcomers, no more than 3 a day.
- The game language and «Take the guide again» are here too.""",
        show=["Turn notifications on and off by topic here."],
    ),
    "maps": dict(
        t="Maps and cities",
        s="How to read the map: filters, zoom, mini-map, «For sale».",
        b="""**GRAM Island** is open now; the other cities are being built.
- **Filter** — by business type; **★** — fly over your businesses; **%** — keep only what is for sale.
- **+ / −** — zoom, **⌂** — back to the centre.
- **Mini-map** — tap it and the camera flies there.
- **«For sale»** at the bottom — every business you can take or buy now.
- **🌙** — night mode; your choice is remembered.""",
        show=["Choose a city — its map opens."],
    ),
    "zero-business": dict(
        t="Level-0 business",
        s="A free business from the City for {{lease_days}} days — how it works.",
        b="""The City gives a newcomer one business for free: Map → «For sale» → «Claim for free».
- It is yours for **{{lease_days}} days**. To keep it for good, upgrade it to level 1. The price is that business's map price, from the main account only.
- It works like an ordinary level-1 business: it produces into your warehouse. The City gives a one-day starter kit of inputs; after that you buy them yourself.
- At 22:00 Moscow time on the first two lease days and at the end of the lease you get a report: shifts, output, sales and how much of it would have been on your **real** balance if the business were yours.
- You set the goods price yourself, like every player. The City buys at its **buy price** — the same for every player. Sales money goes to the bonus account.
- While the business is level 0, another player can buy it at the map price ×{{zero_mult}}. It then becomes theirs.
- A free business can't offer supply contracts: its goods are sold only on the market.
- If you do not upgrade before the term ends, the business goes back to the City and the plot is freed. With the lease, your lots are taken off the market, buy orders are cancelled (the money comes back) and the resources on the warehouse are written off. We warn you 24, 12 and 2 hours before.
- When the business leaves you — goes back to the City, is seized or is bought by another player — the bonus you earned by selling during the lease and have not spent is taken back with it. Bonuses from quests, gifts and referrals stay.
> A free business is given **once** per account, and only if you never had a level-1 business.""",
        show=["Tap «For sale» — the list of businesses the City gives for free opens."],
    ),
    "plots": dict(
        t="Plots",
        s="Every business stands on its own spot on the map.",
        b="""The map is split into spots, each with a business of a set type. The type shows on the map and in the spot's card.
- A free spot can be taken (free for {{lease_days}} days) or bought.
- The price depends on the business type and the spot: closer to the centre costs more.
- The spot's card shows what the business produces and uses, and the production chain.""",
    ),
    "buy-business": dict(
        t="Buying a business",
        s="A level-1 business is yours for good, with income to the main account at once.",
        b="""Buy on the map (a free spot) or on the Marketplace (another player's business).
- A bought business is level 1 at once and yours for good.
- Payment: the bonus account first, then the main one.
- While you hold a level-0 business you cannot buy others — upgrade it first.
- Choose by chain: what you will buy as inputs and who will buy your goods.""",
        show=["The Marketplace: players' businesses for sale, your listings and rentals."],
    ),
    "districts": dict(
        t="Districts and spots for sale",
        s="Why not every spot on the map can be bought.",
        b="""The city opens step by step. You can claim or buy only a spot in an open district and only among those already put up for sale.
- Spots open in batches of {{wave_lots}}. As soon as players take {{wave_pct}}% of the open spots, the next batch opens by itself.
- Tier 1 businesses open first, then tier 2 when those run out, then tier 3. Business types and districts open evenly.
- All open spots are in the «For sale» list at the bottom of the map.
- A closed district shows on the map, but nothing there can be bought yet.
- The number of spots on the map is limited. When all are taken, a business can be bought only from another player — on the Marketplace.""",
    ),
    "tiers": dict(
        t="Business tiers",
        s="Tiers 1, 2 and 3: what they produce and how they differ.",
        b="""All businesses and resources fall into three tiers.
- **Tier 1** — basic resources: energy, metal, quartz, biomass and more. The City buys them too.
- **Tier 2** — products made of tier-1 resources: chips, AI models and more. Players buy them.
- **Tier 3** — rare resources that switch on buffs.
The higher the tier, the pricier the goods and repairs, and the more warehouse space they take.
[[table:taxes]]""",
    ),
    "shift": dict(
        t="Shift",
        s="A business produces only during a shift — {{shift_hours}} hours.",
        b="""Without a shift the business stands still: no production and no wear.
1. Businesses → the business card → «Start shift».
2. For {{shift_hours}} hours the business makes goods and uses inputs every minute.
3. When the shift ends we remind you — start the next one.
> To have shifts start by themselves, turn on the «Auto-shift» booster (Warehouse → Boosters).""",
        show=["The business status: working or idle.", "The shift button is here."],
    ),
    "raw-materials": dict(
        t="Inputs",
        s="What a business uses and where to get it.",
        b="""During a shift a business uses inputs — resources of other businesses. How much shows in the card: on the right, «per day».
- Buy inputs on the market: Trading → «Buy».
- Or set up a tender — inputs arrive every day by themselves.
- Without inputs the business produces less.
> A newcomer gets a day's worth of inputs with the business.""",
        show=["How much the business makes per hour.", "How much input it uses per day."],
    ),
    "durability": dict(
        t="Durability and repair",
        s="The 50% line: below it, fewer goods and repairs cost double.",
        b="""During a shift the building wears out.
[[table:durability]]
You pay for each missing percent. Percents below 50% cost double: at 1 $CITY per %, a repair from 46% is 50 + 4×2 = **58 $CITY**.
[[table:repair]]
> When durability drops below 50% you get a notice — in the game and in Telegram.""",
        show=["The building's durability now.", "The repair button — you pay only for the missing percents."],
    ),
    "upgrade": dict(
        t='Upgrade',
        s='A higher level means more goods and a bigger warehouse; level 1 makes the business yours for good.',
        b="""- **Level 0 → 1** costs the business’s map price, from the main account only. After that the business is yours for good and income goes to the main account.
- Then levels up to 10: more goods per shift and a bigger warehouse, but more inputs too.
- An upgrade to level 2 and higher also needs a resource — each business type has its own. Tier-1 businesses are upgraded with tier-2 goods, the others with tier-2 and tier-3 resources:
[[table:upgrade_res]]
- A tier-3 reward resource (from the plan or City Pass) does not count for an upgrade — you need your own; a reward one can only be switched on as a buff.
- The price of the next level is on the «Upgrade» button.
- Payback in ideal conditions (shifts non-stop, durability from 50%, raw materials and output at the market price) — the «Pays back in ~N d» button on the business screen; the upgrade window shows how fast the upgrade itself pays back. An estimate, not a promise.
> A rented business cannot be upgraded.""",
        show=['The upgrade button and its price.'],
    ),
    "chains": dict(
        t="Production chains",
        s="What is made from what.",
        b="""Tier-1 resources are inputs for tier 2, and tier-2 resources are inputs for tier 3.
- A spot's card on the map has a «Production chain»: what the business uses and where its goods go.
- Build along a chain: buy inputs from your chain neighbours and sell to those who need your goods.""",
    ),
    "patron-buffs": dict(
        t='Business buffs and patrons',
        s='A tier-3 business can become a patron and give a buff to its wards.',
        b="""Any business can choose a patron — a tier-3 business.
- The patron’s owner picks one of the buffs below for the wards.
- The patron gets 1% of the wards’ income.
- The patron can be changed only after a pause.
[[table:patrons]]
- A business’s buff shows in its card.
- Tier-3 resource buffs are a different thing: they are switched on in the warehouse, see [[t3-buffs|Tier-3 resource buffs]].""",
    ),
    "skins": dict(
        t="Skins",
        s="A different look for a business on the map; some skins give a buff.",
        b="""A skin changes how the building looks on the map. The skin is yours: put it on any of your businesses it fits.
- Skins are given for partner tasks and for prize places in a season.
- Some skins give a buff. It works only on the business the skin stands on; a discount on the sale tax or the withdrawal fee works on the whole account while the skin stands on one of your businesses.
- A skin with a buff stands on one business at a time: put it on another one and it leaves the first. A skin without a buff can go on as many businesses as you like.
- A skin buff does not take a booster slot and stacks with [[t3-buffs|tier 3 resource buffs]].
- A rented business cannot change its skin, and a skin with a buff cannot be moved off it until the rent ends.""",
    ),
    "business-sale": dict(
        t="Selling a business",
        s="How to sell a business on the Marketplace and what tax is taken.",
        b="""A business of level 1 or higher can be listed on the Marketplace at your price.
- The seller pays a tax by the business's tier:
[[table:taxes]]
- If the business secures a loan, repay the loan first.
- A business rented out cannot be sold while the rental lasts.
- The money comes in what the buyer paid with: main money to the main account, bonus to the bonus account, a mixed payment after tax in the same proportion. The same when a business is bought from another player on the map.
> A level-0 business cannot be sold: it is not yours until you upgrade it.""",
        show=["The Marketplace: the tab with your listings — a business is listed here."],
    ),
    "rental": dict(
        t="Rental",
        s="Rent out a business by the day or rent someone else's.",
        b="""The owner of a business of level 1 or higher can rent it out: a price per day and a term of up to {{rent_max_days}} days.
- The renter freezes the rent for the whole term plus a deposit at once. Every day the owner gets a day's rent minus a {{rent_fee}}% commission.
- During the rental the business works for the renter: goods, inputs and repairs are theirs.
- A rented business cannot be sold, upgraded or re-skinned.
- The deposit goes back to the renter unless the business was badly worn.""",
    ),
    "seizure": dict(
        t="Seizure",
        s="When the City takes a business away.",
        b="""A business is seized in two cases.
- **No activity.** In any {{act_days}} days you need to buy {{act_buy}} units or sell {{act_sell}} units on the market — see [[activity-rule|Activity rule]].
- **A loan debt.** The loan is overdue and there has been no payment for {{credit_days}} days. Any payment clears the overdue status.
GRAM CITY puts a seized business up for sale. The sale first pays off the debt; the rest goes to the former owner.
> We remind you in the game and in Telegram 3 days before a seizure.""",
    ),
    "resources": dict(
        t="Resources",
        s="What is in the warehouse and how resources differ.",
        b="""The warehouse holds everything your businesses made and everything you bought.
[[table:weights]]
- Under each resource — what it is worth now.
- Tier-3 resources can be sold or switched on as a buff.
- A resource received as a reward is kept apart: it cannot be sold.""",
        show=["The warehouse: the space and the value of your resources."],
    ),
    "capacity": dict(
        t="Capacity and weights",
        s="How much fits into the warehouse.",
        b="""Warehouse space is limited. The capacity is the sum of the warehouses of all your businesses; a higher level gives a bigger warehouse.
[[table:weights]]
- Lots on the market take space too.
- Whatever does not fit spoils faster — see [[spoilage|Spoilage]].""",
        show=["Used and free warehouse space."],
    ),
    "warehouse-value": dict(
        t="Estimated warehouse value",
        s="What everything you hold is worth.",
        b="""Above the resource list is the estimated warehouse value: what all your resources would cost at current prices.
- Under each resource — its value.
- It is an estimate: the real price is what you sell for.""",
        show=["The estimated value of the whole warehouse."],
    ),
    "spoilage": dict(
        t="Spoilage at {{spoil_time}}",
        s="Every day part of the goods in the warehouse spoils.",
        b="""Every day at **{{spoil_time}} Moscow time** **{{spoil_in}}%** of the goods in the warehouse spoil, and **{{spoil_over}}%** of whatever is over the limit. It counts in whole units; tier-3 resources never spoil.
- Spoilage affects all resources the same way.
- Lots on the market do not spoil.
- The «Warehouse guard» booster protects the warehouse.
> Do not hoard — sell before {{spoil_time}}. We send a reminder in the evening.""",
        show=["The warehouse: what lies here spoils at {{spoil_time}}."],
    ),
    "boosters": dict(
        t='Boosters',
        s='Auto-shift, warehouse guard, repair all, ×2 XP — what they give.',
        b="""Boosters are switched on in Warehouse → Boosters. They cannot be sold.
[[table:boosters]]
- Gift tier-3 resources (for the tutorial, quests, City Pass; a hexagon icon and a name like «Neuro Core Booster») are here too: they can't be sold, only switched on as a buff, see [[t3-buffs|Tier-3 resource buffs]]. Your own tier-3 resources are on the warehouse.
- No more than two boosters and buffs work at the same time.
- You can hold up to 10 boosters (your own tier-3 resources from the warehouse don't count). If there's no room, take 50 $CITY (100 $CITY with VIP — Founder Pass or City Pass Premium) on the bonus balance instead of a new one, or free a slot and take it within 7 days — after that it's exchanged automatically. Boosters never switch on by themselves — only you activate them.
> Boosters are City Pass rewards: one on every level, more on the premium track.""",
        show=['The «Boosters» tab: what you have and what is active now.'],
    ),
    "t3-buffs": dict(
        t='Tier-3 resource buffs',
        s='What each tier-3 resource gives and how to switch it on.',
        b="""Every tier-3 resource can be switched on as a buff — a temporary effect on all your businesses.
[[table:t3buffs]]
1. A gift resource — Warehouse → Boosters. Your own — Warehouse → Resources → the resource's card.
2. Tap «Activate» next to the resource — 1 unit is used.
3. The buff lasts the time shown; the time left is under «Active now».
- Where to get them: tier-3 businesses produce them, players sell them on the market, City Pass gives them as rewards. One is free for the [[first-days|3-day plan]].
- A reward resource cannot be sold or spent on a business [[upgrade|upgrade]] — it can only be switched on as a buff.
- The same buff cannot run twice; no more than two boosters and buffs at the same time.
- All buffs, boosters and the patron stack only up to a limit: output at most ×1.30, raw-material use at least ×0.80, chance of double output at most 10%. When a business hits the limit, its card shows it.
> A resource never switches on by itself: it waits in the warehouse until you tap «Activate».""",
        show=['The «Boosters» tab: gift tier-3 resources and the «Activate» button.'],
    ),
    "buy": dict(
        t='Buy a resource',
        s='The order book, limit and market orders.',
        b="""Trading → «Trade» — a resource's order book. Choose the resource at the top.
1. Tap «Buy».
2. A **limit** order: enter a price — it buys everything offered at it or cheaper, the rest waits in the book. The money for the rest is frozen and comes back on cancel.
3. A **market** order: buys at once from the book — from the lowest price up; what is not found is not kept.
4. The amount is whole pieces; order value = price × amount, they recount each other.
5. «Max buy» counts your money and warehouse room.
- A trade is at the price of the order that was already in the book: if your limit is higher, the difference comes back at once.
- Payment: the bonus balance first, then the main one. «+» next to the balance — top up.
- You can buy once you own a business.""",
        show=['At the top — the resource, on the right — the book.', 'On the left — the order form.'],
    ),
    "sell": dict(
        t='Sell a resource',
        s='A sell order, price, tax, {{lot_hours}} hours.',
        b="""Trading → «Trade» → «Sell». The goods leave the warehouse at once and wait for a buyer in the book.
1. Choose the resource at the top.
2. A **limit** order: your price per piece (to the cent). If the book has buyers at this price or higher, part sells at once — at their price.
3. A **market** order: sells at once to the book's buyers — from the highest price down; what is not sold returns to the warehouse.
4. Enter the amount and tap «Sell». The tax and the net sum are above the button.
- Where the money goes: without a business or with a level-0 one — to the bonus account, whatever the buyer paid with. With a level-1+ business — in what the buyer paid with: main money to the main account, bonus to the bonus account, a mixed payment after tax in the same proportion.
[[table:taxes]]
> An order unsold after {{lot_hours}} hours returns to the warehouse. You set the price yourself — with a level-0 business too.""",
        show=['«Sell» — sell from the warehouse.'],
    ),
    "edit-lot": dict(
        t='My orders',
        s='Progress, cancel, trade history.',
        b="""Under the book — all your open orders, buy and sell.
- You see the price, how much is filled and what is frozen (money or goods).
- **«Cancel»** takes the order off: the rest of the money or goods comes back.
- The button to the right of «Orders» — your trade history.
- Sell orders: one per business you own (one without a business); buy orders: up to 10.
- Only an order that waits in the book takes a place. If every place is taken but a matching order is there, the trade still goes through at once; what was not bought or sold does not stay in the book.""",
        show=['Your orders: progress and «Cancel».'],
    ),
    "city-market": dict(
        t="The City on the market",
        s="What the City buys and when.",
        b="""The City Market is a safety net for newcomers and a thin market. It buys below and sells above the table price — trading with players pays more.
- The City buys **tier-1** resources only.
- It buys a newcomer's first sale almost at once.
- For everything the City buys from players it pays only to the bonus account — whatever the seller's business level. It buys at its buy price (the City's order in the book).
- Everything the City buys it puts back on the market.
- How much stock the City keeps depends on demand: the more daily sales and active sellers, the larger the stock, up to an overall ceiling.""",
    ),
    "tenders": dict(
        t="Tenders",
        s="A deal for daily supply.",
        b="""A tender is an order: «I need X units of a resource per day at this price».
1. Trading → «Contracts» → «Exchange»: players' open orders.
2. Send an offer. Without an answer it closes after 72 h.
3. If it is accepted, the resource goes out every day by itself and money comes in without lots (minus tax).
- «Purchases» — your orders, «Supplies» — your deals.
- Delivery: at the delivery hour the goods leave the supplier's warehouse and drive to you along the island's roads — {{dl_min}} to {{dl_max}} min depending on the route. Everyone sees the truck; only you and the supplier see its road.
- A truck on the road can be «Delivered now»: {{dl_speed}} $CITY per minute left (at least {{dl_fee}}). The buyer or the supplier can pay.
- A blackout happens only when the administration announces one (normally the city is lit). In a blackout a truck takes 1.5× as long through a dark district — it doesn't stop, it drives slower and its arrival time moves. If the cargo doesn't fit in the warehouse it waits at the gate and unloads by itself when there is room.
- Cargo waiting at the gate spoils like goods over the warehouse limit — {{spoil_over}}% a day — and is written off after 14 days at the gate.
- Paying for a delivery: the bonus balance first, then the main one. The 2-day deposit frozen at signing never pays deliveries.
> If resources or money run short, there are 24 hours to fix it; then the deal breaks with a penalty.""",
        show=["Open «Contracts».", "«Exchange» — players' open orders."],
    ),
    "contracts": dict(
        t="Cooperation contracts",
        s="Supply between businesses — and the patron's buff.",
        b="""A cooperation contract is a daily supply of a resource from one business to another for up to 90 days.
- The supplier sets the resource, the amount per day, the price and the term.
- Every delivery pays the sale tax of the resource's tier (tax buffs apply). A free (level 0) business can't offer supply contracts. A supplier left with no business is paid on the bonus balance.
- If the supplier is a tier-3 business, its buff works on the receiving business while the contract lasts.
- It can be cancelled at any time; what was delivered stays with the receiver.
- A contract feeds raw materials only to the businesses whose whole daily need its amount covers. You can name the businesses a contract serves: they get the raw materials first.""",
    ),
    "analytics": dict(
        t="Price analytics",
        s="Charts, trends, volumes.",
        b="""Analytics — price charts for every resource.
- Where it pays to sell and what is cheaper to buy.
- How much sells per day and how the price moves.
- Opened with the «Analytics» button on the «Businesses» screen.""",
        show=["Tap «Analytics» — the price charts open."],
    ),
    "taxes": dict(
        t="Taxes",
        s="Rates by tier and where the tax goes.",
        b="""Every resource sale pays a tax by the resource's tier. The administration sets the rates; the current ones are below.
[[table:taxes]]
- You see the net amount before you list a lot.
- A share of the tax ({{ref_pct}}% of the deal) goes to whoever invited the seller — the seller loses nothing.
- Tier-3 resource buffs can lower the trade fee.""",
    ),
    "deposit": dict(
        t="Top-up",
        s="How to put GRAM on the main account.",
        b="""1. Tap the balance → «Top up».
2. Link a wallet right in that window: Tonkeeper, Telegram Wallet or another.
3. Enter the amount (from {{deposit_min}} GRAM) and confirm the transfer in the wallet. **GRAM is the TON coin — send TON only.**
4. The money reaches the main account by itself, usually within a few minutes: 1 GRAM = {{city_per_gram}} $CITY.
- The game knows you by the wallet the transfer came from. Send only from the wallet linked to your account.
- Sent before linking the wallet? Link it — the transfer will be credited by itself.
- Have a promo code? Enter it in the same window, on the «Promo Code» tab.
> Nothing after 30 minutes? Write to [[support|support]] and send the link to the transfer.""",
        show=["Tap the balance — «Top up» is there."],
    ),
    "withdraw": dict(
        t="Withdrawal",
        s="What can be withdrawn and what it takes.",
        b="""Only the **main** account can be withdrawn; the bonus one cannot.
1. Tap the balance → «Withdraw».
2. Enter the amount (from {{withdraw_min}} GRAM) and confirm with a 2FA code or a Passkey.
3. The request is reviewed and sent to your wallet.
- The fee is {{withdraw_fee}}%. Through a player's bank it is faster, with the bank's own fee (up to {{instant_fee_max}}%).""",
        show=["Tap the balance — «Withdraw» is there."],
    ),
    "security": dict(
        t="Why 2FA and Passkey",
        s="Withdrawals need them — here is why.",
        b="""The withdrawal wallet is changed in the settings. Someone who gets into your account — your phone, e-mail or Telegram — could link their own.
- **2FA** — a code from an authenticator app.
- **Passkey** — a fingerprint or face on your device.
Without the code or Passkey a withdrawal does not go through.
- A new payout wallet or a new Passkey pauses withdrawals for 24 h, and you get a notification. Not you? Contact support right away.
> Support never asks for codes, passwords or a seed phrase.""",
        show=["Turn on 2FA — a code from an app.", "Or add a Passkey — a fingerprint or face."],
    ),
    "history": dict(
        t="Transaction history",
        s="Every purchase, sale, tax and reward.",
        b="""☰ menu → History — every operation with your balance.
- Filter by type: purchases, sales, taxes, rewards, top-ups, withdrawals.
- Each operation shows the amount, the account (main or bonus) and the time.""",
        show=["Filter by operation type."],
    ),
    "credit": dict(
        t="A loan secured by a business",
        s="Money now, part of the income pays it back.",
        b="""Take $CITY secured by a business — from the state or a player's bank. Part of your income in main money pays it back by itself; bonus income (including sales to the City) does not repay a credit.
- Only against a business of level 1 or higher, up to {{credit_max}}% of its value.
[[table:credit]]
- No payment for {{credit_days}} days (a bank sets its own term) — the loan is overdue and the rate doubles.
- {{credit_days}} more overdue days without a single payment — the business is seized. Any payment clears the overdue status.
- A seized business is sold; the loan and double interest are taken from the sale: a {{credit_rate}}% rate → loan × {{credit_back}}. The rest is yours.""",
        show=["The «Take a loan» button."],
    ),
    "banks": dict(
        t="Players' banks",
        s="GRAM Bank: loans and fast withdrawals from players.",
        b="""The owner of a GRAM Bank business is a bank.
- It lends to players at its own rate (no more than {{bank_rate_max}}%).
- It runs fast withdrawals with its own fee (up to {{instant_fee_max}}%).
- Only banks with durability of 50% or more work.""",
    ),
    "daily-login": dict(
        t="Daily login",
        s="The reward grows {{daily_days}} days in a row.",
        b="""Come every day — the reward grows: from {{daily_first}} to {{daily_last}} $CITY on day {{daily_days}}.
- To claim it, complete one goal of the day.
- Your referral link must also be in your Telegram profile bio: the bot checks it when you claim. The link for the bio is on the daily login card.
- Miss a day and the streak starts over. A streak shield saves one missed day.
- Rewards go to the bonus account.
- Away for {{cb_days}} days or more? A welcome-back gift waits on the «Tasks» screen: $CITY on the bonus account and spoilage protection for the warehouse. After {{cb_big_days}} days the gift is bigger and comes with a streak shield.""",
        show=["The daily login card."],
    ),
    "quests": dict(
        t="Tasks and goals",
        s="The newcomer path, daily and weekly goals.",
        b="""- **Newcomer path** — 7 goals in a row: business, shift, purchase, lot, sale, repair, upgrade.
- **Daily goals** — 3 every day, **weekly goals** — 3 more.
- Progress counts by itself — just tap «Claim».
- Rewards go to the bonus account and City Pass XP. All weekly goals earn a streak shield.""",
        show=["Goals of the day."],
    ),
    "partner-tasks": dict(
        t="Partner tasks",
        s="Subscriptions and actions with partners — for $CITY and skins.",
        b="""Tasks → «Partners»: subscribe to a channel, open a partner's app and more.
- The reward is $CITY on the bonus account, sometimes a skin.
- Some tasks need a connected Telegram.
- Sometimes the «Tasks» screen also has ad tasks: watch a video or do an advertiser's task. The reward is $CITY on the bonus account; the number per day is limited.""",
        show=["The partner tasks tab."],
    ),
    "city-pass": dict(
        t="City Pass",
        s="A season of {{pass_levels}} levels: XP and rewards.",
        b="""City Pass is a season of {{pass_levels}} levels.
- XP comes from daily and weekly goals, shifts, repairs, sales to players and the login streak.
- **Free track** — a reward on every level: boosters, tier-3 resources, shields.
- **Premium** — extra rewards on levels 1, 5, 10…; bought from the main account.
- Premium makes your **warehouse ×{{pass_storage}}** for the season and the days after it while rewards can be claimed. Premium rewards may include ordinary resources: they go straight to the warehouse, so you need free space.
- Take rewards with the «Claim» button.""",
        show=["Your level and season XP."],
    ),
    "referrals": dict(
        t="Referrals",
        s="Invite friends — get part of the tax on their sales.",
        b="""The 👥 button at the top of «Businesses» holds your link.
- A friend plays via your link — you get {{ref_pct}}% of the amount of their market sales.
- It is part of the tax: your friend loses nothing.
- The list of invited friends and what they brought is there too.
- From time to time there is a referral contest: a reward for every active friend and prizes for the top three. The terms, the table and the time left are in the contest window, which opens by itself.""",
        show=["Tap 👥 — your link and your friends open."],
    ),
    "chat": dict(
        t="Chat",
        s="The common chat and the alliance chat.",
        b="""The common chat of all players and your alliance's chat.
- Arrange deals and share tips.
- Any message can be translated with a button.
- Do not follow strangers' links and never share codes — see [[safety|Safety]].""",
        show=["Chat channels: common and alliance."],
    ),
    "leagues": dict(
        t="Leagues",
        s="A weekly contest among equals.",
        b="""Every week you are in a group of players of equal strength.
- Points for goals, shifts, repairs, sales (to players and the City) and the login streak.
- The best move up: Bronze → Silver → Gold → Platinum → Diamond.
- **‹ ›** — other leagues, **«Whole division»** — all players, search and friends.
- Weekly rewards — $CITY on the bonus account and streak shields.
> Sales between linked accounts (one device) do not count.""",
        show=["Browse leagues with the arrows.", "The ratings switch."],
    ),
    "alliances": dict(
        t="Alliances",
        s="Teams of players: treasury, chat, levels.",
        b="""An alliance is a team of players: a shared treasury, a chat, levels.
- You can join at once — open, by request or by invitation.
- To create one: City Pass level {{alliance_level}}, a business and {{alliance_cost}} $CITY.
- Alliance XP is 10% of members' City Pass XP (at most {{axp_cap}} a day from one player); you lose nothing. XP raises the alliance's level.
- «Alliance XP of the week» — how much XP the alliance earned since Monday (MSK); on Monday it starts from zero.
- Levels: 10 → 100 places (+10 a level). Bonuses for every member: warehouse +5% (lvl 2), repair −5% (lvl 3), production +3% (lvl 4; +5% at lvl 10), market sale tax −1 pt (lvl 5).
- Open any alliance from the list: members, how much XP each brought, bonuses — then join or apply right there.
- If you leave an alliance yourself, all your businesses produce {{leave_step}}% less for {{leave_days}} days. Every new exit during that time adds {{leave_step}}% more and restarts the days. At −{{leave_max}}% you can't join an alliance, send a request or create your own until the time is over. Being removed, or the alliance being disbanded, costs nothing.
- Payouts from the treasury go to the bonus account.""",
        show=["The «Alliance» tab."],
    ),
    "leaderboard": dict(
        t="Leaderboard",
        s="Top players by balance, income, businesses and trading.",
        b="""The leaderboard is the top of players. Sort:
- by balance, by income, by number of businesses, by number of plots, by trading volume.
- Your place shows at the bottom of the list.""",
    ),
    "profile": dict(
        t="Player profile",
        s="Stats, alliance, Founder Pass.",
        b="""Tap your avatar — your profile opens: stats, alliance, City Pass level.
- Other players' profiles open from the chat and the ratings.""",
        show=["Your profile."],
    ),
    "activity-rule": dict(
        t="Activity rule",
        s="The City takes businesses from those who do not trade.",
        b="""In any **{{act_days}} days** you need to **buy {{act_buy}} units** or **sell {{act_sell}} units** on the market — one of the two is enough.
- If 3 days are left before a seizure, we remind you in the game and in Telegram.
- Below — your numbers for the last {{act_days}} days.""",
    ),
    "zero-limits": dict(
        t="Level-0 limits",
        s="What you cannot do while the business is level 0.",
        b="""While you hold a level-0 business:
- you cannot buy another business or take a loan;
- sales money goes to the bonus account;
- you cannot sell the business or rent it out;
- another player can buy it at the map price ×{{zero_mult}}.
Upgrading to level 1 lifts all limits.""",
    ),
    "safety": dict(
        t="Safety and scams",
        s="How not to lose your account and money.",
        b="""- Support **never** asks for 2FA codes, passwords or a seed phrase.
- Do not follow links from private messages «from the administration».
- Turn on 2FA or a Passkey — withdrawals need them.
- Deal only through the market and tenders: «send me money and I will send the resource» is a scam.
> A suspicious message — report it in the chat or write to support.""",
    ),
    "faq": dict(
        t="FAQ",
        s="Short answers to the main questions.",
        b="""# Why did my goods disappear?
Every day at {{spoil_time}} Moscow time part of the goods spoils — see [[spoilage|Spoilage]]. An unsold lot returns to the warehouse after {{lot_hours}} hours.
# Why is my business not producing?
No shift, no inputs or durability at 0%.
# Why can't I withdraw bonuses?
The bonus account is spent only in the game.
# Why didn't the City buy my lot?
The City buys tier 1 only and only at or below its price.
# Where did my free business go?
The {{lease_days}}-day lease ended without an upgrade, or another player bought it.
# Why didn't my weekly game prize arrive?
Prizes of places 1–5 arrive on Monday at 00:00 MSK on the bonus balance. Place N is paid only if the game's rating has at least 2×N players. The rating counts your best game played with an attempt — training does not count. More — [[games|Games]].
# Why did a game give no XP?
Only games with a reward (with an attempt) give XP; training gives none. Game XP per day is limited — once it is reached, come back tomorrow.
# Why does the game say the city is very busy?
The server is busy. Nothing was done and nothing was charged — try again in a few seconds.
# Why aren't all spots on the map for sale?
They open in batches as the open ones are taken — see [[districts|Districts and spots for sale]].""",
    ),
    "glossary": dict(
        t="Glossary",
        s="Game words in plain language.",
        b="""= Alliance | A team of players with a treasury and chat
= Bonus account | Game rewards: spent in the game, cannot be withdrawn
= Buff | A temporary bonus: more goods or lower costs
= Booster | A temporary effect: auto-shift, warehouse guard and more
= Escrow | Money frozen for a deal
= GRAM | The TON coin in the game
= Lot | Your listing of a resource on the market
= Main account | Money you can top up and withdraw
= Patron | A tier-3 business whose buff works on its contract partners
= Seizure | The City takes a business for inactivity or debt
= Shift | {{shift_hours}} hours while a business produces and wears
= Spoilage | The daily loss of part of the goods at {{spoil_time}} Moscow time
= Stake a claim | Take a free level-0 business for {{lease_days}} days
= Buy price | The price at which the City buys a resource; the same for every player
= Tender | An order for the daily supply of a resource
= Tier | A group of businesses and resources: 1, 2 or 3
= $CITY | The game currency: 1 GRAM = {{city_per_gram}} $CITY""",
    ),
    "support": dict(
        t="Support",
        s="Willy GRAM and live agents.",
        b="""☰ menu → Help — the support chat.
- **Willy GRAM** answers first — an assistant working from the answer base. It checks your account and sends a link to the article.
- A person joins when needed.
- Write in your language — the answer comes in it too.
- Have an idea for the game? ☰ menu → Roadmap → «Suggest an idea»: the team will see it.
> Support never asks for codes or a seed phrase.""",
        show=["The ☰ menu — «Help» is there."],
    ),
    "season": dict(
        t="Season",
        s="A contest lasting several weeks, with a prize pool.",
        b="""While a season is on, the «Season» button appears on the «Businesses» screen. It shows the table, your place, the prizes and the time left.
- **Points** come from actions paid from the **main** account: buying resources, selling resources to players, repairs, upgrades, buying a business from the City, speeding up a delivery, a record in the games. What counts this season and how many points it gives is in «Season rules».
- Whatever is paid from the bonus account, and sales to the City, give no points.
- **The prize pool** grows with players' payments during the season. Each prize place gets its share of the pool on the main account; some places also get a skin.
- A prize needs a minimum number of points — it is stated in the rules.
- **Friends.** If the season has this on, you also get points for invited friends who met the conditions.
> Deals between accounts on one device do not count. After the end the administration checks the results, then the prizes arrive.""",
    ),
    "blackout": dict(
        t='Island blackout',
        s='The island goes dark — players light the districts together by handing in resources.',
        b="""Now and then GRAM island goes dark for {{bo_hours}} hours. Each of the 4 districts has its own list of resources the grid needs.
1. Open «Blackout» — from the strip at the top of the screen or from the business menu. Your district is marked «your district».
2. Pick a district and press «Give»: the resource goes from your warehouse into the grid.
3. Not enough of your own — buy on the market or sign a contract with a player who produces it.
- A district lights up by itself as soon as it has everything. Everyone who gave gets {{bo_reward}}% of the value as bonus $CITY plus City Pass XP.
- The district's top {{bo_top}} suppliers go on the tower, and their buildings get a gold frame on the map. The district gets +{{bo_lit}}% production for {{bo_lit_days}} days.
- Out of time: the district stays dark, its production is −{{bo_fail}}% for {{bo_fail_days}} days, and givers get {{bo_refund}}% of the value back.
> «Island lit N%» is how much of everything the island needs has been handed in. Production does not depend on this number.""",
    ),
    "games": dict(
        t='Games',
        s='9 mini-games: City Pass XP and weekly $CITY prizes.',
        b="""The **«Games»** button is on the «Businesses» page, under «Tasks». Inside are 9 games: Snake, 2048, Shooter, Racing, Basketball, Skyscraper, Memory, Quick math and Tic-tac-toe.
- **Games with a reward.** Each game has {{gm_attempts}} attempts; a new one comes every {{gm_regen}} h. Such a game gives City Pass XP: the better the result, the more XP. Sometimes, to collect the XP, you need to watch a short ad after the game; if there is no ad right now, the XP is credited without it.
- **Training.** Out of attempts — keep playing: no XP and not rated.
- **Weekly rating.** Every game has its own rating — by your **best** result of the week, not the sum. A week runs from Monday 00:00 to Sunday 23:59 MSK.
- **Prizes.** On Monday at 00:00 MSK places 1–5 of every game get $CITY on the bonus balance: {{gm_prizes}}. Place N is paid when the game's rating has at least 2×N players (with 6 players — places 1–3). Of accounts on one device only one gets a prize.
- **A record from training.** Beat your weekly record in training — within 15 minutes you can rate it for {{gm_record}} $CITY (bonus balance first). It gives no XP.
> A tie — whoever set the result earlier is higher. The weekly prize comes with a notification and is shown in «Transaction history».""",
    ),
}
