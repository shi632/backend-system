"""
Concurrent Zoho detail fetcher.

Zoho Books list endpoints (`GET /contacts`, `GET /items`) don't return
nested arrays like `reporting_tags`, `contact_persons`, `bank_details`, etc.
You have to hit the detail endpoint (`GET /contacts/{id}`, `GET /items/{id}`)
once per entity to get those — N+1 against Zoho's API.

Sequentially that's painfully slow (hundreds of items × ~300ms each ≈
minutes). This helper fetches detail for a batch of ids in parallel using
a thread pool.

Workers default to 4 — empirically a safe balance:
- Most Zoho Books paid plans cap at ~1000 API calls/min ≈ 16/sec
- 4 workers × ~3 calls/sec each ≈ 12/sec → comfortably under the cap
- ~4x wall-time speedup vs sequential
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, Iterable, Union


DEFAULT_MAX_WORKERS = 4


def parallel_fetch_details(
    ids: Iterable[str],
    fetch_fn: Callable[[str], dict],
    max_workers: int = DEFAULT_MAX_WORKERS,
) -> Dict[str, Union[dict, Exception]]:
    """
    Fetch detail payloads for a batch of Zoho entity ids in parallel.

    Args:
        ids: Iterable of Zoho ids (contact_id, item_id, …).
        fetch_fn: A callable that takes one id and returns Zoho's raw
            detail response (e.g. `client.get_vendor`, `client.get_item`).
        max_workers: Concurrent request count. Keep low to stay under
            Zoho's per-minute rate limit.

    Returns:
        Dict mapping each id to either the detail response dict (on success)
        or the Exception that was raised (on failure). Caller decides how
        to handle failures — typically increment a `failed` counter and
        skip that entity.

    Notes:
        - The ZohoBooksClient is read-only for the access_token + domain
          fields after init, so sharing it across threads is safe for
          fetches. Do NOT use this for write operations.
        - This helper does NOT touch the database. Run any DB writes
          sequentially in the calling thread after the dict comes back.
    """
    ids_list = [i for i in ids if i]
    if not ids_list:
        return {}

    results: Dict[str, Union[dict, Exception]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_id = {executor.submit(fetch_fn, iid): iid for iid in ids_list}
        for future in as_completed(future_to_id):
            iid = future_to_id[future]
            try:
                results[iid] = future.result()
            except Exception as e:  # noqa: BLE001 — caller decides handling
                results[iid] = e
    return results
