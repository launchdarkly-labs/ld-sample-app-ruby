#!/usr/bin/env python3
"""Sets up LaunchDarkly for ToggleWear Mini.

This script does the "LaunchDarkly setup" steps in the README for you:

  1. Creates the project, if it does not exist yet.
  2. Creates the four segments and their rules.
  3. Creates the three flags, adds their targeting rules and turns them on.
  4. Creates the metric that counts "add-to-cart" events.
  5. Writes the SDK key and client-side ID to the .env file.

It is safe to run more than once. Anything that already exists is left alone.

Usage, from the project folder:

    python3 scripts/setup_launchdarkly.py

It needs a LaunchDarkly API access token with the Writer role (or higher).
Set it as LD_ACCESS_TOKEN, or the script asks you for it.

It only uses the Python standard library, so there is nothing to install.
"""

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request

# ---------------------------------------------------------------------------
# What to create. These match the tables in the README.
# ---------------------------------------------------------------------------

# Each segment has one rule: the `attribute` of a user is one of `values`.
SEGMENTS = [
    {"name": "Developers", "key": "developers", "attribute": "role", "values": ["developer"]},
    {"name": "Beta Testers", "key": "beta-testers", "attribute": "role", "values": ["beta"]},
    {"name": "Gold Members", "key": "gold-members", "attribute": "tier", "values": ["gold"]},
    {"name": "Platinum Members", "key": "platinum-members", "attribute": "tier", "values": ["platinum"]},
]

# Each flag has one rule: contexts in `segments` get the `serve` variation.
# Everyone else gets `default`, which is also served when the flag is off.
FLAGS = [
    {
        "name": "Announcement Offer",
        "key": "announcementOffer",
        "variations": ["free-shipping", "first-order-discount", "member-message"],
        "segments": ["gold-members", "platinum-members"],
        "serve": "member-message",
        "default": "free-shipping",
    },
    {
        "name": "Early Access Drop",
        "key": "earlyAccessDrop",
        "variations": [True, False],
        "segments": ["beta-testers", "developers"],
        "serve": True,
        "default": False,
    },
    {
        "name": "Member Pricing",
        "key": "memberPricing",
        "variations": [True, False],
        "segments": ["gold-members", "platinum-members"],
        "serve": True,
        "default": False,
    },
]

# The app sends a custom event with this key when a shopper adds a product
# to the cart. The metric counts those events.
METRIC = {"name": "Add to cart", "key": "add-to-cart", "event_key": "add-to-cart"}

ENV_FILE = ".env"

# ---------------------------------------------------------------------------
# Talking to the LaunchDarkly API
# ---------------------------------------------------------------------------

SEMANTIC_PATCH = "application/json; domain-model=launchdarkly.semanticpatch"


class LaunchDarklyApi:
    def __init__(self, base_url, token):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method, path, body=None, content_type="application/json"):
        """Sends one request. Returns (status, parsed JSON body).

        A 404 is returned to the caller, because "not found" is a normal
        answer when checking whether something exists. Any other error
        prints a message and stops the script.
        """
        data = json.dumps(body).encode() if body is not None else None
        while True:
            request = urllib.request.Request(self.base_url + path, data=data, method=method)
            request.add_header("Authorization", self.token)
            request.add_header("LD-API-Version", "20240415")
            request.add_header("User-Agent", "ld-sample-app-ruby-setup")
            if data is not None:
                request.add_header("Content-Type", content_type)
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    text = response.read().decode()
                    return response.status, json.loads(text) if text else {}
            except urllib.error.HTTPError as error:
                text = error.read().decode(errors="replace")
                if error.code == 429:
                    # Too many requests. Wait a moment and try again.
                    time.sleep(float(error.headers.get("Retry-After") or 2))
                    continue
                if error.code == 404:
                    return 404, {}
                stop(describe_error(error.code, text, method, path))
            except urllib.error.URLError as error:
                stop(f"Could not reach {self.base_url}: {error.reason}")


def describe_error(status, text, method, path):
    try:
        message = json.loads(text).get("message", text)
    except ValueError:
        message = text
    if status == 401:
        return "LaunchDarkly did not accept the access token. Check that you copied all of it."
    if status == 403:
        return f"The access token is not allowed to do this ({method} {path}). It needs the Writer role."
    return f"LaunchDarkly returned an error ({status}) for {method} {path}: {message}"


def stop(message):
    print(f"\nError: {message}", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# The setup steps
# ---------------------------------------------------------------------------


def ensure_project(api, project_key):
    status, _ = api.request("GET", f"/api/v2/projects/{project_key}")
    if status == 200:
        print(f"Project {project_key}: already exists")
        return
    # A new project comes with two environments: test and production.
    api.request("POST", "/api/v2/projects", {"name": "ToggleWear Mini", "key": project_key})
    print(f"Project {project_key}: created")


def get_environment(api, project_key, environment_key):
    status, environment = api.request(
        "GET", f"/api/v2/projects/{project_key}/environments/{environment_key}"
    )
    if status == 404:
        stop(
            f"The project {project_key} has no environment with the key {environment_key}. "
            "Choose another one with --environment."
        )
    return environment


def ensure_segment(api, project_key, environment_key, segment):
    path = f"/api/v2/segments/{project_key}/{environment_key}"
    status, existing = api.request("GET", f"{path}/{segment['key']}")
    if status == 404:
        api.request("POST", path, {"name": segment["name"], "key": segment["key"]})
        existing = {}
    if existing.get("rules"):
        print(f"Segment {segment['key']}: already has a rule, left alone")
        return

    rule = {
        "kind": "addRule",
        "clauses": [
            {
                "contextKind": "user",
                "attribute": segment["attribute"],
                "op": "in",
                "negate": False,
                "values": segment["values"],
            }
        ],
    }
    api.request(
        "PATCH",
        f"{path}/{segment['key']}",
        {"environmentKey": environment_key, "instructions": [rule]},
        SEMANTIC_PATCH,
    )
    print(f"Segment {segment['key']}: ready")


def ensure_flag(api, project_key, environment_key, flag):
    path = f"/api/v2/flags/{project_key}/{flag['key']}"
    status, existing = api.request("GET", f"{path}?env={environment_key}")
    if status == 404:
        default_index = flag["variations"].index(flag["default"])
        api.request(
            "POST",
            f"/api/v2/flags/{project_key}",
            {
                "name": flag["name"],
                "key": flag["key"],
                "variations": [{"value": value} for value in flag["variations"]],
                "defaults": {"onVariation": default_index, "offVariation": default_index},
                # Lets the JavaScript SDK in the browser see the flag.
                "clientSideAvailability": {"usingEnvironmentId": True, "usingMobileKey": False},
            },
        )
        status, existing = api.request("GET", f"{path}?env={environment_key}")

    if existing.get("environments", {}).get(environment_key, {}).get("rules"):
        print(f"Flag {flag['key']}: already has a rule, left alone")
        return

    # Rules refer to variations by ID, so look the IDs up by value.
    variation_ids = {json.dumps(v["value"]): v["_id"] for v in existing["variations"]}
    for value in (flag["serve"], flag["default"]):
        if json.dumps(value) not in variation_ids:
            stop(
                f"The flag {flag['key']} already exists, but it has no variation {json.dumps(value)}. "
                "Fix its variations in LaunchDarkly, or delete the flag and run this again."
            )
    serve_id = variation_ids[json.dumps(flag["serve"])]
    default_id = variation_ids[json.dumps(flag["default"])]

    instructions = [
        {
            "kind": "addRule",
            "variationId": serve_id,
            "clauses": [
                {
                    "contextKind": "user",
                    "attribute": "segmentMatch",
                    "op": "segmentMatch",
                    "negate": False,
                    "values": flag["segments"],
                }
            ],
        },
        {"kind": "updateFallthroughVariationOrRollout", "variationId": default_id},
        {"kind": "updateOffVariation", "variationId": default_id},
        {"kind": "turnFlagOn"},
    ]
    api.request(
        "PATCH", path, {"environmentKey": environment_key, "instructions": instructions}, SEMANTIC_PATCH
    )
    print(f"Flag {flag['key']}: ready and turned on")


def ensure_metric(api, project_key, metric):
    path = f"/api/v2/metrics/{project_key}"
    status, _ = api.request("GET", f"{path}/{metric['key']}")
    if status == 200:
        print(f"Metric {metric['key']}: already exists")
        return
    api.request(
        "POST",
        path,
        {
            "name": metric["name"],
            "key": metric["key"],
            "description": "Counts how often a shopper adds a product to the cart.",
            "kind": "custom",
            "eventKey": metric["event_key"],
            "isNumeric": False,
        },
    )
    print(f"Metric {metric['key']}: created")


def write_env_file(environment, overwrite):
    """Writes the two keys to .env. The SDK key is a secret, so it is never printed."""
    content = f"LD_SDK_KEY={environment['apiKey']}\nLD_CLIENT_KEY={environment['_id']}\n"
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE) as file:
            if file.read() == content:
                print(f"{ENV_FILE}: already has these keys")
                return
        if not overwrite:
            print(
                f"{ENV_FILE}: already exists with other content, so it was left alone.\n"
                "  Run this again with --overwrite-env to replace it."
            )
            return
    # Create the file so that only you can read it.
    descriptor = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(content)
    print(f"{ENV_FILE}: written")


def main():
    parser = argparse.ArgumentParser(description="Sets up LaunchDarkly for ToggleWear Mini.")
    parser.add_argument(
        "--project",
        default="togglewear-mini",
        help="project key to use. It is created if it does not exist (default: %(default)s)",
    )
    parser.add_argument(
        "--environment", default="test", help="environment key to use (default: %(default)s)"
    )
    parser.add_argument(
        "--base-url",
        default="https://app.launchdarkly.com",
        help="LaunchDarkly address, if yours is not the default",
    )
    parser.add_argument(
        "--overwrite-env", action="store_true", help="replace an existing .env file"
    )
    args = parser.parse_args()

    if not os.path.exists(".env.example"):
        stop("Run this from the project folder: python3 scripts/setup_launchdarkly.py")

    token = os.environ.get("LD_ACCESS_TOKEN", "").strip()
    if not token:
        token = getpass.getpass("LaunchDarkly API access token (it will not be shown): ").strip()
    if not token:
        stop("An access token is needed. Create one in LaunchDarkly under Account settings > Authorization.")

    api = LaunchDarklyApi(args.base_url, token)

    ensure_project(api, args.project)
    environment = get_environment(api, args.project, args.environment)
    for segment in SEGMENTS:
        ensure_segment(api, args.project, args.environment, segment)
    for flag in FLAGS:
        ensure_flag(api, args.project, args.environment, flag)
    ensure_metric(api, args.project, METRIC)
    write_env_file(environment, args.overwrite_env)

    print(f"\nDone. LaunchDarkly is set up in project {args.project}, environment {args.environment}.")


if __name__ == "__main__":
    main()
