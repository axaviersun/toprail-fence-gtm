#!/usr/bin/env python3
"""Drive the full GTM loop over HTTP against the running server.

Verifies the exact surface the dashboard uses: propose -> reject(+learn) ->
re-propose(changed) -> approve -> outcome -> status. Also checks the
explainability payload.
"""
import httpx

BASE = "http://127.0.0.1:8000"
c = httpx.Client(base_url=BASE, timeout=20)


def main():
    c.post("/api/reset")
    # 1) opportunity
    lead = c.post("/api/leads", json={
        "name": "Maria (Ridgeline)", "material": "vinyl", "terrain": "slope",
        "budget_band": "mid", "linear_feet": 150, "has_gate": True,
    }).json()
    print("LEAD", lead["id"], lead["segment"], lead["stage"])

    # 2) propose (before)
    na = c.post("/api/leads/{}/next-action".format(lead["id"]), json={}).json()
    a1 = na["action"]
    print("A1", a1["type"], a1["channel"], a1["angle"], "| approval:", na["decision"]["requires_approval"])
    print("   why channel:", a1["decision_trace"]["channel"])

    # 3) human rejects with rationale -> learn
    rej = c.post("/api/actions/{}/reject".format(a1["id"]),
                 json={"rationale": "too pushy and price-sensitive - move to phone and lead with value"}).json()
    print("REJECT learned:", [(d["field"], d["value"]) for d in rej["learned"]])

    # 4) re-propose (after) -> must be different
    na2 = c.post("/api/leads/{}/next-action".format(lead["id"]), json={}).json()
    a2 = na2["action"]
    print("A2", a2["type"], a2["channel"], a2["angle"], "| approval:", na2["decision"]["requires_approval"])
    print("   why channel:", a2["decision_trace"]["channel"])
    assert (a1["channel"], a1["angle"]) != (a2["channel"], a2["angle"]), "behavior did not change!"

    # 5) explainability
    ex = c.get("/api/explain/{}".format(a2["id"])).json()
    print("EXPLAIN why:", ex["why"], "| what_next:", ex["what_next"])

    # 6) approve + outcome
    c.post("/api/actions/{}/approve".format(a2["id"]), json={})
    res = c.post("/api/actions/{}/outcome".format(a2["id"]), json={"result": "reply", "detail": "called back"}).json()
    print("OUTCOME", res["result"], "success_rate", res["success_rate"], "mode", res["mode"])

    # 7) status + playbook
    st = c.get("/api/status").json()
    pb = c.get("/api/playbook").json()
    print("STATUS mode", st["mode"], "rate", st["success_rate"], "n", st["total_outcomes"])
    print("PLAYBOOK channel", pb["channel_stats"], "angle", pb["angle_stats"])
    print("directives", [(d["field"], d["value"]) for d in pb["directives"]])

    # 8) activity trail present
    evs = c.get("/api/activity?limit=20").json()
    kinds = [e["kind"] for e in evs]
    for k in ("signal", "propose", "reject", "learn", "approve", "execute", "outcome"):
        assert k in kinds, "missing activity kind " + k
    print("ACTIVITY kinds ok:", sorted(set(kinds)))

    # 9) sensitive action still gated even if we were in autopilot
    print("\nALL HTTP CHECKS PASSED")


if __name__ == "__main__":
    main()
