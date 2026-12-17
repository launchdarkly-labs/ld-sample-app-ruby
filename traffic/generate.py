#!/usr/bin/env python3
"""Traffic generator for the ToggleWear Mini guarded rollout.

A guarded rollout needs two things that one person clicking through the
store cannot give it: many different shoppers, and a metric that moves.
This script plays the part of those shoppers.

For each shopper it does what the store does:

  1. It asks LaunchDarkly for the value of the `earlyAccessDrop` flag.
  2. It sends the `add-to-cart` event if that shopper buys something.

How many shoppers buy depends on the mode:

  healthy     Shoppers who get the drop buy a little more often.
  regression  Shoppers who get the drop buy much less often. This is the
              problem that the guarded rollout finds and rolls back.
  off         No traffic. The script waits for the mode to change.

Set the mode with the TRAFFIC_MODE environment variable or with --mode.
If your LaunchDarkly project has a string flag with the key `trafficMode`,
its value wins, so you can change the mode while the script runs.

This file is the same in every ToggleWear Mini sample. Its source is
https://github.com/launchdarkly-labs/ld-sample-app-common. Change it
there, not here.
"""

import argparse
import hashlib
import os
import signal
import sys
import time
from pathlib import Path

from ldclient import Context, LDClient
from ldclient.config import Config

# The flag that the guarded rollout is on, and the event its metric counts.
FLAG_KEY = "earlyAccessDrop"
EVENT_KEY = "add-to-cart"

# An optional flag that changes the mode while the script runs.
MODE_FLAG_KEY = "trafficMode"
MODES = ("off", "healthy", "regression")

# The share of shoppers who add something to the cart, for each mode.
# "control" is a shopper without the drop. "treatment" is one with it.
CART_RATES = {
    "healthy": {"control": 0.30, "treatment": 0.33},
    "regression": {"control": 0.30, "treatment": 0.12},
}

# What a shopper can add to the cart. Only shoppers with the drop see the
# early access products.
REGULAR_PRODUCTS = ["ToggleWear Cap", "Enamel Mug Set", "Sticker Pack", "Canvas Tote"]
EARLY_ACCESS_PRODUCTS = ["ToggleWear Hoodie", "ToggleWear Tee", "Bucket Hat", "Checkerboard Socks"]

# How often to check the mode flag and to print a status line, in seconds.
MODE_CHECK_SECONDS = 5
STATUS_SECONDS = 10

# How long one try to connect to LaunchDarkly can take, in seconds.
CONNECT_SECONDS = 5


def read_sdk_key():
    """Returns the SDK key from the environment, or from a .env file.

    The .env file of the sample is in the folder above this one.
    """
    key = os.environ.get("LD_SDK_KEY", "").strip()
    if key:
        return key
    for env_file in (Path(__file__).resolve().parent.parent / ".env", Path.cwd() / ".env"):
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "LD_SDK_KEY" and value.strip():
                return value.strip().strip("\"'")
    return ""


def shopper_context(number):
    """Builds the context for one made-up shopper.

    These shoppers are in no segment, so each one gets the flag's default
    rule. That is the rule the guarded rollout is on.
    """
    return (
        Context.builder(f"shopper-{number}")
        .kind("user")
        .name(f"Shopper {number}")
        .set("role", "shopper")
        .set("tier", "none")
        .build()
    )


def fraction(text):
    """Turns a string into a number from 0 to 1 that is always the same."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def buys(context_key, rate):
    """Says whether this shopper adds something to the cart.

    The answer for one shopper is always the same for one rate. A shopper
    who comes back does not become a new buyer, so the share of buyers
    stays at the rate however long the script runs.
    """
    return fraction(f"{EVENT_KEY}:{context_key}") < rate


def pick_product(context_key, has_drop):
    products = REGULAR_PRODUCTS + (EARLY_ACCESS_PRODUCTS if has_drop else [])
    return products[int(fraction(f"product:{context_key}") * len(products))]


def current_mode(client, fallback):
    """Reads the mode from the `trafficMode` flag, if the project has one."""
    context = Context.builder("traffic-generator").kind("service").name("Traffic generator").build()
    mode = client.variation(MODE_FLAG_KEY, context, fallback)
    return mode if mode in MODES else fallback


def connect(sdk_key, start_wait):
    """Connects to LaunchDarkly. Returns the client, or None if it cannot.

    One try is enough on your computer. In a container that starts at the
    same time as a new LaunchDarkly project, the first tries can fail, so
    this tries again until `start_wait` seconds have passed.
    """
    deadline = time.monotonic() + start_wait
    while True:
        client = LDClient(config=Config(sdk_key), start_wait=CONNECT_SECONDS)
        if client.is_initialized():
            return client
        client.close()
        if time.monotonic() + CONNECT_SECONDS > deadline:
            return None
        print("LaunchDarkly SDK is not ready yet. Trying again.", flush=True)
        time.sleep(CONNECT_SECONDS)


def parse_arguments():
    parser = argparse.ArgumentParser(description="Sends shopper traffic for the ToggleWear Mini guarded rollout.")
    parser.add_argument(
        "--mode",
        choices=MODES,
        default=os.environ.get("TRAFFIC_MODE", "healthy"),
        help="what the traffic looks like (default: TRAFFIC_MODE, or healthy)",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=float(os.environ.get("TRAFFIC_RATE", "10")),
        help="shopper visits each second (default: TRAFFIC_RATE, or 10)",
    )
    parser.add_argument(
        "--shoppers",
        type=int,
        default=int(os.environ.get("TRAFFIC_SHOPPERS", "5000")),
        help="how many different shoppers there are (default: TRAFFIC_SHOPPERS, or 5000)",
    )
    parser.add_argument("--visits", type=int, default=0, help="stop after this many visits (default: never stop)")
    parser.add_argument(
        "--start-wait",
        type=float,
        default=float(os.environ.get("TRAFFIC_START_WAIT", "5")),
        help="how many seconds to keep trying to connect to LaunchDarkly (default: TRAFFIC_START_WAIT, or 5)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="do not connect to LaunchDarkly; every flag uses its fallback value and no event is sent",
    )
    arguments = parser.parse_args()
    if arguments.mode not in MODES:
        parser.error(f"TRAFFIC_MODE must be one of: {', '.join(MODES)}")
    if arguments.rate <= 0 or arguments.shoppers <= 0:
        parser.error("--rate and --shoppers must be more than zero")
    return arguments


def main():
    arguments = parse_arguments()

    if arguments.dry_run:
        client = LDClient(config=Config("dry-run", offline=True))
    else:
        sdk_key = read_sdk_key()
        if not sdk_key:
            print("LD_SDK_KEY is not set. Set it in the environment or in the .env file of the sample.", file=sys.stderr)
            return 1
        client = connect(sdk_key, arguments.start_wait)
        if client is None:
            print("LaunchDarkly SDK failed to initialize. Check the SDK key.", file=sys.stderr)
            return 1
    print("LaunchDarkly SDK successfully initialized!", flush=True)

    # Stop cleanly on Ctrl+C and when a container is told to stop.
    stopping = []
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_number, lambda *_: stopping.append(True))

    mode = current_mode(client, arguments.mode)
    print(f"Traffic generator is running: mode {mode}, {arguments.rate:g} visits a second, {arguments.shoppers} shoppers")

    counts = {"control": [0, 0], "treatment": [0, 0]}  # [visits, add-to-cart events]
    visits = 0
    last_mode_check = last_status = time.monotonic()
    pause = 1 / arguments.rate

    while not stopping and not (arguments.visits and visits >= arguments.visits):
        now = time.monotonic()

        if now - last_mode_check >= MODE_CHECK_SECONDS:
            last_mode_check = now
            new_mode = current_mode(client, arguments.mode)
            if new_mode != mode:
                mode = new_mode
                print(f"Mode changed to {mode}")

        if now - last_status >= STATUS_SECONDS:
            last_status = now
            print(
                f"mode {mode}: "
                f"without the drop {counts['control'][1]}/{counts['control'][0]} added to cart, "
                f"with the drop {counts['treatment'][1]}/{counts['treatment'][0]} added to cart",
                flush=True,
            )

        if mode == "off":
            time.sleep(1)
            continue

        # One visit: the same two calls that the store makes for a shopper.
        context = shopper_context(visits % arguments.shoppers + 1)
        has_drop = client.variation(FLAG_KEY, context, False)
        group = "treatment" if has_drop else "control"
        counts[group][0] += 1
        if buys(context.key, CART_RATES[mode][group]):
            client.track(EVENT_KEY, context, data={"product": pick_product(context.key, has_drop)})
            counts[group][1] += 1

        visits += 1
        time.sleep(pause)

    # Close the client so that the last events are sent.
    client.close()
    print(
        f"Sent {visits} visits: "
        f"without the drop {counts['control'][1]}/{counts['control'][0]} added to cart, "
        f"with the drop {counts['treatment'][1]}/{counts['treatment'][0]} added to cart"
    )
    print("Service closed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
