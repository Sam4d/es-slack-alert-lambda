import base64
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


def get_thresholds() -> dict:
    """
    Load alert thresholds (in %) from environment variables.
    Allows changing thresholds in AWS Lambda settings without redeploying code.
    """
    # Global fallback threshold (defaults to 75% if THRESHOLD_PCT is unset)
    default_limit = float(os.environ.get("THRESHOLD_PCT", "75"))

    # Each metric uses the global 75% default unless a per-metric override is set
    return {
        "CPU Load": float(os.environ.get("CPU_LOAD_THRESHOLD", default_limit)),
        "CPU Usage": float(os.environ.get("CPU_USAGE_THRESHOLD", default_limit)),
        "Heap Usage": float(os.environ.get("HEAP_USAGE_THRESHOLD", default_limit)),
        "Disk Usage": float(os.environ.get("DISK_USAGE_THRESHOLD", default_limit)),
    }


def build_es_headers() -> dict:
    """
    Build HTTP headers for Elasticsearch.
    Works without auth locally, and supports ApiKey or Basic Auth in production.
    """
    headers = {"Accept": "application/json"}
    api_key = os.environ.get("ES_API_KEY")
    es_user = os.environ.get("ES_USER")
    es_pass = os.environ.get("ES_PASS", "")

    if api_key:
        headers["Authorization"] = f"ApiKey {api_key}"
    elif es_user:
        raw_credentials = f"{es_user}:{es_pass}".encode("utf-8")
        encoded = base64.b64encode(raw_credentials).decode("utf-8")
        headers["Authorization"] = f"Basic {encoded}"

    return headers


def fetch_json(url: str, headers: dict, timeout: int = 10) -> dict:
    """
    Execute an HTTP GET request using Python's standard library and return parsed JSON.
    Avoids bundling external pip libraries (like requests) for AWS Lambda.
    """
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post_to_slack(webhook_url: str, message: str, max_retries: int = 2) -> None:
    """
    Send an alert to Slack via Incoming Webhook with automatic retries
    for HTTP 429 rate limits and transient 5xx server errors.
    """
    payload = json.dumps({"text": message}).encode("utf-8")

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            webhook_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                response.read()
                return
        except urllib.error.HTTPError as err:
            should_retry = err.code == 429 or (500 <= err.code < 600)
            if should_retry and attempt < max_retries:
                wait_seconds = int(err.headers.get("Retry-After", "2"))
                time.sleep(wait_seconds)
                continue
            raise
        except urllib.error.URLError:
            if attempt < max_retries:
                time.sleep(1)
                continue
            raise


def extract_node_metrics(node_data: dict, cpu_cores: int) -> dict:
    """
    Extract the 4 required metrics from a node's stats snapshot and normalize
    all 4 values onto a 0-100% scale.
    """
    cpu_stats = node_data.get("os", {}).get("cpu", {})
    jvm_mem = node_data.get("jvm", {}).get("mem", {})
    fs_total = node_data.get("fs", {}).get("total", {})

    # 1. CPU Usage (%)
    cpu_usage_pct = cpu_stats.get("percent")

    # 2. CPU Load (%) - divide Linux 1m load average by CPU core count (3.0 / 4 cores = 75%)
    load_1m = cpu_stats.get("load_average", {}).get("1m")
    safe_cores = max(cpu_cores, 1)
    cpu_load_pct = (load_1m / safe_cores) * 100.0 if load_1m is not None else None

    # 3. Heap Usage (%)
    heap_usage_pct = jvm_mem.get("heap_used_percent")

    # 4. Disk Usage (%)
    total_bytes = fs_total.get("total_in_bytes", 0)
    avail_bytes = fs_total.get("available_in_bytes", 0)
    disk_usage_pct = (
        ((total_bytes - avail_bytes) / total_bytes) * 100.0 if total_bytes > 0 else None
    )

    return {
        "CPU Load": cpu_load_pct,
        "CPU Usage": cpu_usage_pct,
        "Heap Usage": heap_usage_pct,
        "Disk Usage": disk_usage_pct,
    }


def lambda_handler(event, context) -> dict:
    """
    Main AWS Lambda handler invoked every 15 minutes by EventBridge Scheduler.
    """
    es_url = os.environ.get("ES_URL", "http://localhost:9200").rstrip("/")
    slack_webhook = os.environ.get("SLACK_WEBHOOK_URL")
    if not slack_webhook:
        raise ValueError("Missing required environment variable: SLACK_WEBHOOK_URL")

    thresholds = get_thresholds()
    headers = build_es_headers()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Fetch lightweight node core count and live OS/JVM/Disk snapshot (~1 KB payload)
    os_url = f"{es_url}/_nodes/os?filter_path=nodes.*.os.allocated_processors"
    stats_url = (
        f"{es_url}/_nodes/stats/os,jvm,fs"
        "?filter_path=cluster_name,nodes.*.name,nodes.*.os.cpu,"
        "nodes.*.jvm.mem.heap_used_percent,nodes.*.fs.total"
    )

    try:
        os_info = fetch_json(os_url, headers)
        stats_info = fetch_json(stats_url, headers)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        outage_alert = (
            f":warning: *Elasticsearch Cluster Unreachable*\n"
            f"• *Endpoint:* `{es_url}`\n"
            f"• *Time:* {timestamp}\n"
            f"• *Error:* `{exc}`"
        )
        post_to_slack(slack_webhook, outage_alert)
        return {"status": "es_unreachable", "error": str(exc)}

    cluster_name = stats_info.get("cluster_name", "unknown-cluster")
    breaches = []

    for node_id, node_data in stats_info.get("nodes", {}).items():
        node_name = node_data.get("name", node_id)
        cpu_cores = (
            os_info.get("nodes", {})
            .get(node_id, {})
            .get("os", {})
            .get("allocated_processors", 1)
            or 1
        )
        metrics = extract_node_metrics(node_data, cpu_cores)

        for metric_name, value in metrics.items():
            limit = thresholds[metric_name]
            if value is not None and value > limit:
                breaches.append(
                    f"• *Node:* `{node_name}` | *{metric_name}:* "
                    f"`{value:.1f}%` (Threshold: `{limit:.0f}%`)"
                )

    if not breaches:
        print(f"[{timestamp}] Healthy: '{cluster_name}' has 0 threshold breaches.")
        return {"status": "healthy", "breaches": 0}

    alert_text = (
        f":rotating_light: *Elasticsearch Alert — `{cluster_name}`*\n"
        f"*Snapshot Time:* {timestamp}\n\n"
        + "\n".join(breaches)
    )
    post_to_slack(slack_webhook, alert_text)
    print(f"[{timestamp}] Alert sent to Slack ({len(breaches)} breaches).")
    return {"status": "alert_sent", "breaches": len(breaches)}


if __name__ == "__main__":
    print(lambda_handler({}, None))
