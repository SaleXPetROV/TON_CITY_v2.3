"""A claimed level-0 business is put up for sale (owner's decision after v2.3).

The listing is created by routes.ton_island's `register_trial` callback inside the claim transaction of
core.zero_trial.claim (both map routes use it).

    cd backend && GRAM_TEST_MONGO=mongodb://127.0.0.1:<replica> python -m pytest tests/test_zero_listing.py -q
"""
import pytest

from test_wallet_commands import isolated


def _register_trial(db):
    """The real callback both claim routes pass to core.zero_trial.claim."""
    from routes.ton_island import create_ton_island_router
    for route in create_ton_island_router(db).routes:
        fn = getattr(route, "endpoint", None)
        code = getattr(fn, "__code__", None)
        if code and "register_trial" in code.co_freevars:
            return fn.__closure__[code.co_freevars.index("register_trial")].cell_contents
    raise AssertionError("register_trial is not used by the claim routes")


PLOT = {"x": 4, "y": 7, "zone": "outer"}


def test_claimed_level0_business_is_listed_for_buyout():
    async def go(db):
        from core import zero_trial
        import zero_business as zb
        await db.users.insert_one({"id": "u1", "username": "newbie", "balance_ton": 0.0, "bonus_balance": 0.0})
        out = await zero_trial.claim(db, "u1", PLOT, "helios", 5.0, _register_trial(db))
        bid = out["business"]["id"]
        lot = await db.land_listings.find_one({"business_id": bid})
        assert lot and lot["is_zero_business"] is True and lot["status"] == "active"
        assert abs(lot["price"] - 5.0 * zb.ZERO_PRICE_MULTIPLIER) < 1e-9          # map price × 1.2
        assert lot["seller_id"] == "u1" and lot["seller_username"] == "newbie"
        biz = await db.businesses.find_one({"id": bid})
        assert biz["zero_listing_id"] == lot["id"] and biz["level"] == 0
        plot = await db.plots.find_one({"id": biz["plot_id"]})
        assert plot["business"]["zero_listing_id"] == lot["id"] and plot["listing_id"] == lot["id"]
        assert out["business"]["zero_listing_id"] == lot["id"]
    isolated(go)


def test_listing_failure_never_leaves_a_half_claim():
    """The claim is atomic: if the lot cannot be created, nothing of the claim stays (no business without a lot,
    no plot taken, the free trial is not spent)."""
    async def go(db):
        from core import zero_trial

        async def broken(business, user, session):
            raise RuntimeError("listing store unavailable")

        await db.users.insert_one({"id": "u2", "username": "newbie2", "balance_ton": 0.0})
        with pytest.raises(RuntimeError):
            await zero_trial.claim(db, "u2", PLOT, "helios", 5.0, broken)
        assert await db.businesses.count_documents({}) == 0
        assert await db.plots.count_documents({}) == 0
        assert await db.land_listings.count_documents({}) == 0
        assert (await db.users.find_one({"id": "u2"})).get("zero_trial_claim") is None
        # and the player can still claim once the lot can be created
        out = await zero_trial.claim(db, "u2", PLOT, "helios", 5.0, _register_trial(db))
        assert await db.land_listings.count_documents({"business_id": out["business"]["id"]}) == 1
    isolated(go)
