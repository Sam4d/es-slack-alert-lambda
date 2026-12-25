# Elasticsearch alerts for Slack

This Python function checks Elasticsearch node health on AWS Lambda. An EventBridge schedule runs it every 15 minutes. It uses only the Python standard library.

| What happens during a check | What Slack receives |
| --- | --- |
| All metrics are at or below their thresholds | No message |
| One or more metrics exceed their thresholds | One message listing the affected nodes and metrics |
| The cluster is unreachable or the request times out | An outage alert |

The default threshold is **75%**. You can override it for each metric. If Slack rate-limits a request or returns a server error, the function retries up to twice and honors the `Retry-After` header.

## Monitored Metrics
1. **CPU Load (`%`)** — Linux `1m` load average normalized by node `allocated_processors`
2. **CPU Usage (`%`)** — OS CPU utilization percentage
3. **Heap Usage (`%`)** — JVM heap memory used percentage
4. **Disk Usage (`%`)** — Used filesystem storage percentage

## Configuration (Environment Variables)
Thresholds can be tuned anytime in AWS Lambda settings with **zero code redeployment**:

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

## Local Testing
```bash
# Run offline unit tests
python3 -m unittest -v test_lambda.py

# Load local .env into shell (no python-dotenv used to keep Lambda zero-dependency)
cp .env.example .env  # edit .env with your SLACK_WEBHOOK_URL first
set -a && source .env && set +a

# Run against a local Elasticsearch node (force alert at 1%)
THRESHOLD_PCT=1 python3 lambda_function.py
```

## AWS Deployment (Lambda + EventBridge 15-Min Schedule)
1. Build deployment bundle:
   ```bash
   python3 -m zipfile -c lambda_package.zip lambda_function.py
   ```
2. Create an **AWS Lambda** function (**Python 3.13**, `128 MB` memory, `15s` timeout) and upload `lambda_package.zip`.
3. Add `ES_URL`, `SLACK_WEBHOOK_URL`, `ES_API_KEY`, and `THRESHOLD_PCT=75` under **Configuration → Environment variables**.
4. Attach an **Amazon EventBridge** schedule trigger set to `rate(15 minutes)`.

## Resource usage

The function requests only the fields it needs from `_nodes/os` and `_nodes/stats/os,jvm,fs`. It runs no searches and stores no metric history. At 15-minute intervals, a 30-day month has 2,880 scheduled checks.
