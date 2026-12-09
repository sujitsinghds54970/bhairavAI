import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress


async def with_sse_heartbeats(
    events: AsyncIterator[str],
    *,
    interval_seconds: float = 15,
) -> AsyncIterator[str]:
    iterator = events.__aiter__()
    pending_event = asyncio.create_task(anext(iterator))
    try:
        while True:
            completed, _ = await asyncio.wait(
                {pending_event},
                timeout=interval_seconds,
            )
            if not completed:
                yield ": keep-alive\n\n"
                continue
            try:
                event = pending_event.result()
            except StopAsyncIteration:
                return
            yield event
            pending_event = asyncio.create_task(anext(iterator))
    finally:
        if not pending_event.done():
            pending_event.cancel()
        with suppress(asyncio.CancelledError, StopAsyncIteration):
            await pending_event
