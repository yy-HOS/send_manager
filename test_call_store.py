"""S02 persistence and concurrency acceptance checks."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from call_store import LOCATIONS, CallError, CallStore


class CallStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "calls.db"
        self.store = CallStore(self.path)

    def test_independent_locations_and_restart(self):
        calls = [self.store.create("nurse", str(uuid4()), place)[1] for place in LOCATIONS]
        restarted = CallStore(self.path)
        self.assertEqual(restarted.calls(pending=True), calls)
        self.assertEqual(restarted.calls(limit=2), calls[::-1][:2])
        confirmed = restarted.acknowledge(calls[1]["call_id"])
        self.assertEqual(confirmed["status"], "acknowledged")
        self.assertEqual(confirmed["revision"], 2)
        self.assertEqual(restarted.acknowledge(confirmed["call_id"]), confirmed)
        self.assertEqual(restarted.calls(pending=True), [calls[0], *calls[2:]])

    def test_duplicate_and_request_mapping(self):
        ids = [str(uuid4()) for _ in range(10)]
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(
                lambda request: self.store.create("nurse", request, LOCATIONS[0]), ids
            ))
        self.assertEqual(sum(created for created, _ in results), 1)
        call_id = results[0][1]["call_id"]
        self.assertEqual(len(self.store.calls()), 1)
        confirmed = self.store.acknowledge(call_id)
        self.assertEqual(self.store.request("nurse", ids[-1]), confirmed)
        self.assertEqual(self.store.create("nurse", ids[-1], LOCATIONS[0]), (False, confirmed))
        with self.assertRaises(CallError) as conflict:
            self.store.create("nurse", ids[-1], LOCATIONS[1])
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(self.store.calls(), [confirmed])

    def test_cancel_permission_and_replay(self):
        _, call = self.store.create("nurse", str(uuid4()), LOCATIONS[0])
        call_id = call["call_id"]
        operation = str(uuid4())
        with self.assertRaises(CallError) as forbidden:
            self.store.cancel("other", call_id, operation)
        self.assertEqual(forbidden.exception.status, 403)
        self.assertEqual(self.store.get(call_id), call)
        cancelled = self.store.cancel("nurse", call_id, operation)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.store.calls(pending=True), [])
        _, new_call = self.store.create("nurse", str(uuid4()), LOCATIONS[0])
        restarted = CallStore(self.path)
        self.assertEqual(restarted.cancel("nurse", call_id, operation), cancelled)
        with self.assertRaises(CallError) as conflict:
            restarted.cancel("nurse", new_call["call_id"], operation)
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(restarted.get(new_call["call_id"]), new_call)

    def test_cancel_and_acknowledge_race(self):
        _, call = self.store.create("nurse", str(uuid4()), LOCATIONS[0])
        call_id = call["call_id"]
        operation_id = str(uuid4())
        start = Barrier(2)

        def compete(action, *args):
            start.wait(timeout=5)
            try:
                return 200, action(*args)
            except CallError as error:
                return error.status, error.call

        with ThreadPoolExecutor(max_workers=2) as executor:
            ack = executor.submit(compete, self.store.acknowledge, call_id)
            cancel = executor.submit(compete, self.store.cancel, "nurse", call_id, operation_id)
            outcomes = [ack.result(), cancel.result()]
        self.assertEqual(sorted(status for status, _ in outcomes), [200, 409])
        final = self.store.get(call_id)
        self.assertEqual([result for _, result in outcomes], [final, final])
        self.assertEqual(final["revision"], 2)


if __name__ == "__main__":
    unittest.main()
