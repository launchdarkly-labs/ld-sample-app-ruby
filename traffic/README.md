# Guarded rollout traffic

This folder holds a traffic generator for ToggleWear Mini. Use it to see a
LaunchDarkly [guarded rollout](https://launchdarkly.com/docs/home/releases/guarded-rollouts)
find a problem and roll the change back.

> This folder is the same in every ToggleWear Mini sample. Its source is
> [ld-sample-app-common](https://github.com/launchdarkly-labs/ld-sample-app-common).
> Change it there, not here.

## Why you need it

A guarded rollout releases a change to a few people at a time. While it
does that, it compares a metric between the people who have the change and
the people who do not. That needs many different shoppers and many events.
One person who clicks through the store cannot give it either.

The generator plays the part of those shoppers. For each shopper it does
the same two things that the store does:

1. It asks LaunchDarkly for the value of the `earlyAccessDrop` flag.
2. It sends the `add-to-cart` event if that shopper buys something.

It talks to LaunchDarkly directly, so the store does not have to run.

## The story

ToggleWear wants to give the early access drop to every shopper. The
`earlyAccessDrop` flag already serves the drop to beta testers and
developers. Now you change its default rule from `false` to `true` with a
guarded rollout, and you watch the `add-to-cart` metric.

| Mode | Shoppers without the drop | Shoppers with the drop | What the rollout does |
| --- | --- | --- | --- |
| `healthy` | 30% add to cart | 33% add to cart | It goes to the end |
| `regression` | 30% add to cart | 12% add to cart | It finds the drop and rolls back |
| `off` | no traffic | no traffic | It waits |

## Requirements

- Python 3.10 or later
- Guarded rollouts in your LaunchDarkly plan
- The LaunchDarkly setup of this sample. The setup script creates the
  `earlyAccessDrop` flag and the `add-to-cart` metric.
- The **SDK key** of your environment. The server samples already have it
  in their `.env` file. For the other samples, copy it from
  **Project settings**, then **Environments**, in LaunchDarkly.

## Run it

Run these commands from the folder of the sample:

```sh
python3 -m venv traffic/.venv
traffic/.venv/bin/pip install --requirement traffic/requirements.txt
traffic/.venv/bin/python traffic/generate.py
```

On Windows, use `traffic\.venv\Scripts\` in place of `traffic/.venv/bin/`.

The generator reads `LD_SDK_KEY` from the environment. If it is not there,
it reads it from the `.env` file of the sample. If your sample has no SDK
key in its `.env` file, give it on the command line:

```sh
LD_SDK_KEY=<your SDK key> traffic/.venv/bin/python traffic/generate.py
```

You see this:

```
LaunchDarkly SDK successfully initialized!
Traffic generator is running: mode healthy, 10 visits a second, 5000 shoppers
mode healthy: without the drop 31/100 added to cart, with the drop 0/0 added to cart
```

Stop it with Ctrl+C.

## Start the guarded rollout

1. Start the generator and leave it running.
2. In LaunchDarkly, open the `earlyAccessDrop` flag and go to the
   **Targeting** tab.
3. On the **Default rule**, click **Edit**.
4. From the **Serve** menu, select **Guarded rollout**.
5. Choose `true` as the variation to roll out.
6. Under **Metrics to monitor**, select **Add to cart**, and check
   **Auto rollback**.
7. Under **Target by**, keep `user`.
8. Select a **Rollout duration**. A short custom schedule is best for a
   first try.
9. Click **Review and save**, then **Save changes**.

The status line of the generator now shows shoppers with the drop. The
flag's **Monitoring** tab shows the metric for both groups.

## Cause a regression

Stop the generator and start it again in the `regression` mode:

```sh
traffic/.venv/bin/python traffic/generate.py --mode regression
```

Shoppers who get the drop now buy much less often. LaunchDarkly sees the
drop in the metric, rolls the default rule back to `false`, and sends you a
notification. How long that takes depends on the rollout duration you
chose and on how much traffic there is.

To try again, start a new guarded rollout on the flag.

## Change the mode while it runs

You can change the mode from LaunchDarkly, without a restart. Create a
flag for it:

1. Create a **string** flag with the key `trafficMode`.
2. Give it three variations: `off`, `healthy`, and `regression`.
3. Turn it on and serve the mode you want.

The generator checks this flag every five seconds. When the flag exists,
its value wins over `--mode` and `TRAFFIC_MODE`.

## Options

| Option | Environment variable | Default | What it does |
| --- | --- | --- | --- |
| `--mode` | `TRAFFIC_MODE` | `healthy` | `off`, `healthy`, or `regression` |
| `--rate` | `TRAFFIC_RATE` | `10` | Shopper visits each second |
| `--shoppers` | `TRAFFIC_SHOPPERS` | `5000` | How many different shoppers there are |
| `--visits` | | never stop | Stop after this many visits |
| `--start-wait` | `TRAFFIC_START_WAIT` | `5` | Seconds to keep trying to connect to LaunchDarkly. The container image uses 180. |
| `--dry-run` | | | Do not connect to LaunchDarkly |

Each shopper is a context of the kind `user` with a key such as
`shopper-42`. These contexts appear in your LaunchDarkly account and count
in its usage. Make `--shoppers` smaller if that matters to you. A rollout
needs enough shoppers to compare, so do not make it very small.

## Run it in a container

```sh
docker build -t togglewear-traffic traffic
docker run --rm -e LD_SDK_KEY=<your SDK key> -e TRAFFIC_MODE=healthy togglewear-traffic
```

## Troubleshooting

**`LD_SDK_KEY is not set`**: the generator found no SDK key. Set
`LD_SDK_KEY`. It needs the SDK key, which starts with `sdk-`, not the
client-side ID or the mobile key.

**`LaunchDarkly SDK failed to initialize`**: the SDK key is wrong, or the
computer cannot reach LaunchDarkly.

**Every shopper is "without the drop"**: no guarded rollout is running on
the default rule of `earlyAccessDrop`, or the flag is off.

**The rollout does not roll back**: check that the generator runs in the
`regression` mode, that **Auto rollback** is checked for the metric, and
that the rollout has had enough time and traffic.
