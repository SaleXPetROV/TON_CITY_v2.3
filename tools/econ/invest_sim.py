"""Investments in other players' businesses — TERM deposits (docs/GAMES_TOURNAMENTS_INVEST.md, section D).

A round pays ONE action (build a business / one upgrade). Investors give R $CITY, the owner promises:
  • every day p × (profit of that layer) × efficiency  (5 % of it to the project),
  • and the whole R back at the end of T days — saved day by day in the «return box» (R / T a day).
Cash flows per party ($CITY, + receives / − pays). The project never pays from its own money.
Run: python3 tools/econ/invest_sim.py
"""
ENTRY_FEE, PAYOUT_FEE, EARLY_FEE, OWNER_RETURN_FEE, FORCED_FEE, MARKET_FEE = 0.03, 0.05, 0.05, 0.02, 0.05, 0.03


def deal(R, C, dP, p, T, eff=0.85, horizon=365, early_exit_day=None, owner_return_day=None, abandon_day=None,
         seizure_proceeds=None, owner_cash=True, sold_day=None, price_mult=1.0):
    """Returns (investors, owner, project, owner_daily_obligation, layer_daily_income). The owner is measured
    against «no action at all»: + what the layer produced for him − what he put in himself − what he paid."""
    inv = -R * (1 + ENTRY_FEE)
    proj = R * ENTRY_FEE + R                      # the investors' money pays the build/upgrade (project revenue as now)
    own = -(C - R)                                # the owner's own part
    L = dP * price_mult * eff                     # what the layer produces a day
    pay = p * L                                   # to the investors, gross
    box = R / T                                   # the return box, a day
    end = min(x for x in (T, early_exit_day or 10**9, owner_return_day or 10**9, abandon_day or 10**9, sold_day or 10**9))
    inv += pay * (1 - PAYOUT_FEE) * end
    proj += pay * PAYOUT_FEE * end
    own += L * (abandon_day or horizon) - pay * end - box * end
    saved = box * end                             # in the box so far
    rest = R - saved
    if end == T:                                  # term over: the box returns R
        inv += R
    elif early_exit_day and end == early_exit_day:     # investor leaves early: the box part now (−5 %), the rest at T
        inv += saved * (1 - EARLY_FEE) + rest
        proj += saved * EARLY_FEE
        own -= rest                                # the owner still saves the rest by T (no more profit share)
    elif owner_return_day and end == owner_return_day:  # owner returns early: the rest + 5 % (>30 days left) + 2 % fee
        bonus = 0.05 * R if T - end > 30 else 0.0
        inv += R + bonus
        own -= rest + bonus + rest * OWNER_RETURN_FEE
        proj += rest * OWNER_RETURN_FEE
    elif sold_day and end == sold_day:            # business sold, investor chose «leave»: the box + the seller's exit fund
        inv += R
        own -= rest
    elif abandon_day:                             # owner left: forced return within 72 h, else seizure
        if owner_cash:
            inv += R
            own -= rest * (1 + FORCED_FEE)
            proj += rest * FORCED_FEE
        else:
            got = saved + min(rest, seizure_proceeds or 0)  # the box is the investors' already; then the sale proceeds
            inv += got
    return inv, own, proj, pay + box, L


# Helios (tier 1), Chips factory (tier 2), Validator (tier 3): build = map price of the lot; upgrade 1→2 = $CITY part
# from investors (the resource is the owner's). Profits: payback.ideal_day at the base price table.
CASES = [
    # name, R, C (full cost), dP (layer profit / day), p (share of the layer to all investors), T (days), extra
    ("T1 build Helios, 90 d", 3185, 6500, 164.7, 0.245, 90, {}),
    ("T1 build Helios, investor leaves day 30", 3185, 6500, 164.7, 0.245, 90, dict(early_exit_day=30)),
    ("T1 build Helios, owner returns day 20", 3185, 6500, 164.7, 0.245, 90, dict(owner_return_day=20)),
    ("T1 build Helios, sold day 40", 3185, 6500, 164.7, 0.245, 90, dict(sold_day=40)),
    ("T1 build Helios, prices -50 %", 3185, 6500, 164.7, 0.245, 90, dict(price_mult=0.5)),
    ("T1 build Helios, abandoned d20, owner pays", 3185, 6500, 164.7, 0.245, 90, dict(abandon_day=20)),
    ("T1 build Helios, abandoned d20, seizure 3 000", 3185, 6500, 164.7, 0.245, 90, dict(abandon_day=20, owner_cash=False, seizure_proceeds=3000)),
    ("T1 build Helios, abandoned d20, seizure 0", 3185, 6500, 164.7, 0.245, 90, dict(abandon_day=20, owner_cash=False, seizure_proceeds=0)),
    ("T1 upgrade Helios 1>2, 120 d", 2380, 7880, 68.0, 0.15, 120, {}),
    ("T2 build Chips factory, 90 d", 15190, 31000, 595.0, 0.245, 90, {}),
    ("T2 upgrade Chips 1>2, 120 d", 21090, 37590, 508.0, 0.25, 120, {}),
    ("T3 build Validator, 120 d", 140140, 286000, 6213.0, 0.245, 120, {}),
    ("T3 upgrade Validator 1>2, 150 d", 179700, 356400, 5067.0, 0.20, 150, {}),
]

if __name__ == "__main__":
    print(f"{'scenario':48}{'investors':>11}{'owner':>10}{'project':>10}{'oblig/d':>9}{'layer/d':>9}")
    for name, R, C, dP, p, T, k in CASES:
        inv, own, proj, ob, L = deal(R, C, dP, p, T, **k)
        print(f"{name:48}{inv:11.0f}{own:10.0f}{proj:10.0f}{ob:9.0f}{L:9.0f}")
        assert proj >= 0, name
    print("the project is >= 0 in every scenario")
