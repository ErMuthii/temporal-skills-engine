import gzip
import json
from collections import Counter
from unittest.mock import AsyncMock

from starlette.requests import Request

from skillgap.api.routes import market
from skillgap.market.report_transport import (
    PERIOD_COLUMNS,
    ReportBytesCache,
    compact_report,
    encode_report,
    report_response,
)
from skillgap.market.statistics import assemble_statistics


def example():
    periods = ['2026-01', '2026-02', '2026-03']
    return {
        'batch_status': 'completed',
        **assemble_statistics(
            periods, Counter({'2026-01': 40, '2026-02': 50}),
            Counter({'2026-01': 40, '2026-02': 45}),
            {'python': Counter({'2026-01': 10, '2026-02': 20})},
            Counter({('python', '2026-01'): 15, ('python', '2026-02'): 25}),
            0, {'python': 'Python'}, Counter({'2026-01': 10, '2026-02': 20}),
        ),
    }


def test_compact_roundtrip_preserves_partial_empty_months_and_all_statistics():
    report = example()
    wire = json.loads(gzip.decompress(encode_report(report)))
    assert len(json.dumps(wire)) < len(json.dumps(report))
    assert wire.pop('format') == 'trend-columns/v1'
    for skill in wire['skills']:
        skill['periods'] = [
            {**dict(zip(PERIOD_COLUMNS, row, strict=True)),
             'period': month['period'], 'total_postings': month['total_postings']}
            for month, row in zip(wire['periods'], skill['periods'], strict=True)
        ]
    assert wire == report
    assert compact_report(report)['skills'][0]['periods'][1][2] is None


def test_cache_bounds_bytes_count_and_uses_recent_access():
    cache = ReportBytesCache(max_bytes=6, max_entries=2)
    cache.put('a', b'aa')
    cache.put('b', b'bb')
    assert cache.get('a') == b'aa'
    cache.put('c', b'ccc')
    assert cache.get('b') is None
    assert cache.size == 5
    cache.put('a', b'x')
    assert cache.size == 4
    cache.put('large', b'1234567')
    assert cache.get('large') is None


def test_response_negotiates_compression_without_changing_data():
    body = encode_report(example())
    compressed = report_response(body, 'br, gzip', completed=True)
    identity = report_response(body, 'gzip;q=0', completed=False)
    assert compressed.headers['content-encoding'] == 'gzip'
    assert compressed.headers['cache-control'] == 'private, max-age=3600'
    assert identity.headers['cache-control'] == 'no-store'
    assert 'content-encoding' not in identity.headers
    assert gzip.decompress(compressed.body) == identity.body


async def test_completed_route_reuses_bytes_but_partial_is_refetched(monkeypatch):
    cache = ReportBytesCache()
    monkeypatch.setattr(market, 'completed_reports', cache)
    builder = AsyncMock(return_value=example())
    monkeypatch.setattr(market, 'trend_report', builder)
    session = AsyncMock()
    session.get.return_value = None
    request = Request({'type': 'http', 'headers': [(b'accept-encoding', b'gzip')]})
    first = await market.trends('synthetic', session, request, compact=True)
    second = await market.trends('synthetic', session, request, compact=True)
    assert first.body == second.body
    assert builder.await_count == 1
    # A different filter is an independent report.
    await market.trends('synthetic', session, request, role='data_ai', compact=True)
    assert builder.await_count == 2
    builder.return_value = {**example(), 'batch_status': 'partial'}
    await market.trends('unfinished', session, request, compact=True)
    await market.trends('unfinished', session, request, compact=True)
    assert builder.await_count == 4
