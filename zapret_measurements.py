"""TLS measurements independent of Tk and process management."""
import asyncio
from dataclasses import dataclass
import ssl
import statistics
import time


@dataclass(frozen=True)
class ProbeResult:
    attempts: int
    successes: int
    latency_ms: float | None
    error: str | None
    checked_at: float

    @property
    def reliable(self):
        return self.successes == self.attempts and self.attempts > 0 and self.error != "cancelled"


import re


_PAYLOAD_CHECK_BYTES = 20 * 1024
_CL_RE = re.compile(rb"(?im)^content-length:\s*(\d+)\s*$")
_CHUNKED_RE = re.compile(rb"(?im)^transfer-encoding:\s*[^\r\n]*chunked")
_STATUS_RE = re.compile(rb"^HTTP/\d+(?:\.\d+)?\s+(\d{3})")


async def _verify_http_response(reader, writer, host, deadline):
    """Send a minimal HTTP/1.1 GET over the established TLS stream and verify
    that the server responds and does not stall on post-handshake DPI blocks
    (such as the 16 KB TCP throttling rule)."""
    request = (
        f"GET / HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        f"User-Agent: Mozilla/5.0\r\n"
        f"Accept-Encoding: gzip\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    writer.write(request)
    rem = deadline - time.perf_counter()
    if rem <= 0:
        raise TimeoutError("HTTP write deadline exceeded")
    await asyncio.wait_for(writer.drain(), rem)

    buf = bytearray()
    header_end = -1
    while header_end == -1 and len(buf) < 16384:
        rem = deadline - time.perf_counter()
        if rem <= 0:
            raise TimeoutError("HTTP headers timed out")
        chunk = await asyncio.wait_for(reader.read(4096), rem)
        if not chunk:
            break
        buf.extend(chunk)
        header_end = buf.find(b"\r\n\r\n")

    if header_end == -1:
        raise OSError("Incomplete HTTP response headers")

    headers = bytes(buf[:header_end])
    st_match = _STATUS_RE.match(headers)
    if not st_match:
        raise OSError("Invalid HTTP status line")
    if st_match:
        code = int(st_match.group(1))
        if 100 <= code < 200 or code in (204, 304):
            return

    initial_body = bytes(buf[header_end + 4:])
    body_read = len(initial_body)
    is_chunked = bool(_CHUNKED_RE.search(headers))
    cl_match = _CL_RE.search(headers)
    if cl_match:
        target = min(int(cl_match.group(1)), _PAYLOAD_CHECK_BYTES)
    elif is_chunked:
        if b"\r\n0\r\n\r\n" in initial_body or initial_body.startswith(b"0\r\n\r\n"):
            return
        target = _PAYLOAD_CHECK_BYTES
    else:
        target = _PAYLOAD_CHECK_BYTES

    tail = initial_body[-16:]
    while body_read < target:
        rem = deadline - time.perf_counter()
        if rem <= 0:
            raise TimeoutError("HTTP body stalled (possible DPI throttle)")
        chunk = await asyncio.wait_for(reader.read(min(8192, target - body_read)), rem)
        if not chunk:
            if cl_match and not is_chunked:
                raise OSError("HTTP response ended before the expected body bytes")
            break
        body_read += len(chunk)
        if is_chunked:
            tail = (tail + chunk)[-16:]
            if b"\r\n0\r\n\r\n" in tail or tail.endswith(b"0\r\n\r\n") and body_read == len(tail):
                break


async def probe(host, timeout, samples, context, cancelled=lambda: False):
    latencies, error, attempted = [], None, 0
    for _ in range(samples):
        if cancelled():
            error = "cancelled"
            break
        attempted += 1
        start = time.perf_counter()
        deadline = start + timeout
        # wssize_first_retry intentionally injects a TCP RST on the first TLS
        # ClientHello to an uncached IP so the client reconnects with wssize.
        # Retry once on transient connection reset within the sample deadline.
        sample_error = None
        for attempt_idx in range(2):
            writer = None
            rem = deadline - time.perf_counter()
            if rem <= 0:
                sample_error = "TimeoutError"
                break
            try:
                t0 = time.perf_counter()
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, 443, ssl=context, server_hostname=host), rem)
                handshake_ms = (time.perf_counter() - t0) * 1000
                if reader is not None and hasattr(writer, "write") and hasattr(writer, "drain"):
                    await _verify_http_response(reader, writer, host, deadline)
                latencies.append(handshake_ms)
                sample_error = None
                break
            except (ConnectionResetError, BrokenPipeError, ssl.SSLEOFError) as exc:
                sample_error = type(exc).__name__
                if attempt_idx == 0 and not cancelled() and (deadline - time.perf_counter()) > 0.35:
                    continue
                break
            except (OSError, TimeoutError, ssl.SSLError) as exc:
                sample_error = type(exc).__name__
                break
            finally:
                if writer is not None:
                    writer.close()
                    try:
                        await asyncio.wait_for(writer.wait_closed(), min(timeout, 0.5))
                    except (OSError, TimeoutError, AttributeError):
                        pass
        if sample_error is not None:
            error = sample_error
    return ProbeResult(attempted, len(latencies), statistics.median(latencies) if latencies else None,
                       error, time.time())


def measure_hosts(hosts, timeout=3, samples=1, cancelled=lambda: False, context_factory=None):
    hosts = list(dict.fromkeys(hosts))
    if not hosts:
        return {}
    if samples < 1:
        raise ValueError("samples must be positive")
    context = (context_factory or ssl.create_default_context)()

    async def batch():
        results = await asyncio.gather(*(probe(h, timeout, samples, context, cancelled) for h in hosts))
        return dict(zip(hosts, results))

    return asyncio.run(batch())
