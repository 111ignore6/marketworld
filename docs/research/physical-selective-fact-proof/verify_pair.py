"""Offline verification of archived sanitized native receipts; not raw DB re-certification."""
import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

PAIR_SHA = "15c4503a2bf648aef72bc32932de833bc2a6da323873e71efb4e886190645f5a"
PRIOR_SHA = "72d34c4f95ff08beba1cf8cb80a2e831dd089747ef6254ada0fa2e65db323a4e"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def archive(raw, digest):
    require(hashlib.sha256(raw).hexdigest() == digest, "original archive digest differs")
    with zipfile.ZipFile(io.BytesIO(raw)) as f:
        require(f.testzip() is None, "ZIP CRC differs")
        return {name: json.loads(f.read(name)) for name in f.namelist()}


def canon_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def compare(pair_bytes, prior_bytes):
    pair = archive(pair_bytes, PAIR_SHA)
    prior = archive(prior_bytes, PRIOR_SHA)
    result = pair["fact-pair-result.json"]
    control, selective = result["rows"]
    old = prior["adverse.json"]
    require(result["status"] == "verified"
            and prior["pair-result.json"]["status"] == "verified"
            and prior["pair-result.json"]["rows"][1] == old
            and pair["control.json"] == control and pair["selective.json"] == selective,
            "original aggregate/arm evidence differs")
    require(all(result["comparison"][k] == old[k] for k in (
        "ledger_sha256","history_boundary","pre_release_public_sha256",
        "prehistory_sha256","public_release","valuation","actual_tape","reaction",
    )), "embedded comparator differs")
    for row in (control, selective):
        t = row["actual_tape"]
        require(row["status"] == "verified" and row["participant_windows"] == 180
                and t["ledger_and_tape_replayed"] is True
                and len(t["complete_sealed_head_sha256"]) == 64
                and row["ranking_eligible"] is row["score_eligible"] is False,
                "native individual chain or market replay evidence differs")
        require(row["live_receipt"]["before"] == row["live_receipt"]["after"]
                == row["live_receipt"]["request"]["boundary"],
                "actual accepted physical boundary snapshot changed")
    for key in ("ledger_sha256","history_boundary","pre_release_public_sha256",
                "prehistory_sha256","public_release"):
        require(control[key] == selective[key] == old[key], "economic discrepancy: " + key)
    for key in old["actual_tape"]:
        if key != "complete_sealed_head_sha256":
            require(control["actual_tape"][key] == old["actual_tape"][key],
                    "control semantic comparator discrepancy: " + key)
    require(control["valuation"] == old["valuation"], "control outcome discrepancy")
    for key in ("pre_disclosure_prefix_sha256","pre_disclosure_actions",
                "reaction_actions","reaction_fills"):
        require(control["reaction"][key] == old["reaction"][key],
                "control reaction mismatch: " + key)
    require(control["live_receipt"]["before"] == selective["live_receipt"]["before"]
            and control["reaction"]["common_pre_D6_sha256"] ==
                selective["reaction"]["common_pre_D6_sha256"]
            and control["reaction"]["common_pre_D6_actions"] ==
                selective["reaction"]["common_pre_D6_actions"] == 31603
            and control["actual_tape"]["public_projection_sha256"] ==
                selective["actual_tape"]["public_projection_sha256"],
            "pre-treatment market or public exogenous world differs")
    require(control["participant_private_packets"] == []
            and control["private_fact_evidence"] is None,
            "control packet leakage")
    received = selective["participant_private_packets"]
    require(len(received) == 1 and (received[0]["round"],received[0]["tick"]) == (37,157),
            "selective packet wrong boundary")
    packet = received[0]["private_fact"]
    require(set(packet) == {"version","issuer","kind","recipient_id","release_day",
                            "release_window","action","content_sha256"},
            "unexpected participant packet field")
    command = selective["live_receipt"]["command"]
    action = {k: command[k] for k in (
        "target_kind","target","effective_day","duration_days",
        "capacity_bps","demand_bps","service_bps",
    )}
    action.update({"public_release_day":command["release_day"],
                   "public_release_window":command["release_window"]})
    require(packet["action"] == action and packet["recipient_id"] == "entrant"
            and (packet["release_day"],packet["release_window"]) == (6,0)
            and packet["content_sha256"] == canon_digest(
                {k:v for k,v in packet.items() if k != "content_sha256"},
            ),
            "authorized actual packet differs from committed physical action")
    fact = selective["private_fact_evidence"]
    require(fact["delivery_count"] == 1 and fact["packet_sha256"] == canon_digest(packet)
            and fact["candidate_ledger_sha256"] == selective["ledger_sha256"]
            and fact["acceptance_receipt_sha256"] == canon_digest(selective["live_receipt"]),
            "private acceptance provenance differs")
    sales = {}
    for label,row in (("control",control),("selective",selective)):
        fills = row["reaction"]["reaction_fills"]
        sales[label] = { "first_tick":min(f["executed_at"] for f in fills),
                         "fills":len(fills),
                         "quantity":sum(f["quantity"] for f in fills),
                         "gross_minor":sum(f["quantity"]*f["price_ticks"] for f in fills)}
        require(sales[label]["gross_minor"] == row["reaction"]["gross_sale_minor"],
                "actual gross sale arithmetic differs")
    require(sales["control"]["first_tick"] == 181
            and sales["selective"]["first_tick"] == 157
            and sales["control"]["quantity"] == sales["selective"]["quantity"],
            "early/late actual order quantity or timing mismatch")
    return {
        "status":"archived-sanitized-evidence-verified",
        "original_native_status":result["status"],"raw_db_reverified_offline":False,
        "known_engineering_seed":result["seed"],"sales":sales,
        "executable_return_delta_bps":round(10000*(
            selective["valuation"]["full_liquidation_return"]
            -control["valuation"]["full_liquidation_return"]),8),
        "mark_return_delta_bps":round(10000*(
            selective["valuation"]["marked_return"]-control["valuation"]["marked_return"]),8),
        "scope":"one known seed, identical exogenous physical action, deterministic response",
        "not_ranking_eligible":True,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pair", type=Path)
    p.add_argument("prior", type=Path)
    a = p.parse_args()
    print(json.dumps(compare(a.pair.read_bytes(),a.prior.read_bytes()),sort_keys=True))
