"""Causal economic-world v1 fixtures (no market matching claims)."""
from dataclasses import asdict

import pytest

from marketworld.scenarios.economic_world import (
    BPS,
    INDUSTRIES,
    SUPPLIER,
    WorldConfig,
    generate_world,
)


@pytest.mark.parametrize(("firms", "background"), [(12, 50), (20, 100), (50, 500), (100, 1000)])
def test_scale_determinism_and_accounting(firms: int, background: int) -> None:
    config = WorldConfig(42, firms=firms, background_traders=background)
    world = generate_world(config)
    assert world == generate_world(config)
    assert len(world.firms) == firms
    assert len(world.history) == 120
    assert len(world.trading) == 180
    assert len(world.truth) == 150
    assert len({f.symbol for f in world.firms}) == firms
    assert {f.industry for f in world.firms} == set(INDUSTRIES)
    assert all(len(d.firms) == firms for d in world.truth)
    specs = {f.symbol: f for f in world.firms}
    for day in world.truth:
        for row in day.firms:
            f = specs[row.symbol]
            assert 0 <= row.production <= f.capacity
            assert 0 <= row.sold <= row.demand
            assert row.start.inventory_units + row.production - row.sold == row.end.inventory_units
            assert row.start.inventory_cost_minor + row.production_cost_minor - row.cogs_minor == (
                row.end.inventory_cost_minor
            )
            assert row.revenue_minor == row.sold * row.selling_price_minor
            assert row.end.cash_minor == (
                row.start.cash_minor + row.revenue_minor - row.production_cost_minor
                - row.operating_expense_minor - row.interest_minor
                + row.debt_draw_minor - row.debt_repayment_minor
            )
            assert row.net_income_minor == (
                row.revenue_minor - row.cogs_minor - row.operating_expense_minor
                - row.interest_minor
            )
            assert row.end.debt_minor == (
                row.start.debt_minor + row.debt_draw_minor - row.debt_repayment_minor
            )
            start_equity = (
                f.fixed_assets_minor + row.start.cash_minor + row.start.inventory_cost_minor
                - row.start.debt_minor
            )
            assert row.book_equity_minor - start_equity == row.net_income_minor
            assert min(asdict(row.end).values()) >= 0
    for w in (*world.history, *world.trading):
        assert len(w.reference_ticks) == firms
        assert len(w.index_levels) == 6
        assert all(mark > 0 for _, mark in w.reference_ticks)
        assert all(r.published_day == w.day and r.effective_day == w.day - 2
                   for r in w.disclosures)
        assert set(asdict(w)) == {
            "day", "window", "macro_demand_bps", "disclosures", "news",
            "reference_ticks", "index_levels",
        }


def test_delayed_supply_chain_effect_and_disclosure() -> None:
    normal = generate_world(WorldConfig(3, "normal"))
    crisis = generate_world(WorldConfig(3, "supply_crisis"))
    assert normal.history == crisis.history
    assert normal.truth[:125] == crisis.truth[:125]
    # Physical production changes day5; supply constraint is transmitted to
    # customers the next day. No mark or headline leaks ahead of public reporting.
    before = crisis.truth[125]
    control = normal.truth[125]
    assert sum(r.production for r in before.firms if r.industry == "materials") < sum(
        r.production for r in control.firms if r.industry == "materials"
    )
    assert all(a.input_fill_bps == b.input_fill_bps
               for a, b in zip(before.firms, control.firms, strict=True))
    downstream = [i for i, r in enumerate(crisis.truth[126].firms)
                  if SUPPLIER[r.industry] == "materials"]
    assert downstream
    assert all(crisis.truth[126].firms[i].input_fill_bps < normal.truth[126].firms[i].input_fill_bps
               for i in downstream)
    assert crisis.trading[:42] == normal.trading[:42]
    assert crisis.trading[42].disclosures != normal.trading[42].disclosures
    assert not crisis.trading[42].news
    assert [n.event_id for n in crisis.trading[43].news] == ["material-disruption"]


def test_noise_does_not_manufacture_economic_effect_and_rng_isolated() -> None:
    normal = generate_world(WorldConfig(7, "normal"))
    noise = generate_world(WorldConfig(7, "information_noise"))
    speculative = generate_world(WorldConfig(7, "speculation"))
    assert noise.truth == normal.truth == speculative.truth
    assert [w.reference_ticks for w in noise.trading] == [
        w.reference_ticks for w in normal.trading
    ]
    assert any(news.unverified for window in noise.trading for news in window.news)
    assert any(news.unverified for window in speculative.trading for news in window.news)
    assert generate_world(WorldConfig(8)).truth != normal.truth
    expanded = generate_world(WorldConfig(7, firms=100, background_traders=1000))
    assert expanded.firms[:20] == normal.firms
    assert [d.macro_demand_bps for d in expanded.truth] == [
        d.macro_demand_bps for d in normal.truth
    ]


def test_transition_sector_demand_and_index_identity() -> None:
    base = generate_world(WorldConfig(8))
    changed = generate_world(WorldConfig(8, "transition"))
    # Day4 demand changes in two target industries with independent signs.
    a = base.truth[124]
    b = changed.truth[124]
    for first, second in zip(a.firms, b.firms, strict=True):
        if second.industry == "consumer":
            assert second.demand < first.demand
        elif second.industry == "technology":
            assert second.demand > first.demand
        else:
            assert second.demand == first.demand
    assert changed.history[0].index_levels == tuple(
        (name, BPS) for name in ("composite", *INDUSTRIES)
    )


@pytest.mark.parametrize("kwargs", [
    {"firms": 4}, {"firms": 101}, {"seed": -1}, {"seed": True},
    {"background_traders": 1001}, {"scenario": "unknown"}, {"history_days": 119},
])
def test_config_rejects_invalid(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        WorldConfig(**({"seed": 0} | kwargs))

def test_sixty_day_pressure_profile_is_explicit_and_deterministic() -> None:
    config = WorldConfig(42, firms=50, background_traders=500, trading_days=60, real_seconds=7200)
    world = generate_world(config)
    assert len(world.truth) == 180 and len(world.history) == 120
    assert len(world.trading) == 360
    assert world == generate_world(config)
