"""Forward-only released public information and authenticated query adapter."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from marketworld.scenarios.economic_world import (
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.information_api import create_information_app
from marketworld.scenarios.public_catalog import (
    PublicCompany,
    PublicInformationCatalog,
    TradedBar,
)


def for_world(world):
    return PublicInformationCatalog(
        tuple(PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms)
    )


def collect(catalog, **filters):
    result = []
    after = 0
    through = None
    while True:
        page = catalog.query(after=after, through=through, limit=13, **filters)
        result.extend(page["records"])
        through = page["through"]
        if not page["has_more"]:
            return result, through
        after = page["next_after"]


def test_released_prefix_identical_until_future_scenarios_diverge():
    normal = generate_world(WorldConfig(42, "normal", firms=5, background_traders=10))
    noise = generate_world(WorldConfig(42, "information_noise", firms=5, background_traders=10))
    left, right = for_world(normal), for_world(noise)
    assert left.query()["records"] == []
    for a, b in zip(normal.history, noise.history, strict=True):
        left.release(a)
        right.release(b)
    assert collect(left) == collect(right)
    for a, b in zip(normal.trading, noise.trading, strict=True):
        if b.news:
            assert collect(left) == collect(right)
            assert not right.query(kind="news")["records"]
            right.release(b)
            left.release(a)
            break
        assert a == b
        left.release(a)
        right.release(b)
    messages = right.query(kind="news")["records"]
    assert len(messages) == 1 and messages[0]["data"]["unverified"]
    assert messages[0]["data"]["corrects_event_id"] is None
    for public in noise.trading:
        if (public.day, public.window) > right.released_through:
            right.release(public)
    all_news = right.query(kind="news")["records"]
    assert len(all_news) == 2
    assert all_news[0] == messages[0]
    assert all_news[1]["data"]["corrects_event_id"] == all_news[0]["data"]["event_id"]
    assert all_news[1]["ordinal"] > all_news[0]["ordinal"]
    # No unreleased economic truth or private configuration fields, even after
    # the public contradiction and correction.
    for record in right.query(kind="news")["records"]:
        assert set(record["data"]) == {
            "event_id", "headline", "unverified", "public_signal_bps", "corrects_event_id",
        }


def test_snapshot_pagination_filters_and_atomic_no_future():
    world = generate_world(WorldConfig(7, "supply_crisis", firms=5, background_traders=10))
    catalog = for_world(world)
    first = world.history[0]
    first_head = catalog.release(first)
    snapshot_page = catalog.query(limit=2)
    assert snapshot_page["has_more"]
    assert snapshot_page["through"] == first_head
    with pytest.raises(ValueError, match="next consecutive"):
        catalog.release(world.history[2])
    assert catalog.released_through == (-120, 0)
    with pytest.raises(ValueError, match="reference"):
        catalog.release(replace(world.history[1], reference_ticks=()))
    assert catalog.query()["through"] == first_head
    catalog.release(world.history[1])
    rest = catalog.query(after=snapshot_page["next_after"], through=first_head, limit=128)
    assert not rest["has_more"]
    records = snapshot_page["records"] + rest["records"]
    assert [x["ordinal"] for x in records] == list(range(1, first_head + 1))
    first_symbol = world.firms[0].symbol
    marks = catalog.query(symbol=first_symbol, kind="reference")
    assert len(marks["records"]) == 2
    marks["records"][0]["data"]["reference_ticks"] = -1
    assert catalog.query(symbol=first_symbol, kind="reference")["records"][0]["data"][
        "reference_ticks"
    ] > 0
    for bad in ({"after": 100000}, {"through": first_head - 1}, {"limit": 129},
                {"from_day": -118}, {"to_day": -119, "through": first_head},
                {"symbol": "UNKNOWN"}, {"industry": "not-a-sector"}, {"kind": "truth"}):
        with pytest.raises(ValueError):
            catalog.query(**bad)


def test_released_disclosure_lag_and_predecessor_bars():
    world = generate_world(WorldConfig(21, "transition", firms=5, background_traders=10))
    catalog = for_world(world)
    bars = [TradedBar(-120, f.symbol, None, None, None, None, 0, 0) for f in world.firms]
    bars[0] = TradedBar(-120, bars[0].symbol, 10, 15, 8, 11, 10, 2)
    with pytest.raises(ValueError, match="predecessor"):
        catalog.release(world.history[0], traded_bars=bars[1:])
    assert catalog.released_through is None
    catalog.release(world.history[0], traded_bars=bars)
    result = catalog.query(kind="traded-bar")["records"]
    assert len(result) == 5
    assert result[0]["data"]["close_ticks"] == 11
    assert result[1]["data"]["close_ticks"] is None
    assert "separate predecessor" in result[0]["data"]["basis"]
    for public in world.history[1:]:
        catalog.release(public)
    for public in world.trading[:12]:
        catalog.release(public)
    records, _ = collect(catalog, kind="disclosure")
    assert records
    assert all(x["data"]["effective_day"] < x["release_day"] == x["data"]["published_day"]
               for x in records)
    assert all(x["release_day"] <= 1 for x in records)


def test_authenticated_read_only_api_and_released_head():
    world = generate_world(WorldConfig(7, firms=5, background_traders=10))
    catalog = for_world(world)
    token = "participant-read-only-credential-123"
    with TestClient(create_information_app(catalog, participant_observation_token=token)) as client:
        url = "/api/v1/economic-information"
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"Authorization": "Bearer wrong"}).status_code == 401
        headers = {"Authorization": "Bearer " + token}
        assert client.get(url, headers=headers).json()["records"] == []
        assert client.post(url, headers=headers, json={"release": 1}).status_code == 405
        assert client.get(url, headers=headers, params={"through": 1}).status_code == 400
        head = catalog.release(world.history[0])
        response = client.get(url, headers=headers, params={"kind": "company", "limit": 2})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["has_more"] and response.json()["through"] == head
        assert client.get(url, headers=headers, params={"kind": "truth"}).status_code == 422
        assert client.get(url, headers=headers, params={"to_day": 0}).status_code == 400
        assert client.get(url, headers=headers, params={"secret": "truth"}).status_code == 400
        assert client.get(url + "?limit=1&limit=2", headers=headers).status_code == 400
        assert client.get("/openapi.json", headers=headers).status_code == 404


@pytest.mark.parametrize("scenario", [
    "normal", "speculation", "supply_crisis", "information_noise", "transition",
])
def test_complete_public_timeline_for_all_scenarios(scenario):
    world = generate_world(WorldConfig(5, scenario, firms=5, background_traders=10))
    catalog = for_world(world)
    for window in (*world.history, *world.trading):
        catalog.release(window)
    assert catalog.released_through == (29, 5)
    # Each only contains the actually released public headlines; future shock
    # dates and magnitudes were never submitted to the catalog.
    rows, head = collect(catalog, kind="news")
    expected = [
        (w.day, w.window, n.event_id)
        for w in world.trading for n in sorted(w.news, key=lambda n: n.event_id)
    ]
    assert [(x["release_day"], x["release_window"], x["data"]["event_id"])
            for x in rows] == expected
    assert head == catalog.query()["through"]


def test_correction_and_disclosure_cannot_publish_ahead_of_release():
    from marketworld.scenarios.economic_world import Disclosure, PublicNews

    world = generate_world(WorldConfig(5, firms=5, background_traders=10))
    catalog = for_world(world)
    symbol = world.firms[0].symbol
    false_correction = PublicNews("correction", "Correction", False, "energy", 0, "future-event")
    with pytest.raises(ValueError, match="correction target"):
        catalog.release(replace(world.history[0], news=(false_correction,)))
    future_filing = Disclosure(symbol, -120, -118, 1, 1, 1, 1)
    with pytest.raises(ValueError, match="unreleased disclosure"):
        catalog.release(replace(world.history[0], disclosures=(future_filing,)))
    assert catalog.query()["records"] == []
    assert catalog.released_through is None


def test_actual_sealed_traded_prehistory_catalog(tmp_path):
    from collections import defaultdict

    from marketworld.scenarios.traded_history import build_traded_history

    world = generate_world(WorldConfig(42, firms=5, background_traders=10))
    bars, report = build_traded_history(
        tmp_path, world.history, seed=world.config.seed, background_traders=10,
        fee_bps=5, maker_depth_multiplier=1, maker_policy="inventory-v1",
        group_traders=16, codec="zstd-9", check_budget=lambda: None, compact=True,
        listed_shares={f.symbol: f.shares for f in world.firms},
    )
    assert report["recovery_verified"] and report["trade_count"] > 0
    by_day = defaultdict(list)
    for row in bars:
        by_day[row["day"]].append(TradedBar(**row))
    catalog = for_world(world)
    for public in world.history:
        catalog.release(public, traded_bars=by_day[public.day])
    records, _ = collect(catalog, kind="traded-bar")
    assert len(records) == 600
    assert sum(n["data"]["trade_count"] for n in records) == report["trade_count"]
    for record, actual in zip(records, bars, strict=True):
        assert record["symbol"] == actual["symbol"] and record["release_day"] == actual["day"]
        assert all(record["data"][key] == actual[key] for key in (
            "open_ticks", "high_ticks", "low_ticks", "close_ticks", "volume", "trade_count",
        ))
    # A full traded predecessor and subsequent formal windows remain separate.
    catalog.release(world.trading[0])
    assert catalog.query(kind="traded-bar", from_day=0)["records"] == []
