"""Financial disclosures from actual accounting rows, no hidden schedule leakage."""
import json
from dataclasses import asdict, replace
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    FinancialStatementProjector,
)
from marketworld.scenarios.information_api import create_information_app
from marketworld.scenarios.public_catalog import PublicCompany, PublicInformationCatalog


def _catalog(world):
    return PublicInformationCatalog(
        tuple(PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms)
    )


def _digest(world):
    return sha256(json.dumps(
        {"history": [asdict(w) for w in world.history],
         "trading": [asdict(w) for w in world.trading]},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


@pytest.mark.parametrize("scenario", [
    "normal", "speculation", "supply_crisis", "information_noise", "transition",
])
def test_actual_released_statements_reconcile_all_model_flows(scenario):
    world = generate_world(WorldConfig(42, scenario, firms=5, background_traders=10))
    original_digest = _digest(world)
    projector = FinancialStatementProjector(world)
    rows = {(day.day, r.symbol): r for day in world.truth for r in day.firms}
    catalog = _catalog(world)
    count = 0
    for public in (*world.history, *world.trading):
        statements = projector.release(public)
        assert len(statements) == len(public.disclosures)
        for statement, disclosure in zip(statements, public.disclosures, strict=True):
            statement.validate_for(disclosure)
            assert statement.version == STATEMENT_VERSION
            assert statement.published_day == public.day == statement.effective_day + 2
            r = rows[(statement.effective_day, statement.symbol)]
            assert statement.opening_balance_sheet.cash_minor == r.start.cash_minor
            assert statement.closing_balance_sheet.cash_minor == r.end.cash_minor
            assert statement.closing_balance_sheet.debt_minor == r.end.debt_minor
            assert statement.closing_balance_sheet.inventory_minor == r.end.inventory_cost_minor
            assert statement.income_statement.net_income_minor == r.net_income_minor
            assert statement.cash_flow.production_payments_minor == r.production_cost_minor
            assert statement.cash_flow.debt_draw_minor == r.debt_draw_minor
            assert statement.cash_flow.debt_repayment_minor == r.debt_repayment_minor
            assert statement.production.produced_units == r.production
            assert statement.production.sold_units == r.sold
            assert set(statement.public_data()) == {
                "version", "symbol", "effective_day", "published_day",
                "opening_balance_sheet", "closing_balance_sheet", "income_statement",
                "cash_flow", "production",
            }
            assert set(statement.public_data()["production"]) == {
                "opening_inventory_units", "produced_units", "sold_units",
                "closing_inventory_units", "selling_price_minor",
            }
            count += 1
        catalog.release(public, statements=statements)
    assert count == 5 * (120 + 30 - 2)
    assert _digest(world) == original_digest
    # The final two private accounting days cannot be disclosed inside the run.
    result = catalog.query(kind="statement", from_day=29, limit=128)
    assert len(result["records"]) == 5
    assert {r["data"]["effective_day"] for r in result["records"]} == {27}
    with pytest.raises(ValueError, match="next released"):
        projector.release(world.trading[-1])


def test_future_scenario_divergence_and_information_only_worlds():
    normal = generate_world(WorldConfig(42, "normal", firms=5, background_traders=10))
    shock = generate_world(WorldConfig(42, "supply_crisis", firms=5, background_traders=10))
    noise = generate_world(WorldConfig(42, "information_noise", firms=5, background_traders=10))
    speculation = generate_world(WorldConfig(42, "speculation", firms=5, background_traders=10))
    a, b, c, d = map(FinancialStatementProjector, (normal, shock, noise, speculation))
    divergent = []
    windows = [(*w.history, *w.trading) for w in (normal, shock, noise, speculation)]
    for views in zip(*windows, strict=True):
        left, right, rumor, speculative = (
            p.release(v) for p, v in zip((a, b, c, d), views, strict=True)
        )
        assert left == rumor == speculative
        if left != right:
            divergent.append((views[0].day, views[0].window))
    # Physical shock begins on day5; only its day5 financial report arrives on day7 w0.
    # No early leakage even before the public shock headline.
    assert divergent and divergent[0] == (7, 0)


def test_catalog_rejects_altered_statement_and_future_or_missing_cohort_atomically():
    world = generate_world(WorldConfig(42, firms=5, background_traders=10))
    catalog = _catalog(world)
    projector = FinancialStatementProjector(world)
    with pytest.raises(ValueError, match="next released"):
        projector.release(world.history[2])
    for public in world.history[:2]:
        assert not projector.release(public)
        catalog.release(public)
    public = world.history[2]
    cohort = projector.release(public)
    assert len(cohort) == 5
    head = catalog.query()["through"]
    for invalid in (
        cohort[:-1],
        (cohort[0],) * 5,
        (replace(cohort[0], published_day=public.day + 1), *cohort[1:]),
        (replace(cohort[0], closing_balance_sheet=replace(
            cohort[0].closing_balance_sheet,
            cash_minor=cohort[0].closing_balance_sheet.cash_minor + 1,
        )), *cohort[1:]),
        (replace(cohort[0], cash_flow=replace(
            cohort[0].cash_flow, debt_draw_minor=cohort[0].cash_flow.debt_draw_minor + 1,
        )), *cohort[1:]),
        (replace(cohort[0], production=replace(
            cohort[0].production, sold_units=cohort[0].production.sold_units + 1,
        )), *cohort[1:]),
    ):
        with pytest.raises(ValueError):
            catalog.release(public, statements=invalid)
        assert catalog.query()["through"] == head
        assert catalog.released_through == (public.day - 1, 0)
    catalog.release(public, statements=cohort)
    assert len(catalog.query(kind="statement")["records"]) == 5
    assert not catalog.query(kind="statement", through=head)["records"]


def test_statement_kind_is_opt_in_and_authenticated():
    world = generate_world(WorldConfig(42, firms=5, background_traders=10))
    plain, rich = _catalog(world), _catalog(world)
    projector = FinancialStatementProjector(world)
    for public in world.history[:3]:
        plain.release(public)
        rich.release(public, statements=projector.release(public))
    assert plain.query(kind="statement")["records"] == []
    token = "financial-statement-observation-token"
    with TestClient(create_information_app(rich, participant_observation_token=token)) as client:
        route = "/api/v1/economic-information"
        assert client.get(route, params={"kind": "statement"}).status_code == 401
        response = client.get(
            route, params={"kind": "statement", "symbol": world.firms[0].symbol},
            headers={"Authorization": "Bearer " + token},
        )
        assert response.status_code == 200
        assert len(response.json()["records"]) == 1
        assert response.json()["records"][0]["data"]["version"] == STATEMENT_VERSION
