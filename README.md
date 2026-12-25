# Elasticsearch alerts for Slack

A scheduled AWS Lambda function checks Elasticsearch nodes and sends one Slack message per check when readings exceed their limits. In the included two-node example, **four breaches on one node produce a single notification**. The healthy node stays out of the message.

[Architecture](#architecture) · [Results](#results) · [Run locally](#run-locally) · [Design FAQ](#design-faq) · [Roadmap](#roadmap)

## The gap

A cluster average can hide a single overloaded node. In the test snapshot, the two nodes report 82% and 25% CPU usage. Their simple average is 53.5%, comfortably below a 75% limit. The busier node has already crossed it.

| Use case | What the operator sees |
| --- | --- |
| A node is approaching its storage limit | The node name, disk usage and configured threshold. |
| High load, CPU and memory pressure occur together | One timestamped message with a line for each breach. |
| The monitor cannot read the cluster | A separate warning with the endpoint and request error. |

## Architecture

![EventBridge invokes Lambda. Two Elasticsearch requests feed per-node checks and a grouped Slack notification.](docs/architecture.svg)

1. **Schedule.** An EventBridge rule invokes [the handler](lambda_function.py) every 15 minutes in the example deployment. Each invocation starts with a fresh snapshot.
2. **Read.** `/_nodes/os` supplies allocated processor counts. `/_nodes/stats/os,jvm,fs` supplies the operating system, Java memory and filesystem readings. Both requests use `filter_path` to select fields.
3. **Match and evaluate.** The handler joins responses by node ID. A per-metric setting overrides the shared limit. The comparison is strictly greater than the limit, so 75% stays silent at a 75% threshold.
4. **Notify.** The function groups breaches and posts through a Slack incoming webhook. If a node request fails, it attempts a separate warning. A failed Slack delivery can still make the invocation fail.

## How it works

The [test fixture](test_lambda.py) supplies four allocated processors and 1,000 bytes of simulated disk capacity for the busy node. The small numbers make each calculation easy to follow.

| Metric | Calculation for the busy node | What it tells the operator |
| --- | --- | --- |
| CPU load | 3.4 ÷ 4 × 100 = **85%** | One-minute load relative to allocated processors. This can exceed 100%. |
| CPU usage | Reported directly as **82%** | How much processor capacity is in use. |
| JVM heap | Reported directly as **80%** | How much of the Java virtual machine’s heap memory is occupied. |
| Disk usage | (1,000 − 200 available) ÷ 1,000 × 100 = **80%** | How much filesystem capacity is unavailable. |

## Results

![At 75 percent the hot node exceeds all four limits at 85, 82, 80 and 80 percent. The cool node stays below at 20, 25, 40 and 30 percent.](docs/snapshot.svg)

All **three offline tests passed** with simulated Elasticsearch and Slack responses. The chart shows the fixture values. Live delivery time and cluster behavior remain unmeasured.

| Controlled input | Returned status | Slack behavior |
| --- | --- | --- |
| Two nodes, 75% limit | `alert_sent` | One grouped message with four breaches. |
| Same nodes, 90% limit | `healthy` | No webhook call. |
| Connection refused | `es_unreachable` | One outage warning attempted. |

A `healthy` result means no **available** reading exceeded its limit. Missing readings are skipped, and an absent processor count falls back to one. Review the raw responses if an expected node disappears.

## Run locally

Python 3.13 and its standard library are enough. The [three offline tests](test_lambda.py) simulate network responses, so they do not need a cluster, AWS account or Slack channel.

```bash
git clone https://github.com/Sam4d/es-slack-alert-lambda.git
cd es-slack-alert-lambda
python3 -m unittest -v test_lambda.py
```

To reproduce the graph without sending messages, run this in the repository root.

```bash
python3 - <<'PY'
from lambda_function import extract_node_metrics
from test_lambda import MOCK_OS_DATA, MOCK_STATS_DATA

for node_id, node in MOCK_STATS_DATA["nodes"].items():
    cores = MOCK_OS_DATA["nodes"][node_id]["os"]["allocated_processors"]
    print(node["name"], extract_node_metrics(node, cores))
PY
```

## Configure a live check

Set the limits in the Lambda environment. A per-metric setting takes priority over the shared limit.

| Variable | Required | Default | Description |
| :--- | :---: | :---: | :--- |
| `ES_URL` | Yes | `http://localhost:9200` | Elasticsearch cluster endpoint |
| `SLACK_WEBHOOK_URL` | Yes | — | Slack Incoming Webhook URL |
| `THRESHOLD_PCT` | No | `75` | Global alert threshold (%) for all 4 metrics |
| `CPU_LOAD_THRESHOLD` | No | `THRESHOLD_PCT` | Optional override for CPU Load (%) |
| `CPU_USAGE_THRESHOLD` | No | `THRESHOLD_PCT` | Optional override for CPU Usage (%) |
| `HEAP_USAGE_THRESHOLD` | No | `THRESHOLD_PCT` | Optional override for JVM Heap Usage (%) |
| `DISK_USAGE_THRESHOLD` | No | `THRESHOLD_PCT` | Optional override for Disk Usage (%) |
| `ES_API_KEY` | No | — | Read-only Elasticsearch API Key (`monitor` cluster privilege) |
| `ES_USER` / `ES_PASS` | No | — | Optional HTTP Basic Auth credentials |

Copy [.env.example](.env.example) to `.env` locally and fill in a test cluster and channel. Keep credentials outside version control. The next command can send real messages.

```bash
set -a
source .env
set +a
python3 lambda_function.py
```

## Deploy to AWS

```bash
python3 -m zipfile -c lambda_package.zip lambda_function.py
```

Upload the ZIP to a Python 3.13 Lambda function. Set `lambda_function.lambda_handler` as the handler, supply the environment variables and allow time for network retries. Confirm the function can reach both endpoints. Add an EventBridge schedule of `rate(15 minutes)` for 2,880 checks in a 30-day month.

## Design FAQ

**Why Lambda instead of a continuously running service?**

The task takes a snapshot and exits. A scheduled function keeps the deployment small and leaves no polling process to manage. A 15-minute interval can miss a five-minute incident entirely. Continuous collection is a better fit when short spikes matter.

**When would you use Prometheus and Alertmanager instead?**

Use them when you need time-series history, rules such as “above 80% for ten minutes,” silences or incident routing. This function is useful for a team that needs a few direct checks and a Slack destination. It keeps no incident state, so an hour-long breach can generate repeated messages.

**Why track CPU load and CPU usage separately?**

Load includes waiting work. A high load reading with moderate CPU usage can justify checking storage waits and queues. It cannot diagnose the bottleneck by itself. Check the trend and workload before changing capacity.

**Why fixed thresholds instead of anomaly detection?**

A disk limit is easy to explain and applies immediately on a new cluster. The function has no history from which to learn a normal daily pattern. A learned baseline would first need retained measurements and a way to compare false alarms against missed incidents.

**What happens if Slack is unavailable?**

The [delivery helper](lambda_function.py) retries HTTP 429, server errors and certain connection failures up to twice after the initial attempt. After that the error propagates. There is no durable retry queue. Also, `es_unreachable` can indicate rejected credentials, so inspect the error before declaring a cluster outage.

## Roadmap

1. **Identify incomplete snapshots.** Test missing node IDs, absent CPU counts and partial statistics. Give incomplete checks their own status.
2. **Exercise delivery failures.** Simulate rate limits, temporary server errors and exhausted retries. Assert the number of attempts and the final failure signal.
3. **Group ongoing incidents.** Track the node and metric across checks, suppress repeated alerts for a configurable period and send one recovery message.

[Automated checks](.github/workflows/test.yml) · [Configuration example](.env.example)
