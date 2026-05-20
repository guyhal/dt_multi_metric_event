# multi_metric_event extension

Creates one Dynatrace `CUSTOM_ALERT` problem only when all configured metric
selectors breach their own thresholds for the configured opening window.

## Configuration

Each alert configuration contains:

* `environment_url`: Dynatrace environment URL.
* `api_token`: Dynatrace API token with `metrics.read`.
* `alert_title`: title for the custom alert.
* `alert_description`: description stored as an event property.
* `entity_selector`: optional Events API v2 entity selector for attaching the
  event to an entity.
* `open_window_minutes`: number of consecutive 1-minute samples required before
  opening the alert.
* `close_window_minutes`: number of consecutive non-breaching checks required
  before the extension stops refreshing the alert.
* `event_timeout_minutes`: Dynatrace event timeout. After refreshes stop,
  Dynatrace closes the custom alert when this timeout expires.
* `metrics`: one or more metric threshold definitions. All metrics are combined
  with AND logic.

Each metric threshold contains:

* `metric_selector`: Metrics API v2 selector.
* `threshold`: numeric threshold.
* `comparator`: `ABOVE`, `ABOVE_OR_EQUAL`, `BELOW`, or `BELOW_OR_EQUAL`.
* `name`: display name used in event properties and logs.

The extension queries `/api/v2/metrics/query` every minute with
`resolution=1m`. If a selector returns multiple time series, all numeric values
from the response are evaluated. Use selector transformations such as
`splitBy()`, `avg`, `max`, `fold`, or filters when you need a specific
aggregation.

## Building and signing

* `dt-sdk build .`

## Running

* `dt-sdk run`

## Developing

1. Clone this repository
2. Install dependencies with `pip install .`
3. Increase the version under `extension/extension.yaml` after modifications
4. Run `dt-sdk build`
