# Elasticsearch Threshold Slack Monitor (AWS Lambda)

Lightweight, zero-dependency Python AWS Lambda service triggered every **15 minutes** by **Amazon EventBridge**. Takes a ~1 KB live `_nodes/stats` snapshot from Elasticsearch and posts an alert to Slack **only** when a node crosses (`>`) the configured usage threshold (default `75%`) — healthy metrics and healthy nodes are omitted, and Slack is not pinged when all metrics are normal.

## Monitored Metrics
1. **CPU Load (`%`)** — Linux `1m` load average normalized by node `allocated_processors`
2. **CPU Usage (`%`)** — OS CPU utilization percentage
3. **Heap Usage (`%`)** — JVM heap memory used percentage
4. **Disk Usage (`%`)** — Used filesystem storage percentage

Also sends an immediate `:warning:` Slack alert if the Elasticsearch endpoint is unreachable or times out.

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

## Operational Cost & Safety
- **Read-only & lightweight:** Uses `filter_path` on `_nodes/os` and `_nodes/stats/os,jvm,fs` (~1 KB JSON response; zero search queries, zero metric storage).
- **Zero supply-chain maintenance:** Uses Python's standard library only (`urllib.request`) — no external `pip` packages to patch.
- **Estimated AWS cost:** `2,880` executions/month (`rate(15 minutes)`) = **$0.00/month** inside AWS Always-Free limits, or **< $0.01/month** on paid AWS accounts.
