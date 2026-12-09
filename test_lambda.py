import os
import unittest
import urllib.error
from unittest.mock import patch

import lambda_function

MOCK_OS_DATA = {
    "nodes": {
        "node_a": {"os": {"allocated_processors": 4}},
        "node_b": {"os": {"allocated_processors": 4}},
    }
}

MOCK_STATS_DATA = {
    "cluster_name": "company-prod-es",
    "nodes": {
        "node_a": {
            "name": "es-hot-node",
            "os": {"cpu": {"percent": 82, "load_average": {"1m": 3.4}}},
            "jvm": {"mem": {"heap_used_percent": 80}},
            "fs": {"total": {"total_in_bytes": 1000, "available_in_bytes": 200}},
        },
        "node_b": {
            "name": "es-cool-node",
            "os": {"cpu": {"percent": 25, "load_average": {"1m": 0.8}}},
            "jvm": {"mem": {"heap_used_percent": 40}},
            "fs": {"total": {"total_in_bytes": 1000, "available_in_bytes": 700}},
        },
    },
}


class TestElasticsearchSlackMonitor(unittest.TestCase):
    @patch("lambda_function.post_to_slack")
    @patch("lambda_function.fetch_json")
    def test_metrics_above_75_trigger_slack_alert(self, mock_fetch, mock_slack):
        mock_fetch.side_effect = [MOCK_OS_DATA, MOCK_STATS_DATA]
        with patch.dict(
            os.environ,
            {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test", "THRESHOLD_PCT": "75"},
            clear=False,
        ):
            result = lambda_function.lambda_handler({}, None)
        self.assertEqual(result["status"], "alert_sent")
        self.assertEqual(result["breaches"], 4)
        slack_body = mock_slack.call_args[0][1]
        self.assertIn("es-hot-node", slack_body)
        self.assertNotIn("es-cool-node", slack_body)

    @patch("lambda_function.post_to_slack")
    @patch("lambda_function.fetch_json")
    def test_raising_threshold_env_var_suppresses_alert(self, mock_fetch, mock_slack):
        mock_fetch.side_effect = [MOCK_OS_DATA, MOCK_STATS_DATA]
        with patch.dict(
            os.environ,
            {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test", "THRESHOLD_PCT": "90"},
            clear=False,
        ):
            result = lambda_function.lambda_handler({}, None)
        self.assertEqual(result["status"], "healthy")
        mock_slack.assert_not_called()

    @patch("lambda_function.post_to_slack")
    @patch("lambda_function.fetch_json")
    def test_unreachable_es_sends_outage_alert(self, mock_fetch, mock_slack):
        mock_fetch.side_effect = urllib.error.URLError("Connection refused")
        with patch.dict(
            os.environ,
            {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"},
            clear=False,
        ):
            result = lambda_function.lambda_handler({}, None)
        self.assertEqual(result["status"], "es_unreachable")
        mock_slack.assert_called_once()


if __name__ == "__main__":
    unittest.main()
