"""One fictional island. No live balances, network, random clock or writes to game configuration."""
from collections import Counter, deque
from dataclasses import dataclass, field
from random import Random

from market_maker import stock_target

from .config import (
    BOOK, CAP, CITY, G, MAKER, MIN_WITHDRAW, PRICE, RES, SEED, SLOTS, T3_CAP, TAX, TIER,
    TRADE_BP, WEIGHT, WITHDRAW_BP, Recipe, select_slots, warehouse_spoilage,
)

BP = 10_000
T3 = tuple(r for r in RES if TIER[r] == 3)
RATE_SMOOTHING = 0.3  # weight of yesterday's sales in the owner's estimate of daily sales
SAFETY = 1.65  # safety stock, standard deviations of demand over the cover period (about 95% service)


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str = "base"
    players: int = 10_000
    fill: int = 100
    levels: str = "mixed"
    activity: int = 80
    demand: int = 100  # percent of final demand
    production: int = 100
    inputs: int = 100
    vr_supply: int = 100
    vr_inputs: int = 100
    city_limit: int = 100
    city_reserve: int = 0  # GRAM, finite initial cash
    city_daily: int = 2
    food_sink: bool = False
    upgrade_cost: int = 100
    upgrade_material: int = 100
    fee_bp: int = TRADE_BP
    deposit: int = 30_000  # microGRAM per player per day
    withdrawal_shock: bool = False
    no_buyers: bool = False
    zero_pair: bool = False
    bootstrap: bool = False
    bonus_attempts: int = 1  # per ten users
    linked: int = 1  # accounts per identified beneficiary
    price_attack: bool = False
    floating_price: bool = False
    rent_bp: int = 0
    listed: bool = True  # owners keep their stock on the market; False: goods go back to the warehouse at night
    probe_type: str = ''
    probe_level: int = 1
    seed: int = SEED

    def __post_init__(self):
        if self.probe_type and ((self.probe_type, self.probe_level) not in BOOK
                                or self.players < len(SLOTS) or self.fill != 100):
            raise ValueError("A local probe needs one owner per plot on a complete map")
        if self.levels not in ("mixed", *(f"L{level}" for level in range(1, 11))):
            raise ValueError("Invalid level")
        if not (0 <= self.activity <= 100 and 0 <= self.fee_bp < BP - max(TAX.values())):
            raise ValueError("Invalid activity or market fee")
        if min(self.inputs, self.production, self.vr_inputs, self.vr_supply, self.linked) <= 0:
            raise ValueError("Invalid multiplier")
        if min(self.city_reserve, self.city_daily, self.city_limit, self.deposit,
               self.demand, self.bonus_attempts, self.upgrade_cost, self.upgrade_material, self.rent_bp) < 0:
            raise ValueError("Negative scenario coefficient")


@dataclass(slots=True)
class Account:
    uid: int
    real: int
    bonus: int = 0
    storage: int = 0
    occupied: int = 0
    goods: dict = field(default_factory=dict)
    incoming: Counter = field(default_factory=Counter)
    pnl_real: int = 0
    pnl_bonus: int = 0
    sold: Counter = field(default_factory=Counter)
    sold_before: Counter = field(default_factory=Counter)
    rate: dict = field(default_factory=dict)  # smoothed daily sales per resource
    spread: dict = field(default_factory=dict)  # smoothed squared deviation of daily sales
    on_market: bool = False  # the whole stock is listed; lots never spoil (warehouse_spoilage)

    def pay(self, total):
        if total < 0 or self.real + self.bonus < total:
            raise ArithmeticError("Unfunded debit")
        promo = min(self.bonus, total)
        cash = total - promo
        self.bonus -= promo
        self.real -= cash
        self.pnl_real -= cash
        self.pnl_bonus -= promo
        return cash, promo

    def remove(self, r, qty):
        self.goods[r] -= qty
        self.occupied -= WEIGHT[r] * qty
        if self.goods[r] < 0:
            raise ArithmeticError("Oversold resource")


@dataclass(slots=True)
class Plot:
    owner: Account
    recipe: Recipe
    remainder: int = 0


def sale_split(real, bonus, tax_bp, fee_bp):
    """Integer equivalent of proportional settlement. Rounding stays in the tax line."""
    keep = BP - tax_bp - fee_bp
    if min(real, bonus, tax_bp, fee_bp, keep) < 0:
        raise ValueError("Invalid settlement")
    return real * keep // BP, bonus * keep // BP, real * fee_bp // BP


class PriceIndex:
    """Experimental 7-day reference. Price and weight in integers, daily cap 5%."""
    def __init__(self, base):
        self.base = self.price = base
        self.days = deque(maxlen=7)
        self.rejected = 0
        self.estimated = True

    def close(self, trades):
        valid = []
        for price, qty, buyer, seller, linked in trades:
            if buyer == seller or linked or qty < 1 or not self.base // 2 <= price <= self.base * 2:
                self.rejected += 1
            else:
                valid.append((price, qty))
        self.days.append(valid)
        levels = sorted(item for day in self.days for item in day)
        volume = sum(q for _, q in levels)
        self.estimated = volume < 5
        target = self.base
        if not self.estimated:
            total = 0
            for price, qty in levels:
                total += qty
                if total * 2 >= volume:
                    target = price
                    break
        # The indicated base is approached gradually even on the first illiquid day.
        self.price = min(self.price * 105 // 100, max((self.price * 95 + 99) // 100, target))
        return self.price


class Island:
    """Daily events with one-day production batches and an inventory carried overnight."""
    def __init__(self, scenario):
        self.s = s = scenario
        self.day = 0
        slots = select_slots(s.players, s.fill, s.seed)
        n = min(len(slots), s.players)
        self.owners = [Account(i, 5 * G) for i in range(n)]
        self.visitors = s.players - n
        self.cohort = Account(-1, G * self.visitors)
        self.probe = None
        self.plots = []
        self.start = Counter()
        self.by_type = Counter()
        rng = Random(s.seed)
        for i, slot in enumerate(slots):
            level = (rng.choice((1, 1, 1, 1, 1, 2, 2, 3, 5, 10))
                     if s.levels == "mixed" else int(s.levels[1:]))
            key = SLOTS[slot]
            probe = key == s.probe_type and self.probe is None
            rec = BOOK[key, s.probe_level if probe else level]
            owner = self.owners[i % n]
            if probe:
                self.probe = owner
            owner.real += 3 * (BOOK[key, 10].input_cost if probe else rec.input_cost)
            owner.storage += rec.capacity
            r = rec.output
            qty = 0 if probe or (s.zero_pair and r in ("chips", "repair_kits")) else rec.units
            owner.goods[r] = owner.goods.get(r, 0) + qty
            owner.occupied += qty * WEIGHT[r]
            self.plots.append(Plot(owner, rec))
            self.start[r] += qty
            self.by_type[r] += 1
        self.initial_levels = Counter(b.recipe.level for b in self.plots)
        self.user_cap = max(Counter(b.owner.uid for b in self.plots).values())
        self.t3_cap = max(Counter(b.owner.uid for b in self.plots if b.recipe.output in T3).values(), default=0)
        if self.user_cap > CAP or self.t3_cap > T3_CAP or any(o.occupied > o.storage for o in self.owners):
            raise ArithmeticError("Invalid opening allocation")
        self.city = Account(-2, s.city_reserve * G)
        self.cash_open = self.city.real + self.cohort.real + sum(o.real for o in self.owners)
        self.city_stock = Counter()
        self.city_sales = deque(maxlen=max(1, int(MAKER.get("demand_window_days") or 7)))
        self.counters = Counter()
        self.traded = set()
        self.prices = PRICE.copy()
        self.index = {r: PriceIndex(PRICE[r]) for r in RES}
        self.totals = {r: Counter() for r in RES}
        self.stock = self.start.copy()
        self.cash_check = 0
        self.bonus_check = 0

    def funding(self):
        s, c = self.s, self.counters
        # One claim per verified group, plus a global budget of 20% of accounts per day.
        requests = s.players * s.bonus_attempts // 10
        issued = min(requests, s.players // s.linked, s.players // 5)
        c["claims"] += requests
        c["rejected_claims"] += requests - issued
        reward = 20_000
        c["bonus_issued"] += issued * reward
        c["deposits"] += s.players * s.deposit
        shock = s.withdrawal_shock and self.day == 7
        owner_grants = (issued * len(self.owners) + s.players // 2) // s.players
        for a in (*self.owners, self.cohort):
            users = self.visitors if a is self.cohort else 1
            a.real += s.deposit * users
            if a is self.cohort:
                grants = issued - owner_grants
            else:
                grants = int((a.uid + self.day * 37) % len(self.owners) < owner_grants)
            a.bonus += reward * grants
            if users and (shock or self.day % 30 == 0):
                amount = a.real * (95 if shock else 15) // 100
                if amount >= users * MIN_WITHDRAW:
                    fee = amount * WITHDRAW_BP // BP
                    a.real -= amount
                    c["withdrawn"] += amount - fee
                    c["withdraw_fees"] += fee
                    c["income"] += fee

    def charge(self, a, cost, kind):
        real, promo = a.pay(cost)
        c = self.counters
        c[kind] += real
        c["income"] += real
        c["burn"] += promo

    def settle(self, buyer, seller, r, qty, unit_price):
        cash, promo = buyer.pay(qty * unit_price)
        real, bonus, fee = sale_split(cash, promo, TAX[r], self.s.fee_bp)
        seller.real += real
        seller.bonus += bonus
        seller.pnl_real += real
        seller.pnl_bonus += bonus
        seller.sold[r] += qty
        d = self.flow[r]
        d["receipts_real"] += real
        d["receipts_bonus"] += bonus
        c = self.counters
        c["income"] += cash - real
        c["tax"] += cash - real - fee
        c["fees"] += fee
        c["burn"] += promo - bonus
        d["p2p"] += qty
        d["turnover"] += cash + promo
        c["turnover_real"] += cash
        c["turnover_bonus"] += promo
        c["fills"] += 1
        self.traded.add(seller.uid)
        seller.remove(r, qty)
        self.available[r] -= qty

    def prepare(self, owner, needs):
        """One all-or-none order for a complete recipe. No partial charges on failure."""
        plan = []
        cash = city_due = 0
        for r, qty in needs:
            own = min(owner.goods.get(r, 0), qty)
            p2p = min(self.available[r], qty) - own
            city = qty - own - p2p
            if city and (city > self.city_stock[r] or r not in MAKER["sell_resources"]):
                return None, "scarce"
            city_due += city * self.city_ask[r]
            cash += p2p * self.prices[r]
            plan.append((r, own, p2p, city))
        if self.s.no_buyers:
            return None, "closed"
        if city_due > owner.real or cash + city_due > owner.real + owner.bonus:
            return None, "funds"
        return (plan, cash + city_due), None

    def execute(self, owner, plan):
        for r, own, qty, city in plan:
            if own:
                owner.remove(r, own)
                self.flow[r]["internal"] += own
                self.available[r] -= own
            if city:
                cost = city * self.city_ask[r]
                owner.real -= cost
                owner.pnl_real -= cost
                self.city.real += cost
                self.counters["city_revenue"] += cost
                self.city_stock[r] -= city
                self.flow[r]["city_sell"] += city
            sellers = self.orders[r]
            while qty:
                seller = sellers[0]
                take = min(seller.goods[r], qty)
                if take:
                    if seller is owner:
                        raise ArithmeticError("Self trade")
                    self.settle(owner, seller, r, take, self.prices[r])
                    qty -= take
                if not seller.goods[r]:
                    sellers.popleft()

    def upgrade(self, plot):
        a, rec = plot.owner, plot.recipe
        if rec.level == 10:
            return
        step = BOOK[rec.key, rec.level + 1]
        r = step.step_material
        units = (step.step_units * self.s.upgrade_material + 99) // 100
        cost = (step.step_cash * self.s.upgrade_cost + 99) // 100
        self.flow[r]["upgrade_need"] += units
        self.counters["upgrade_attempts"] += 1
        order, reason = self.prepare(a, [(r, units)])
        if reason or order[1] + cost > a.real + a.bonus:
            return
        self.execute(a, order[0])
        self.charge(a, cost, "upgrade_cash")
        self.flow[r]["upgrade_used"] += units
        self.counters["upgrades"] += 1
        a.storage += step.capacity - rec.capacity
        plot.recipe = step

    def produce(self, plot):
        rec, a, s = plot.recipe, plot.owner, self.s
        r = rec.output
        d = self.flow[r]
        d["attempts"] += 1
        needs = rec.inputs
        if s.bootstrap and r == "chips" and self.day == 1:
            # One-time alternative recipe: replace kits with equal table value in scrap.
            needs = tuple(("scrap", (PRICE[k] * q + PRICE["scrap"] - 1) // PRICE["scrap"])
                          if k == "repair_kits" else (k, q) for k, q in needs)
        if s.inputs != 100 or s.vr_inputs != 100:
            needs = tuple((k, (q * s.inputs * (s.vr_inputs if k == "vr_experience"
                                              and rec.key in ("dex", "arena") else 100) + BP - 1) // BP)
                          for k, q in needs)
        output, carry = divmod(rec.units * s.production * (s.vr_supply if r == "vr_experience" else 100)
                               + plot.remainder, BP)
        run = self.restock(a, r, output) if output else output
        if output and not run:
            # Yesterday's sales are covered by the unsold stock: no raw purchase for goods nobody buys.
            d["unsold"] += 1
            return
        repair, wear = rec.repair, rec.wear_pct
        if run < output:
            # The owner stops the line once tomorrow's listing is made. Inputs round up, wear scales down.
            needs = tuple((k, (q * run + output - 1) // output) for k, q in needs)
            repair, wear = repair * run // output, wear * run / output
            output, carry = run, plot.remainder
        for k, qty in needs:
            self.flow[k]["input_need"] += qty
        d["planned"] += output
        order, reason = self.prepare(a, needs)
        if reason:
            d[reason] += 1
            return
        plan, bill = order
        rent = BOOK[rec.key, 1].step_cash * s.rent_bp // BP
        if bill + repair + rent > a.real + a.bonus:
            d["funds"] += 1
            return
        room = a.storage - a.occupied + sum(own * WEIGHT[k] for k, own, _, _ in plan)
        # Both raw materials and output must fit, including a same-owner allocation.
        if max(sum(q * WEIGHT[k] for k, q in needs), output * WEIGHT[r]) > room:
            d["full"] += 1
            return
        before = a.real
        self.execute(a, plan)
        d["input_real"] += before - a.real
        before = a.real
        self.charge(a, repair, "repair")
        if rent:
            self.charge(a, rent, "rent")
        d["service_real"] += before - a.real
        for k, qty in needs:
            self.flow[k]["input_used"] += qty
        a.incoming[r] += output
        a.occupied += output * WEIGHT[r]
        plot.remainder = carry
        d["made"] += output
        d["worked"] += 1
        d["input_cost"] += bill
        d["service"] += repair + rent
        d["wear_pct"] += wear

    def restock(self, a, r, output):
        """Units an owner makes today: the listing covers the expected sales until the next batch arrives.

        A base-stock rule. The owner smooths past daily sales (`Account.rate`, `Account.spread`). A batch made today
        reaches buyers tomorrow and the next working day comes in 1/p days on average (p is the daily chance that the
        owner runs the plot, the gap is geometric). The listing plus the batch covers the expected sales of those
        1 + 1/p days plus a safety stock of SAFETY deviations of the demand over that time, the random gap included.
        Stock still listed is subtracted before raw materials are bought: no purchases for goods nobody buys.
        Without sales history the owner makes a full day only on an empty listing (cold start); an empty listing after
        sales means demand may exceed the listing, so it is a full day as well."""
        stock = a.goods.get(r, 0)
        rate = a.rate.get(r)
        if not rate:
            return 0 if stock + a.incoming[r] else output
        if not stock:
            return output
        cover = 1 + 1 / self.chance
        gap = (1 - self.chance) / self.chance ** 2  # variance of the number of days until the next batch
        target = rate * cover + SAFETY * (a.spread.get(r, 0) * cover + rate * rate * gap) ** 0.5
        return max(0, min(output, round(target - stock - a.incoming[r])))

    def consume(self, rng, elasticity):
        """Synthetic external demand for consumable T3 goods. No bonus-to-cash redemption."""
        if not self.visitors:
            return
        target = self.visitors * self.s.activity * self.s.demand * elasticity / (BP * BP * 100)
        for r in T3:
            need = int(target / len(T3) + rng.random())
            self.flow[r]["final_need"] += need
            qty = min(need, self.available[r], (self.cohort.real + self.cohort.bonus) // self.prices[r])
            if qty and not self.s.no_buyers:
                order, reason = self.prepare(self.cohort, [(r, qty)])
                if not reason:
                    self.execute(self.cohort, order[0])
                    self.flow[r]["buff_sink"] += qty

    def buyback(self, owners):
        """City bid for residual goods, paid only in bonus (owner decision 20.12.2026): no real money leaves the City.

        Bounded by the daily bonus cap, the stock target of market_maker.stock_target and the per-player caps.
        Optional separate NPC consumption of food on the same terms."""
        s = self.s
        self.city_sales.append(Counter({r: d["city_sell"] for r, d in self.flow.items() if d["city_sell"]}))
        ceiling = MAKER["bonus_daily_cap_city"] * (G // CITY) * s.city_limit // 100
        left = ceiling
        if s.no_buyers or not left:
            return
        sellers = Counter(r for a in owners for r, q in a.goods.items() if q)
        cap = {r: int(stock_target(MAKER, r, sum(c[r] for c in self.city_sales) / len(self.city_sales),
                                   sellers[r])["target"] * s.city_limit / 100)
               for r in MAKER["buy_resources"]}
        floor = int(MAKER["inventory_cap_units"] * s.city_limit / 100)  # food sink: NPC use, not City stock
        share = ceiling * MAKER.get("max_player_share_pct", 100) // 100
        bid = {r: round(p * (100 - MAKER["buy_discount_pct"]) / 100) for r, p in PRICE.items()}
        c = self.counters
        for a in owners:
            spent = units = 0
            for r, stock in a.goods.items():
                food = s.food_sink and r == "profit_ton"
                if not stock or (not food and r not in MAKER["buy_resources"]):
                    continue
                q = min(stock, cap.get(r, floor) - self.city_stock[r], left // bid[r],
                        MAKER["player_daily_cap_units"] - units, (share - spent) // bid[r])
                if food:
                    q = min(q, 8 - self.flow[r]["npc_sink"])
                if q <= 0:
                    continue
                paid = q * bid[r]
                _, net, _ = sale_split(0, paid, TAX[r], 0)
                a.bonus += net
                a.pnl_bonus += net
                a.sold[r] += q
                a.remove(r, q)
                self.available[r] -= q
                c["bonus_issued"] += paid
                c["burn"] += paid - net
                c["city_bonus_spend"] += paid
                d = self.flow[r]
                d["receipts_bonus"] += net
                d["city_buy"] += q
                if food:
                    d["npc_sink"] += q
                else:
                    self.city_stock[r] += q
                units += q
                spent += paid
                left -= paid

    def close_storage(self):
        self.stock = Counter()
        cfg = warehouse_spoilage.DEFAULTS
        for a in self.owners:
            for r, qty in a.incoming.items():
                a.goods[r] += qty
            a.incoming.clear()
            if a.occupied > a.storage:
                raise ArithmeticError("Warehouse overflow")
            # Lots on the market never spoil (warehouse_spoilage.plan). An owner who lists the stock in the morning
            # and the day's batch as it comes out has nothing in the warehouse at 21:00. The opening stock and the
            # `listed=False` stress case stay in the warehouse and lose 10% a night.
            if cfg["enabled"] and a.occupied and not a.on_market:
                if len(a.goods) == 1:
                    r, n = next(iter(a.goods.items()))
                    dec = {} if TIER[r] == 3 else {r: min(n, max(int(cfg["min_units"]),
                                                                 int(n * cfg["in_pct"] / 100 + 1e-9)))}
                else:
                    plan = warehouse_spoilage.plan(a.goods, a.storage, 0, cfg)
                    dec = {r: int(n) for r, n in plan["dec"].items()} if plan else {}
                for r, qty in dec.items():
                    a.remove(r, qty)
                    self.flow[r]["spoilage"] += qty
            used = 0
            for r, qty in a.goods.items():
                self.stock[r] += qty
                used += qty * WEIGHT[r]
            if a.occupied != used or used < 0:
                raise ArithmeticError("Storage drift")

    def close_books(self, opening):
        c = self.counters
        c["infra"] += 100_000 + 50 * self.s.players + 100 * (c["fills"] - self.open_fills)
        accounts = (*self.owners, self.cohort)
        wallets = sum(a.real for a in accounts)
        bonuses = sum(a.bonus for a in accounts)
        self.cash_check = self.cash_open + c["deposits"] - c["withdrawn"] - wallets - self.city.real - c["income"]
        self.bonus_check = c["bonus_issued"] - c["burn"] - bonuses
        if (self.cash_check or self.bonus_check or self.city.real < 0
                or any(a.real < 0 or a.bonus < 0 for a in accounts)):
            raise ArithmeticError("Currency drift")
        for r, d in self.flow.items():
            lost = d["spoilage"] + d["input_used"] + d["buff_sink"] + d["npc_sink"] + d["upgrade_used"]
            if opening[r] + d["made"] != self.stock[r] + self.city_stock[r] + lost:
                raise ArithmeticError(f"Resource drift {r} day {self.day}")
            if d["worked"] + d["scarce"] + d["funds"] + d["full"] + d["closed"] + d["unsold"] != d["attempts"]:
                raise ArithmeticError("Unclassified production outcome")
            self.totals[r].update(d)
            trades = [(self.prices[r], d["p2p"], 1, 2, False)] if d["p2p"] else []
            if self.s.price_attack:
                trades.extend([(PRICE[r] * 2, 99999, 1, 1, False), (PRICE[r] // 2, 99999, 1, 2, True),
                               (PRICE[r] * 99, 99999, 3, 4, False), (PRICE[r], 0, 3, 4, False)])
            reference = self.index[r].close(trades)
            if self.s.floating_price:
                demand = d["input_need"] + d["final_need"] + d["upgrade_need"]
                # Ask/bid formation is a hypothesis, not a game setting.
                move = 102 if demand > d["made"] else (98 if demand < d["made"] else 100)
                self.prices[r] = min(PRICE[r] * 13 // 10, max(PRICE[r] * 7 // 10, reference * move // 100))

    def step(self):
        self.day += 1
        s = self.s
        self.flow = {r: Counter() for r in RES}
        self.open_fills = self.counters["fills"]
        self.funding()
        self.opening_stock = self.stock.copy()
        self.opening_city = self.city_stock.copy()
        opening = self.stock + self.city_stock
        self.available = self.stock.copy()
        self.city_ask = {r: round(p * (100 + MAKER["sell_markup_pct"]) / 100) for r, p in PRICE.items()}
        self.orders = {r: deque() for r in RES}
        rng = Random(s.seed + self.day * 1009)
        owners, plots = self.owners.copy(), self.plots.copy()
        rng.shuffle(owners)
        rng.shuffle(plots)
        for a in owners:
            for r in set(a.sold) | set(a.rate):
                q = a.sold[r]
                if r in a.rate:
                    gap = q - a.rate[r]
                    a.spread[r] = (1 - RATE_SMOOTHING) * (a.spread.get(r, 0) + RATE_SMOOTHING * gap * gap)
                    a.rate[r] += RATE_SMOOTHING * gap
                else:
                    a.rate[r] = q
            a.sold_before, a.sold = a.sold, Counter()
        for a in owners:
            for r, qty in a.goods.items():
                if qty:
                    self.orders[r].append(a)
                    self.counters["listed"] += 1
            a.on_market = s.listed
        elasticity = max(0, BP - s.fee_bp * 2)
        self.chance = max(1, s.activity * elasticity // 100) / BP
        for plot in plots:
            if rng.randrange(BP) < s.activity * elasticity // 100:
                self.produce(plot)
        if s.levels == "mixed" and not s.probe_type and self.day % 7 == 0:
            for plot in plots:
                if rng.randrange(100) < 20:
                    self.upgrade(plot)
        self.consume(rng, elasticity)
        self.buyback(owners)
        # A lot is one owner-resource pair per day. Unsold balances close overnight.
        self.counters["unsold_lots"] += sum(1 for a in owners for q in a.goods.values() if q)
        self.close_storage()
        self.close_books(opening)
        return self.flow
