import json
import math
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from dynatrace_extension import DtEventType, Extension, Status, StatusValue


DEFAULT_TIMEOUT_MINUTES = 5


@dataclass
class MetricResult:
    name: str
    selector: str
    threshold: float
    comparator: str
    breached: bool
    values: list[float]


class ExtensionImpl(Extension):
    def initialize(self):
        self.open_alerts: dict[str, bool] = {}
        self.close_counters: dict[str, int] = {}

    def query(self):
        """
        The query method is automatically scheduled to run every minute.
        """
        self.logger.info("query method started for multi_metric_event.")

        for index, endpoint in enumerate(self.activation_config["endpoints"]):
            try:
                self._evaluate_endpoint(index, endpoint)
            except Exception:
                self.logger.exception("Failed to evaluate endpoint %s", index)

        self.logger.info("query method ended for multi_metric_event.")

    def _evaluate_endpoint(self, index: int, endpoint: dict[str, Any]) -> None:
        alert_key = self._alert_key(index, endpoint)
        open_window = self._positive_int(endpoint.get("open_window_minutes"), 1)
        close_window = self._positive_int(endpoint.get("close_window_minutes"), 1)
        timeout_minutes = self._positive_int(
            endpoint.get("event_timeout_minutes"), max(close_window, DEFAULT_TIMEOUT_MINUTES)
        )

        results = [
            self._evaluate_metric(endpoint, metric, open_window)
            for metric in endpoint.get("metrics", [])
        ]
        all_breached = bool(results) and all(result.breached for result in results)

        if all_breached:
            self.close_counters[alert_key] = 0
            self.open_alerts[alert_key] = True
            self._report_alert(endpoint, results, timeout_minutes)
            self.logger.info("Alert '%s' is active; all metric thresholds are breached.", alert_key)
            return

        if self.open_alerts.get(alert_key):
            close_counter = self.close_counters.get(alert_key, 0) + 1
            self.close_counters[alert_key] = close_counter

            if close_counter < close_window:
                self._report_alert(endpoint, results, timeout_minutes)
                self.logger.info(
                    "Alert '%s' remains open while close window progresses: %s/%s.",
                    alert_key,
                    close_counter,
                    close_window,
                )
                return

            self.open_alerts[alert_key] = False
            self.logger.info(
                "Alert '%s' will close by timeout after %s healthy check(s).",
                alert_key,
                close_counter,
            )

        self.logger.debug(
            "Alert '%s' is inactive. Metric states: %s",
            alert_key,
            {
                result.name: {
                    "breached": result.breached,
                    "values": result.values,
                    "threshold": result.threshold,
                    "comparator": result.comparator,
                }
                for result in results
            },
        )

    def _evaluate_metric(
        self, endpoint: dict[str, Any], metric: dict[str, Any], window_minutes: int
    ) -> MetricResult:
        selector = metric["metric_selector"]
        name = metric.get("name") or selector
        threshold = float(metric["threshold"])
        comparator = self._normalize_comparator(metric.get("comparator"))
        values = self._query_metric_values(endpoint, selector, window_minutes)
        breached = len(values) >= window_minutes and all(
            self._compare(value, threshold, comparator) for value in values[-window_minutes:]
        )

        self.logger.debug(
            "Metric '%s' evaluated to breached=%s with values=%s, threshold=%s, comparator=%s.",
            name,
            breached,
            values,
            threshold,
            comparator,
        )

        return MetricResult(
            name=name,
            selector=selector,
            threshold=threshold,
            comparator=comparator,
            breached=breached,
            values=values,
        )

    def _query_metric_values(
        self, endpoint: dict[str, Any], metric_selector: str, window_minutes: int
    ) -> list[float]:
        base_url = endpoint["environment_url"].rstrip("/")
        query = urllib.parse.urlencode(
            {
                "metricSelector": metric_selector,
                "resolution": "1m",
                "from": f"now-{window_minutes}m",
                "to": "now",
            }
        )
        url = f"{base_url}/api/v2/metrics/query?{query}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": f"Api-Token {endpoint['api_token']}",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Metrics API returned HTTP {error.code} for selector '{metric_selector}': {body}"
            ) from error

        values: list[float] = []
        for result in payload.get("result", []):
            for data in result.get("data", []):
                for value in data.get("values", []):
                    if value is None:
                        continue
                    numeric_value = float(value)
                    if math.isfinite(numeric_value):
                        values.append(numeric_value)

        return values

    def _report_alert(
        self, endpoint: dict[str, Any], results: list[MetricResult], timeout_minutes: int
    ) -> None:
        title = endpoint["alert_title"]
        description = endpoint.get("alert_description", "")
        entity_selector = endpoint.get("entity_selector") or None
        breached_metrics = ", ".join(result.name for result in results)
        threshold_summary = "; ".join(
            f"{result.name} {result.comparator.lower()} {result.threshold}"
            for result in results
        )

        self.report_dt_event(
            event_type=DtEventType.CUSTOM_ALERT,
            title=title,
            entity_selector=entity_selector,
            timeout=timeout_minutes,
            properties={
                "description": description,
                "evaluation": "All configured metric thresholds are breached.",
                "metric_count": str(len(results)),
                "metric_names": breached_metrics,
                "thresholds": threshold_summary,
            },
        )

    @staticmethod
    def _compare(value: float, threshold: float, comparator: str) -> bool:
        if comparator == "BELOW":
            return value < threshold
        if comparator == "BELOW_OR_EQUAL":
            return value <= threshold
        if comparator == "ABOVE_OR_EQUAL":
            return value >= threshold
        return value > threshold

    def _normalize_comparator(self, comparator: Any) -> str:
        normalized = str(comparator or "ABOVE").strip().upper().replace(" ", "_")
        allowed_comparators = {"ABOVE", "ABOVE_OR_EQUAL", "BELOW", "BELOW_OR_EQUAL"}
        if normalized not in allowed_comparators:
            self.logger.warning(
                "Unsupported comparator '%s'. Falling back to ABOVE.",
                comparator,
            )
            return "ABOVE"
        return normalized

    @staticmethod
    def _positive_int(value: Any, default: int) -> int:
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _alert_key(index: int, endpoint: dict[str, Any]) -> str:
        title = endpoint.get("alert_title", "")
        selectors = ",".join(metric.get("metric_selector", "") for metric in endpoint.get("metrics", []))
        return f"{index}:{title}:{selectors}"

    def fastcheck(self) -> Status:
        """
        Use to check if the extension can run.
        If this Activegate cannot run this extension, you can
        raise an Exception or return StatusValue.ERROR.
        This does not run for OneAgent extensions.
        """
        return Status(StatusValue.OK)


def main():
    ExtensionImpl(name="multi_metric_event").run()


if __name__ == "__main__":
    main()
