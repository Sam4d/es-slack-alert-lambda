# Elasticsearch alerts for Slack

An AWS Lambda function checks every Elasticsearch node on a schedule. If several nodes cross their limits, the team gets one Slack message listing the affected nodes and metrics. Healthy checks stay silent.

![Read → Compare → Notify](docs/workflow.svg)

## Run locally

Python 3.13 and its standard library are enough. The [three offline tests](test_lambda.py) simulate network responses, so they do not need a cluster, AWS account or Slack channel.

```bash
git clone https://github.com/Sam4d/es-slack-alert-lambda.git
cd es-slack-alert-lambda
python3 -m unittest -v test_lambda.py
```

## How it works

At the default limit, **75% stays silent and 76% triggers an alert**. A sustained breach can trigger another message on the next check. The function keeps no incident history.

CPU load compares the one-minute load average with the number of allocated processors. It can exceed 100% when work queues up. CPU usage measures processor time in use. Heap usage measures memory used inside the Java virtual machine.

The [handler](lambda_function.py) requests only the node fields it needs and retries temporary Slack delivery errors. A failed Elasticsearch request follows a separate warning path.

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

[Automated checks](.github/workflows/test.yml) · [Configuration example](.env.example)
