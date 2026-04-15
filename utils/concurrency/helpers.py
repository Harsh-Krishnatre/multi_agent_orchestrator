"""Async/sync bridge utilities for handling awaitable values."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any


def run_maybe_awaitable_sync(value: Any) -> Any:
    """Resolve awaitable values in synchronous contexts.
    
    Takes a value that may or may not be awaitable (e.g., coroutine, Future)
    and resolves it synchronously. This is useful when calling async functions
    from synchronous code. First attempts to use asyncio.run(), but if an event
    loop is already running, creates a new event loop to avoid RuntimeError.
    
    Args:
        value (Any): A value that may or may not be awaitable. If not awaitable,
            returns the value unchanged.
        
    Returns:
        Any: The resolved value. If the input was awaitable, returns the result
            after awaiting it. Otherwise returns the input value unchanged.
    
    Raises:
        Exception: Any exceptions raised by the awaitable during execution are
            propagated to the caller.
    """
    if inspect.isawaitable(value):
        try:
            return asyncio.run(value)
        except RuntimeError:
            # Already have a running event loop, create a new one
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(value)
            finally:
                loop.close()
    return value


async def run_in_thread(func, *args, **kwargs):
    """Run a blocking function in a thread pool.
    
    Convenience wrapper for asyncio.to_thread with consistent usage.
    Allows you to execute synchronous blocking functions from async code
    without blocking the event loop.
    
    Args:
        func: Blocking function to run
        *args: Positional arguments for func
        **kwargs: Keyword arguments for func
    
    Returns:
        Result of func
    """
    return await asyncio.to_thread(func, *args, **kwargs)
