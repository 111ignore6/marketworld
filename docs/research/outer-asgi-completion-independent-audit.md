# Independent PR62/PR63 outer ASGI response completion counterexample

Reviewed exact PR62 head 49011b0211d7f1e161a60e53fde0f579358a1766 and PR63 head 0a5bc93045898eb2b7a54b14d4dcfaac6d046bd7. Source contents re-fetched directly from GitHub, compared byte-for-byte by SHA-256 to local runtime sources. PR62 product159bccd84a65475f95dd7c4bb60091391615f8dc30f8c3eebc65fb7e806ba519; runtime3af13b65fa2507e66c4ca8af7a3b27d82d7efc3c3f4caa9de473bb2e91a3368e; clientcfa1db9457468813fae4de8ea9c929de6a713f85273bc361292e55215cda9e00. PR63 product58d25dfd05ce64ffa9fe59a3cbd2f4e7fbeb262eb77dbf14007a058bc99d6afb; helperd30ac15a4da321422cf3bf8eaabdc6d289979e364504f6f6df3b03c95cf68f32.

## Original PR62 red
Synthetic active one-page pending decision, authorized entrant, direct ASGI GET /window. Outer server-facing send sleeps 120 ms on response.start and raises OSError before any response.body bytes accepted. Internal BackgroundTask ran despite failed outer body, because application BaseHTTPMiddleware's internal stream completed first. Actual trace (redacted ephemeral snapshot ID):

```
start 200 served 0
body blocked/disconnected 233 served 1
outer exception OSError
served after outer failed/no body delivery 1
no-body GET outer send failed, served=1 decision status=202
coverage first_page_served=True, continuation_pages_served=0, final_cursor=[8,0]
```

A valid authenticated decision was accepted with false outer-dispatch coverage. A separate delayed terminal ACK probe (100ms deadline, outer response.start delayed250ms) showed ack true before outer send returned. This is not a market failure, nor a claim that client cognition is provable. It is a server-side dispatch semantics mismatch.

## Independent PR63 recheck
Exact product/helper source validated above. Same injected 120ms outer header delay and body OSError on synthetic pending, plus continuation, deadline and terminal probes. Actual output:

```
first fail (200, 'synthetic outer send failed before body') served 0
decision after failed body 409
valid retry decision 202
continuation fail (200, 'synthetic outer send failed before body') served 1
late successful body (200, None) served 0
terminal fail (200, 'synthetic outer send failed before body') digest None
ACK fail (200, 'synthetic outer send failed before body') ack False
ALL targeted outer transport counterexamples closed
```

Successful continuation retry marks page2 and accepts decision; terminal GET succeeds, valid ACK retry200 marks true. The 200 in injected failed-send tuple is response headers before a body failure, not successful response delivery. The helper wraps outermost application ASGI middleware, awaits actual final body send, clears request-scope callback on failure/disconnect; explicit status200 condition, one-shot completion, callback rechecks active window identity/deadline. Legacy default adds no wrapper. These checks close the specific synthetic injected transport counterexample; actual OS/socket delivery, participant cognition, remote networking and full Windows integrated benchmark remain outside this proof.

The reproducer script next to this document requires installing the exact candidate source on Python path. The old PR62 should fail at first assertion, PR63 should pass. It creates no user files, contacts no external services and runs no market, using only synthetic pending/terminal state. No real tokens or private data are archived.
