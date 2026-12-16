import asyncio
import unittest

from jarvis_server.taskutil import cancel_all


class CancelAllTests(unittest.IsolatedAsyncioTestCase):
    async def test_ordinary_tasks_are_cancelled(self):
        tasks = [asyncio.create_task(asyncio.sleep(60)) for _ in range(3)]
        await asyncio.sleep(0)
        await asyncio.wait_for(cancel_all(tasks), 3)
        self.assertTrue(all(task.done() for task in tasks))

    async def test_a_task_that_swallows_the_first_cancel_is_still_ended(self):
        swallowed = []

        async def stubborn():
            while True:
                try:
                    await asyncio.sleep(60)
                except asyncio.CancelledError:
                    if swallowed:
                        raise
                    swallowed.append(1)  # like wait_for losing a cancel on 3.11

        task = asyncio.create_task(stubborn())
        await asyncio.sleep(0)
        await asyncio.wait_for(cancel_all([task]), 3)
        self.assertTrue(task.done())
        self.assertEqual(swallowed, [1])

    async def test_finished_and_failed_tasks_are_fine(self):
        async def boom():
            raise RuntimeError("x")

        done = asyncio.create_task(asyncio.sleep(0))
        failed = asyncio.create_task(boom())
        await asyncio.sleep(0.01)
        await cancel_all([done, failed])


if __name__ == "__main__":
    unittest.main()
