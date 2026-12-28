# Existing single-round external wallet ration: minimal counterexample

Exact guarded PR56 runtime network_accounting.py SHA256 8fe92f998167f1cab52ab3fda62639d0d4dc04cf4bb76009af0c6ae858e4fa10. Original source commit 2e85e07689dfcf980e0ce253c6f6d599839bd71f, network_accounting.py lines 406–447 apportions finite external opening wallet first, then allocates stock. This research fixture only, no production change.

Run this fixture in exact package:
```python
from marketworld.scenarios.network_accounting import AccountedFirm, CompanyAccount, Inventory, AccountedNetwork, audit_accounted_days
from marketworld.scenarios.economic_network import NetworkFirm

firms = tuple(AccountedFirm(NetworkFirm(s, None, 10, 1, 10, 10), 1, 0, 0) for s in ('A', 'B'))
opening = (
    CompanyAccount('A', 0, Inventory(), Inventory(), Inventory(), Inventory(), 0),
    CompanyAccount('B', 0, Inventory(), Inventory(), Inventory(), Inventory(10, 50), 0),
)
network = AccountedNetwork(firms, opening, 100)
day = network.advance(0, [], {'A': 10, 'B': 10}, capacity_limits={'A': 0, 'B': 0})
audit = audit_accounted_days(firms, opening, 100, [day])
assert [(x.supplier, x.requested_units, x.affordable_units, x.units, x.payment_minor) for x in day.settlements] == [
    ('A', 10, 5, 0, 0), ('B', 10, 5, 5, 50),
]
assert day.opening_external_cash_minor == 100 and day.closing_external_cash_minor == 50
assert network.account('B').output.units == 5 and network.account('B').cash_minor == 50
assert audit['initial_money_minor'] == audit['final_money_minor'] == 100
print(audit)
```

Observed: opening offers A quantity0,B quantity10, both price10 and offer day−1. Both demand10, each gets opening nominal allocation50. A paid zero, B paid50 for5 units; remaining B inventory5, remaining external cash50. Independent audit reports days1, firms2, final consumed units5, final paid50, total initial/final cash100, production/internal/service zero.

This is intentional single simultaneous-round proportional budget rationing, followed by stock rationing, not an arithmetic or accounting defect. If model objectives require external consumers to reroute unused budget toward already-requested available goods, it is a genuine fulfillment limitation. A versioned policy could redistribute the residual only against remaining affordable and stocked demand at the same opening offers, with deterministic rationing and conservation, but that represents a separate behavior assumption. Do not modify current nominal-demand candidate; verify objective first. No second round was performed, and no market-wide empirical prevalence claimed.
