"""External probe of current, authenticated public information over real HTTP."""

import json
import runpy
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

decide = runpy.run_path(
    str(Path(__file__).with_name("economic_execution_probe.py")),
)["decide"]

NETWORK_MODEL = "economic-network-accounting-v2"
NETWORK_STATEMENT = "marketworld-network-financial-statement-v2"


def verify_network_statement(statement, disclosure):
    """Independent standard-library arithmetic on only released public fields."""
    if statement["version"] != NETWORK_STATEMENT:
        raise RuntimeError("wrong network statement version")
    a, b = statement["opening_balance_sheet"], statement["closing_balance_sheet"]
    p, inc, cf = statement["production"], statement["income_statement"], statement["cash_flow"]
    for sheet in (a, b):
        buckets = [sheet[k] for k in (
            "raw_inventory", "input_inventory", "in_transit_inventory", "output_inventory",
        )]
        for bucket in buckets:
            if (
                type(bucket["units"]) is not int or type(bucket["cost_minor"]) is not int
                or min(bucket["units"], bucket["cost_minor"]) < 0
                or (bucket["units"] == 0 and bucket["cost_minor"] != 0)
            ):
                raise RuntimeError("invalid released network inventory")
        if (
            sheet["inventory_minor"] != sum(v["cost_minor"] for v in buckets)
            or sheet["debt_minor"] != 0
            or sheet["total_assets_minor"] != sheet["cash_minor"] + sheet["inventory_minor"]
            + sheet["fixed_assets_minor"]
            or sheet["book_equity_minor"] != sheet["total_assets_minor"]
        ):
            raise RuntimeError("released network balance sheet differs")
    if (
        inc["revenue_minor"] != (
            inc["intercompany_revenue_minor"] + inc["final_demand_revenue_minor"]
        )
        or inc["intercompany_revenue_minor"] != cf["intercompany_receipts_minor"]
        or inc["final_demand_revenue_minor"] != cf["final_demand_receipts_minor"]
        or inc["gross_profit_minor"] != inc["revenue_minor"] - inc["cogs_minor"]
        or inc["operating_expense_minor"] != cf["operating_payments_minor"]
        or inc["net_income_minor"] != inc["gross_profit_minor"] - inc["operating_expense_minor"]
        or cf["net_cash_change_minor"] != inc["revenue_minor"] - cf["input_purchase_payments_minor"]
        - cf["conversion_payments_minor"] - cf["operating_payments_minor"]
        or cf["net_operating_cash_minor"] != cf["net_cash_change_minor"]
        or b["cash_minor"] - a["cash_minor"] != cf["net_cash_change_minor"]
        or b["book_equity_minor"] - a["book_equity_minor"] != inc["net_income_minor"]
        or b["inventory_minor"] - a["inventory_minor"] != cf["input_purchase_payments_minor"]
        + cf["conversion_payments_minor"] - inc["cogs_minor"]
        or (b["book_equity_minor"], inc["net_income_minor"], inc["revenue_minor"])
        != (disclosure["book_equity_minor"], disclosure["income_minor"],
            disclosure["revenue_minor"])
    ):
        raise RuntimeError("released network income or cash flow differs")
    if (
        a["in_transit_inventory"] != {
            "units": p["received_input_units"], "cost_minor": p["received_input_cost_minor"],
        }
        or b["in_transit_inventory"] != {
            "units": p["purchased_input_units"], "cost_minor": cf["input_purchase_payments_minor"],
        }
    ):
        raise RuntimeError("released in-transit inventory differs")
    if p["primary_raw_reserve"]:
        field = "raw_inventory"
        if any((p["purchased_input_units"], p["received_input_units"])):
            raise RuntimeError("primary reserve has a supplier delivery")
        available_units, available_cost = a[field]["units"], a[field]["cost_minor"]
    else:
        field = "input_inventory"
        available_units = a[field]["units"] + p["received_input_units"]
        available_cost = a[field]["cost_minor"] + p["received_input_cost_minor"]
    consumed = p["consumed_input_units"]
    cost = available_cost * consumed // available_units if available_units else 0
    sold = p["sold_intercompany_units"] + p["sold_final_demand_units"]
    output = a["output_inventory"]
    cogs = output["cost_minor"] * sold // output["units"] if output["units"] else 0
    if (
        not 0 <= consumed <= available_units or not 0 <= sold <= output["units"]
        or cost != p["consumed_input_cost_minor"] or cogs != inc["cogs_minor"]
        or b[field]["units"] != available_units - consumed
        or b[field]["cost_minor"] != available_cost - cost
        or b["output_inventory"]["units"] != output["units"] - sold + p["produced_output_units"]
        or b["output_inventory"]["cost_minor"] != output["cost_minor"] - cogs + cost
        + cf["conversion_payments_minor"]
    ):
        raise RuntimeError("released network production cost differs")


def verify_information(request):
    info = request["public_information_http"]
    endpoint = info["url"]
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise RuntimeError("information probe accepts loopback only")
    headers = {"Authorization": "Bearer " + info["observation_token"]}
    query = urlencode({"through": info["through"], "kind": "news", "limit": 16})
    with urlopen(Request(endpoint + "?" + query, headers=headers), timeout=2) as response:
        result = json.load(response)
    current = {"day": request["world"]["day"], "window": request["world"]["window"]}
    if result["through"] != info["through"] or result["snapshot_release"] != current:
        raise RuntimeError("information visibility does not match decision")
    if any(
        (row["release_day"], row["release_window"]) > (current["day"], current["window"])
        for row in result["records"]
    ):
        raise RuntimeError("unreleased public information")
    if request.get("world_model") == NETWORK_MODEL and (
        info.get("financial_statement_version") not in (None, NETWORK_STATEMENT)
    ):
        raise RuntimeError("network world announced an incompatible statement version")
    if info.get("financial_statement_version") and current["window"] == 0:
        query = urlencode({
            "through": info["through"], "kind": "statement", "limit": 128,
            "from_day": current["day"], "to_day": current["day"],
        })
        with urlopen(Request(endpoint + "?" + query, headers=headers), timeout=2) as response:
            filings = json.load(response)
        if len(filings["records"]) != len(request["world"]["disclosures"]):
            raise RuntimeError("financial disclosure cohort differs")
        by_symbol = {item["symbol"]: item for item in request["world"]["disclosures"]}
        if {record["symbol"] for record in filings["records"]} != set(by_symbol):
            raise RuntimeError("released statement symbol cohort differs")
        for record in filings["records"]:
            statement = record["data"]
            balance = statement["closing_balance_sheet"]
            opening = statement["opening_balance_sheet"]
            flow = statement["cash_flow"]
            if (
                statement["published_day"] != current["day"]
                or statement["effective_day"] != current["day"] - 2
                or balance["total_assets_minor"] != (
                    balance["debt_minor"] + balance["book_equity_minor"]
                )
                or balance["cash_minor"] - opening["cash_minor"] != flow["net_cash_change_minor"]
            ):
                raise RuntimeError("financial disclosure timing or accounting identity differs")
            if info.get("financial_statement_version") == NETWORK_STATEMENT:
                verify_network_statement(statement, by_symbol[record["symbol"]])
    if request["round"] == 1:
        try:
            request_future = Request(
                endpoint + "?" + urlencode({"through": info["through"] + 1}), headers=headers,
            )
            with urlopen(request_future, timeout=2):
                raise RuntimeError("future cursor was accepted")
        except HTTPError as exc:
            if exc.code != 400:
                raise


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        verify_information(request)
        print(json.dumps(decide(request)), flush=True)
