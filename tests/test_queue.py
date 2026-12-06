from pmedge.backtest.queue import QueueSim
from pmedge.labels.maker import maker_target
from pmedge.store.book import Book


class _NoReplay:
    def at(self, ts, outcome):
        return None


def _book(ts, bids, asks, outcome="yes"):
    return Book(outcome, ts, tuple(bids), tuple(asks), ts_query=ts)


def _sim(credit="proportional", bid_size=100.0):
    sim = QueueSim(_NoReplay(), credit)
    sim.book["yes"] = _book(0, [(0.50, bid_size), (0.49, 50.0)], [(0.52, 80.0)])
    return sim


def test_joins_back_of_queue_and_trades_use_up_ahead_first():
    sim = _sim()
    o = sim.place(1, "yes", "bid", 0.50, 10, tag="x")
    assert o.ahead == 100.0
    assert sim.on_event((2, 0, "yes", (0.50, 60.0))) == []
    assert o.ahead == 40.0
    fills = sim.on_event((3, 0, "yes", (0.50, 45.0)))  # 40 ahead used up, 5 fill us: partial fill
    assert [(f.shares, f.reason) for f in fills] == [(5.0, "trade")]
    assert o.shares == 5.0 and o.ahead == 0.0


def test_trade_through_and_crossed_fill_fully():
    sim = _sim()
    o = sim.place(1, "yes", "bid", 0.50, 10)
    fills = sim.on_event((2, 0, "yes", (0.49, 1.0)))
    assert [(f.shares, f.reason) for f in fills] == [(10.0, "trade_through")]
    a = sim.place(3, "yes", "ask", 0.52, 7)
    fills = sim.on_event((4, 1, "yes", _book(4, [(0.52, 30.0)], [(0.53, 10.0)])))
    assert [(f.order.oid, f.shares, f.reason) for f in fills] == [(a.oid, 7.0, "crossed")]
    assert o.oid not in sim.orders and a.oid not in sim.orders


def test_cancel_credit_rules():
    # 100 ahead of us; 50 join behind us (level 150); then 30 leave with no trade (level 120)
    for credit, expect in (("proportional", 100.0 - 30.0 * 100.0 / 150.0), ("none", 100.0)):
        sim = _sim(credit, bid_size=100.0)
        o = sim.place(1, "yes", "bid", 0.50, 10)
        sim.on_event((2, 1, "yes", _book(2, [(0.50, 150.0)], [(0.52, 80.0)])))
        assert o.ahead == 100.0
        sim.on_event((3, 1, "yes", _book(3, [(0.50, 120.0)], [(0.52, 80.0)])))
        assert abs(o.ahead - expect) < 1e-9, (credit, o.ahead)


def test_maker_target_rounds_up_to_tick():
    assert maker_target(0.50, 0.01) == 0.51
    assert maker_target(0.50, 0.015) == 0.52


def test_trade_after_its_book_drop_is_not_counted_twice():
    # the book shows 40 leaving our level (the trade), then the trade prints 1 s later
    for credit in ("proportional", "none"):
        sim = _sim(credit, bid_size=100.0)
        o = sim.place(1, "yes", "bid", 0.50, 10)
        sim.on_event((2 * 10**9, 1, "yes", _book(2, [(0.50, 60.0)], [(0.52, 80.0)])))
        assert o.ahead == 60.0
        assert sim.on_event((3 * 10**9, 0, "yes", (0.50, 40.0))) == []
        assert o.ahead == 60.0
        # a later, separate trade does use up the queue
        sim.on_event((20 * 10**9, 0, "yes", (0.50, 70.0)))
        assert o.ahead == 0.0 and o.shares == 0.0


def test_tick_size_rounding():
    from pmedge.fees import target_bid, to_tick

    assert maker_target(0.120, 0.0025, 0.001) == 0.123
    assert to_tick(0.1234 - 0.06, 0.001) == 0.063
    assert to_tick(0.48 - 0.06, 0.01) == 0.42
    t = target_bid(0.120, 0.0025, 0.04, 0.001)
    assert abs(t * 1000 - round(t * 1000)) < 1e-9 and t > 0.1225
