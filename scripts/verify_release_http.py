"""CI-only HTTPS pilot API acceptance, no deployment or external destinations."""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import ssl
import time
import urllib.request
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", choices=["https://localhost:18443"], required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--phase", choices=["enqueue", "validate"], required=True)
    parser.add_argument("--run-file", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RELEASE_STACK_TEST") != "1":
        raise ValueError("Isolated CI only")
    password = os.environ["PILOT_BOOTSTRAP_PASSWORD"]

    def session(email: str):
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(args.ca))),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

        def call(path: str, method: str = "GET", payload=None, csrf: str = ""):
            headers = {"Content-Type":"application/json","Accept":"application/json"}
            if csrf:
                headers["X-CSRF-Token"] = csrf
            data = json.dumps(payload).encode() if payload is not None else None
            with opener.open(urllib.request.Request(args.base+path, data=data, headers=headers, method=method),timeout=15) as response:
                return json.load(response)

        auth = call("/api/v1/auth/login", "POST", {"email":email,"password":password})
        return call, auth["csrf_token"]

    if args.phase == "enqueue":
        call, csrf = session("planner@syn-lab.local")
        site_id = call("/api/v1/sites")[0]["id"]
        order_id = call(f"/api/v1/orders?site_id={site_id}&schedulable=true")[0]["id"]
        run = call("/api/v1/optimization-runs", "POST", {
            "site_id":site_id,"plan_name":"CI TLS restart",
            "horizon_start":"2026-12-14T05:00:00Z","horizon_end":"2027-01-10T05:00:00Z",
            "order_ids":[order_id],"max_time_seconds":5,
        }, csrf)
        assert run["status"] == "queued" and not run["plan_id"]
        args.run_file.write_text(run["id"])
        print("PASS HTTPS authenticated enqueue while worker stopped")
    else:
        call, _ = session("planner@syn-lab.local")
        run_id = args.run_file.read_text().strip()
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            run = call(f"/api/v1/optimization-runs/{run_id}")
            if run["status"] not in ("queued","running"):
                break
            time.sleep(.5)
        assert run["status"] in ("optimal","feasible") and run["plan_id"], run["status"]
        plan = call(f"/api/v1/plans/{run['plan_id']}")
        assert plan["status"] == "draft"
        manager, csrf = session("manager@syn-lab.local")
        approved = manager(f"/api/v1/plans/{plan['id']}/approve","POST",{"expected_row_version":plan["row_version"]},csrf)
        assert approved["status"] == "approved"
        active = manager(f"/api/v1/plans/{plan['id']}/activate","POST",{"expected_row_version":approved["row_version"]},csrf)
        assert active["plan"]["status"] == "active"
        print("PASS Redis durable queue after worker restart; worker draft and human approval/activation")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
