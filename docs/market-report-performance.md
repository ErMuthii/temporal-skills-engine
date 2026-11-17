# Loading completed market reports

The dashboard requests `/market/batches/{batch_id}/trends?compact=true`, retaining the
same role and country filters. The optional `trend-columns/v1` representation stores
monthly skill values in arrays; month names and denominators come from the shared
period rows. The client restores the original objects without recalculating or rounding
statistics. Existing clients can continue using the original endpoint representation.

Completed compact reports are prepared once, compressed, and stored in
`market_trend_cache` using a format-versioned key distinct from the statistics cache.
An in-process LRU retains at most 24 MiB and 16 compressed views. The prepared database
entry survives server restarts. Both representations remain behind the existing market
route authentication. Partial reports are not retained in these caches.

Responses negotiate gzip and permit private browser caching for one hour. The client
also reuses two recent completed views per fetcher and deduplicates in-flight requests.
Rejected and partial responses are removed so retrying can recover normally. A new
batch produces new URLs and cache keys.

Measurements for the November 2026 merged cohort are recorded in ignored
`data/processed/extraction_merge/report-performance.json`. The all-pathways view retains
194,004 postings, 26,646 observed skills and 22 months. Its decoded compact JSON is
23.8 MB and its gzip transfer is 2.14 MB, compared with roughly 134 MB of original JSON.
These are response measurements, not full browser-render timings. Filter combinations
that have not been visited still need their initial aggregation and preparation.
