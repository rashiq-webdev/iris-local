"""Small asyncio helpers for the streaming routes."""
import asyncio


async def cancel_all(tasks):
    """Cancel every task and wait until each is really gone. On Python 3.11 asyncio.wait_for can swallow a cancel that
    arrives at the instant its inner call finishes; the task then loops on, and a single cancel() plus gather() waits for
    it forever. So cancel again until nothing is pending."""
    pending = set(tasks)
    while pending:
        for task in pending:
            task.cancel()
        _, pending = await asyncio.wait(pending, timeout=0.5)
    for task in tasks:
        if not task.cancelled():
            task.exception()  # mark retrieved: nobody else will look at it
