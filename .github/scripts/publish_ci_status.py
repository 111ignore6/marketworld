"""Mirror a trusted push job outcome and run pointer to commit statuses."""

import json
import os
from urllib.request import Request, urlopen


def main() -> None:
    repository = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    run_id = os.environ["GITHUB_RUN_ID"]
    state = {"success": "success", "failure": "failure", "cancelled": "error"}[
        os.environ["MW_CI_STATUS"]
    ]
    target = f"{os.environ['GITHUB_SERVER_URL']}/{repository}/actions/runs/{run_id}"
    payload = json.dumps({
        "state": state,
        "context": "mw-ci/" + os.environ["MW_CI_CONTEXT"],
        "description": f"Workflow step outcome: {state}; run {run_id}",
        "target_url": target,
    }).encode("utf-8")
    endpoint = f"{os.environ['GITHUB_API_URL']}/repos/{repository}/statuses/{sha}"
    request = Request(
        endpoint, data=payload, method="POST",
        headers={
            "Authorization": "Bearer " + os.environ["MW_CI_TOKEN"],
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=20) as response:
        if response.status != 201:
            raise RuntimeError(f"CI status publication returned {response.status}")
    print(f"Published CI run pointer: {target}")


if __name__ == "__main__":
    main()
