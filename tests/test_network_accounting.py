from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.scenarios.economic_network import InputRequest, NetworkFirm
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.network_accounting import (
    ACCOUNTING_VERSION,
    EXTERNAL,
    AccountedFirm,
    AccountedNetwork,
    CompanyAccount,
    Inventory,
    audit_accounted_days,
)
from marketworld.scenarios.network_statements import (
    NETWORK_STATEMENT_VERSION,
    NetworkStatementProjector,
)
from marketworld.scenarios.network_world import (
    generate_network_world,
    verify_network_ledger,
    write_network_ledger,
)
from marketworld.scenarios.public_catalog import PublicCompany, PublicInformationCatalog


def _spec(symbol, supplier, *, capacity=4, price=2, conversion=1, operating=1):
    return AccountedFirm(
        NetworkFirm(symbol, supplier, capacity, 1, price, capacity),
        conversion,
        operating,
        100,
    )


EMPTY = Inventory()


def _account(symbol, cash, *, raw=EMPTY, input=EMPTY, output=EMPTY):
    return CompanyAccount(symbol, cash, raw, input, Inventory(), output, 100)


def test_rationed_real_receipts_inventory_cost_and_opening_cash():
    firms = (_spec("M", None), _spec("I", "M", price=4))
    opening = (
        _account("M", 0, raw=Inventory(20, 20), output=Inventory(3, 9)),
        _account("I", 12),
    )
    network = AccountedNetwork(firms, opening, 5)
    first = network.advance(0, (InputRequest("I", "M", -1, 3),), {"M": 3})
    sales = {s.buyer: s for s in first.settlements}
    assert (sales["I"].units, sales["I"].payment_minor) == (2, 4)
    assert (sales[EXTERNAL].units, sales[EXTERNAL].payment_minor) == (1, 2)
    rows = {row.symbol: row for row in first.flows}
    seller, buyer = rows["M"], rows["I"]
    assert seller.revenue_minor == 6 and seller.cogs_minor == 9
    assert seller.net_income_minor == -3
    assert seller.output_produced_units == 0  # today's receipt cannot fund production
    assert buyer.closing.in_transit == Inventory(2, 4)
    assert buyer.closing.input == Inventory()
    assert buyer.net_income_minor == 0 and buyer.net_cash_change_minor == -4
    second = network.advance(1, (), {})
    rows = {row.symbol: row for row in second.flows}
    assert rows["I"].arrived_units == 2
    assert rows["I"].input_consumed_cost_minor == 4
    assert rows["I"].conversion_payments_minor == 2
    assert rows["I"].closing.output == Inventory(2, 6)
    assert rows["I"].operating_payments_minor == 1
    assert rows["I"].net_income_minor == -1
    assert rows["M"].output_produced_units == 4
    evidence = audit_accounted_days(firms, opening, 5, (first, second))
    assert evidence["initial_money_minor"] == evidence["final_money_minor"] == 17


def test_single_external_wallet_and_no_same_day_funding():
    firms = (_spec("A", None, price=3), _spec("B", None, price=3))
    opening = (
        _account("A", 100, raw=Inventory(20, 20), output=Inventory(4, 4)),
        _account("B", 100, raw=Inventory(20, 20), output=Inventory(4, 4)),
    )
    network = AccountedNetwork(firms, opening, 6)
    day = network.advance(0, (), {"A": 4, "B": 4})
    assert day.total_final_payment_minor == 6 and day.total_external_service_receipts_minor > 0
    assert day.closing_external_cash_minor == day.total_external_service_receipts_minor
    assert sum(s.units for s in day.settlements) == 2
    assert audit_accounted_days(firms, opening, 6, (day,))["final_money_minor"] == 206


def test_real_deliveries_propagate_outage_with_lag():
    firms = (_spec("M", None), _spec("I", "M", price=4), _spec("T", "I", price=7))
    opening = (
        _account("M", 100, raw=Inventory(40, 40)),
        _account("I", 100),
        _account("T", 100),
    )
    normal = AccountedNetwork(firms, opening, 100)
    outage = AccountedNetwork(firms, opening, 100)
    healthy, disrupted = [], []
    for day in range(7):
        req = (InputRequest("I", "M", day - 1, 4), InputRequest("T", "I", day - 1, 4))
        healthy.append(normal.advance(day, req, {}))
        disrupted.append(outage.advance(day, req, {}, capacity_limits={"M": 0} if day == 0 else {}))
    differences = {}
    for a, b in zip(healthy, disrupted, strict=True):
        for x, y in zip(a.flows, b.flows, strict=True):
            if x.output_produced_units != y.output_produced_units:
                differences.setdefault(x.symbol, a.day)
    assert differences == {"M": 0, "I": 2, "T": 4}
    for records in (healthy, disrupted):
        assert audit_accounted_days(firms, opening, 100, records)["final_money_minor"] == 400


def test_atomic_bad_request_and_tampered_settlement_rejected():
    firms = (_spec("M", None), _spec("I", "M", price=4))
    opening = (
        _account("M", 100, raw=Inventory(10, 10), output=Inventory(2, 3)),
        _account("I", 20),
    )
    network = AccountedNetwork(firms, opening, 50)
    with pytest.raises(ValueError):
        network.advance(0, (InputRequest("I", "M", 0, 2),), {})
    assert network.next_day == 0 and network.account("M") == opening[0]
    day = network.advance(0, (InputRequest("I", "M", -1, 2),), {})
    bad_sale = replace(day.settlements[0], payment_minor=999)
    with pytest.raises(ValueError):
        audit_accounted_days(firms, opening, 50, (replace(day, settlements=(bad_sale,)),))
    bad_row = replace(day.flows[0], input_consumed_cost_minor=999)
    with pytest.raises(ValueError):
        audit_accounted_days(
            firms,
            opening,
            50,
            (replace(day, flows=(bad_row, *day.flows[1:])),),
        )
    with pytest.raises(ValueError):
        audit_accounted_days(
            firms,
            opening,
            50,
            (replace(day, closing_external_cash_minor=999),),
        )


def test_versioned_world_and_t_plus_two_ledger(tmp_path):
    config = WorldConfig(42, "supply_crisis", firms=20, background_traders=100)
    default = generate_world(config)
    network = generate_network_world(config)
    assert len(network.history) == 120 and len(network.trading) == 180
    assert len(network.truth) == 150 and len(network.firms) == 20
    assert network.summary["intercompany_paid_minor"] > 0
    assert network.summary["final_paid_minor"] > 0
    assert network.summary["service_paid_minor"] > 0
    assert network.summary["initial_money_minor"] == network.summary["final_money_minor"]
    assert generate_world(config) == default
    ledger = tmp_path / "private-ledger.jsonl"
    sha = write_network_ledger(network, ledger)
    verified, regenerated = verify_network_ledger(network, ledger)
    assert verified == sha == network.ledger_sha256
    assert regenerated.history == network.history and regenerated.trading == network.trading
    for public in (*network.history, *network.trading):
        if public.disclosures:
            rows = {r.symbol: r for r in network.truth[public.day + 118].flows}
            for release in public.disclosures:
                row = rows[release.symbol]
                assert release.effective_day == public.day - 2 and public.window == 0
                assert (release.income_minor, release.revenue_minor, release.book_equity_minor) == (
                    row.net_income_minor,
                    row.revenue_minor,
                    row.closing.equity_minor,
                )
    with ledger.open("ab") as stream:
        stream.write(b"{}\n")
    with pytest.raises(ValueError, match="trailing"):
        verify_network_ledger(network, ledger)


def test_v2_statement_catalog_strict_release_and_version():
    world = generate_network_world(WorldConfig(42, firms=5, background_traders=5))
    projection = NetworkStatementProjector(world)
    profiles = [PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms]
    catalog = PublicInformationCatalog(profiles, statement_version=NETWORK_STATEMENT_VERSION)
    legacy = PublicInformationCatalog(profiles)
    with pytest.raises(ValueError, match="next released"):
        projection.release(world.history[2])
    for public in world.history[:2]:
        assert not projection.release(public)
        catalog.release(public)
        legacy.release(public)
    public = world.history[2]
    statements = projection.release(public)
    assert len(statements) == 5
    for statement in statements:
        d = next(d for d in public.disclosures if d.symbol == statement.symbol)
        statement.validate_for(d)
        assert statement.version == NETWORK_STATEMENT_VERSION
        assert statement.effective_day + 2 == public.day
        bad = replace(
            statement,
            cash_flow=replace(
                statement.cash_flow,
                input_purchase_payments_minor=999_999,
            ),
        )
        with pytest.raises(ValueError):
            bad.validate_for(d)
    catalog.release(public, statements=statements)
    with pytest.raises(ValueError, match="match current disclosure"):
        legacy.release(public, statements=statements)


@pytest.mark.integration
def test_actual_opt_in_exchange_and_public_v2_statement_replay(tmp_path: Path):
    import sys

    from marketworld.scenarios.batch import _agent_environment
    from marketworld.scenarios.economic_trial import run_economic_trial
    from marketworld.scenarios.process_decider import ProcessDecider

    agent = tmp_path / "agent"
    agent.mkdir()
    # Independent real JSONL entrant checks the public information loopback
    # for every window, then submits only actually executable small orders.
    source = Path(__file__).resolve().parents[1] / "examples/entrants/economic_information_probe.py"
    script = agent / "network_entrant.py"
    script.write_text(
        "import json,runpy,sys\n"
        f"mod=runpy.run_path({str(source)!r})\n"
        "for line in sys.stdin:\n"
        " r=json.loads(line)\n"
        f" assert r['world_model']=={ACCOUNTING_VERSION!r}\n"
        f" assert r['public_information_http']['financial_statement_version']=="
        f"{NETWORK_STATEMENT_VERSION!r}\n"
        " assert 'private_network_ledger' not in r and 'seed' not in r\n"
        " mod['verify_information'](r)\n"
        " print(json.dumps(mod['decide'](r)),flush=True)\n",
        encoding="utf-8",
    )
    with ProcessDecider(
        [sys.executable, "-I", "-S", str(script)], agent, 10,
        env=_agent_environment(agent, {}),
    ) as decide:
        report = run_economic_trial(
            WorldConfig(42, "supply_crisis", firms=5, background_traders=5),
            tmp_path / "trial",
            decide,
            world_model=ACCOUNTING_VERSION,
            maker_policy="inventory-v1",
            liquidity_profile="notional-v1",
            history_mode="continuous-v1",
            range_codec="zstd-9",
            public_information_http=True,
            public_statements_http=True,
        )
    assert report["recovery_verified"]
    assert report["world_model"] == ACCOUNTING_VERSION
    network = report["network_accounting"]
    assert network["independent_recovery_verified"]
    assert network["initial_money_minor"] == network["final_money_minor"]
    assert network["intercompany_paid_minor"] > 0 and network["final_paid_minor"] > 0
    assert report["entrant_accepted"] > 0 and report["entrant_fills_on_actions"] > 0
    assert report["formal_tick_offset"] == 120
    assert report["independent_metrics"]["observation_count"] == 182
    information = report["public_information_http"]
    assert information["financial_statement_version"] == NETWORK_STATEMENT_VERSION
    assert information["published_financial_statements"] == 148 * 5
    assert (tmp_path / "trial/private-network-ledger.jsonl").is_file()


def test_generated_supply_crisis_delayed_real_production_and_public_release():
    normal = generate_network_world(WorldConfig(42, "normal", firms=5, background_traders=5))
    crisis = generate_network_world(WorldConfig(42, "supply_crisis", firms=5, background_traders=5))
    # Same seed and identical fundamentals until the physical event at day 5.
    assert normal.truth[:125] == crisis.truth[:125]
    assert normal.history == crisis.history
    assert normal.trading[:42] == crisis.trading[:42]  # no publication before day 7
    first_effect = {}
    industries = {firm.symbol: firm.industry for firm in normal.firms}
    for index, (healthy, affected) in enumerate(zip(normal.truth, crisis.truth, strict=True)):
        for a, b in zip(healthy.flows, affected.flows, strict=True):
            if a.output_produced_units != b.output_produced_units:
                first_effect.setdefault(industries[a.symbol], index - 120)
    assert first_effect == {"materials": 5, "industrial": 7, "technology": 9, "consumer": 11}
    # Information-only events do not create or destroy cash/real commodities.
    noise = generate_network_world(
        WorldConfig(42, "information_noise", firms=5, background_traders=5),
    )
    assert noise.truth == normal.truth
    assert noise.trading != normal.trading
