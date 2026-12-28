# Exact PR45 first-use Linux uvloop RED

Exact clean head `3d3d62372dedb30d8da13854183c10a8849643fb`, tree `a0a58916010b19b8166c794c49fec14235ef12bf`. Source left unchanged. Python 3.12.16, uvloop 0.24.0, Uvicorn 0.58.0, FastAPI 0.169.1, Pydantic 2.14.4. Package explicitly depends on uvicorn[standard], so this is a valid Linux dependency selection. Three actual launcher modes emitted ephemeral synthetic credentials, but first real HTTP request reset in every arm. No market decision or endpoint security qualification happened. Tokens not retained. Windows asyncio transport may differ; scope is Linux + allowed uvloop. This is a different regression from PR44 startup RED.

`BoundedH11.connection_made` fails because uvloop's native UVTransport is not a subclass of asyncio.Transport. Fix should use supported transport interface or explicitly select asyncio loop for this research endpoint. No source modification by independent reviewer.

```text
benchmark-rehearsal.json
{
  "failure": "[Errno 104] Connection reset by peer",
  "stderr_tail": "Exception in callback UVTransport._call_connection_made\nhandle: <Handle UVTransport._call_connection_made>\nTraceback (most recent call last):\n  File \"uvloop/cbhandles.pyx\", line 69, in uvloop.loop.Handle._run\n  File \"uvloop/handles/tcp.pyx\", line 155, in uvloop.loop.TCPTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 145, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 142, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"/tmp/mw-security-pr45/src/marketworld/scenarios/product_research.py\", line 182, in connection_made\n    raise TypeError(\"HTTP transport required\")\nTypeError: HTTP transport required\n",
  "elapsed_seconds": 0.661
}
simulator-legacy.json
{
  "failure": "[Errno 104] Connection reset by peer",
  "stderr_tail": "Exception in callback UVTransport._call_connection_made\nhandle: <Handle UVTransport._call_connection_made>\nTraceback (most recent call last):\n  File \"uvloop/cbhandles.pyx\", line 69, in uvloop.loop.Handle._run\n  File \"uvloop/handles/tcp.pyx\", line 155, in uvloop.loop.TCPTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 145, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 142, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"/tmp/mw-security-pr45/src/marketworld/scenarios/product_research.py\", line 182, in connection_made\n    raise TypeError(\"HTTP transport required\")\nTypeError: HTTP transport required\n",
  "elapsed_seconds": 0.644
}
simulator.json
{
  "failure": "[Errno 104] Connection reset by peer",
  "stderr_tail": "Exception in callback UVTransport._call_connection_made\nhandle: <Handle UVTransport._call_connection_made>\nTraceback (most recent call last):\n  File \"uvloop/cbhandles.pyx\", line 69, in uvloop.loop.Handle._run\n  File \"uvloop/handles/tcp.pyx\", line 155, in uvloop.loop.TCPTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 145, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"uvloop/handles/basetransport.pyx\", line 142, in uvloop.loop.UVBaseTransport._call_connection_made\n  File \"/tmp/mw-security-pr45/src/marketworld/scenarios/product_research.py\", line 182, in connection_made\n    raise TypeError(\"HTTP transport required\")\nTypeError: HTTP transport required\n",
  "elapsed_seconds": 0.639
}
0.24.0 0.58.0 0.169.1 2.14.4

```
