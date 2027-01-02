"""Receipts, cancellation and retries with a local classroom and a synthetic HTTPS peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email.utils import formatdate
from hashlib import sha256
import json
from threading import Event
import time
import unittest
from unittest.mock import patch

import test_opening as opening
from classroom import generation, pricing, providers, server


class UsageEdges(unittest.TestCase):
    def setUp(self):
        self.case = opening.Opening()
        self.addCleanup(self.case.doCleanups)
        self.enterContext(patch.object(pricing, "rates", return_value=pricing.FLASH))
        self.case.setUp()
        self.response = self.case.response

    def usage(self):
        return self.case.view()["usage"]

    def reply(self, **fields):
        body = json.loads(opening.envelope(opening.lesson()))
        self.response.read.return_value = json.dumps(body | fields).encode()
        self.assertEqual(self.case.begin()["status"], 200)
        return self.usage()["calls"][-1]

    def test_partial_input_survives_without_fabricating_a_cost(self):
        receipt = self.reply(usage=dict(prompt_tokens=33, completion_tokens=False))
        self.assertEqual((receipt["input"], receipt["output"], receipt["cost"]), (33, None, None))
        for section in ("current", "today", "total"):
            row = self.usage()[section]
            self.assertEqual((row["input"], row["output"], row["unknown"]), (180 + 33, 42, 1))
            self.assertIsNone(row["cost"])

    def test_partial_output_is_kept_without_accepting_negative_inputs(self):
        receipt = self.reply(usage=dict(prompt_tokens=-1, completion_tokens=30))
        self.assertEqual((receipt["input"], receipt["output"], receipt["hits"]), (None, 30, None))
        self.assertEqual(self.usage()["current"]["unknown"], 1)

    def test_ambiguous_cache_breakdown_widens_price_range(self):
        receipt = self.reply(usage=dict(prompt_tokens=180, completion_tokens=42,
                                        prompt_cache_hit_tokens=100, prompt_cache_miss_tokens=90))
        self.assertIsNone(receipt["hits"])
        low, high = pricing.estimate(pricing.FLASH, (180, 42), None)
        self.assertEqual((receipt["lowCost"], receipt["cost"]), (low/pricing.UNIT, high/pricing.UNIT))

    def test_cache_misses_without_hits_still_determine_the_cache_split(self):
        receipt = self.reply(usage=dict(prompt_tokens=180, completion_tokens=42, prompt_cache_miss_tokens=80))
        self.assertEqual(receipt["hits"], 100)

    def test_unmatched_model_name_is_never_priced_or_copied_into_diagnostics(self):
        receipt = self.reply(model="other-response-model-private")
        self.assertEqual(receipt["input"], 180)
        self.assertIsNone(receipt["cost"])
        self.assertIsNone(self.usage()["current"]["cost"])
        self.assertNotIn("other-response-model-private", str(self.usage()))

    def test_late_reply_after_stop_never_reaches_the_class_and_keeps_known_tokens(self):
        def cancel(*_args):
            self.case.ok("cancel", target=self.case.uid, revision=self.case.view()["revision"])
            return opening.envelope(opening.lesson())

        self.response.read.side_effect = cancel
        self.assertEqual(self.case.begin()["status"], 400)
        self.assertFalse(self.case.view()["transcript"])
        row = self.usage()["calls"][-1]
        self.assertEqual((row["status"], row["input"], row["sent"]), ("cancelled", 180, True))
        self.assertEqual(self.usage()["current"]["failed"], 1)
        self.case.conn.sock.shutdown.assert_called_once()

    def test_revision_change_in_another_process_rejects_a_late_reply_without_repair(self):
        def update_elsewhere(*_args):
            with closing(server.connect()) as db, db:
                db.execute("""UPDATE runs SET data=json_set(data,'$.revision',json_extract(data,'$.revision')+1)
                              WHERE id=?""", (self.case.uid,))
            return opening.envelope(opening.lesson())

        self.response.read.side_effect = update_elsewhere
        self.assertEqual(self.case.begin()["status"], 400)
        self.assertFalse(self.case.view()["transcript"])
        row = self.usage()["calls"][-1]
        self.assertEqual((row["status"], row["input"], row["sent"]), ("cancelled", 180, True))
        self.assertEqual(self.case.conn.request.call_count, 1)

    def test_each_attempt_records_its_own_repair_instruction_fingerprint(self):
        self.response.read.side_effect = [opening.envelope(opening.lesson(["P1"])),
                                          opening.envelope(opening.lesson())]
        self.assertEqual(self.case.begin()["status"], 200)
        actual = [json.loads(call.args[2])["messages"][0]["content"]
                  for call in self.case.conn.request.call_args_list]
        identifiers = [sha256(message.encode()).hexdigest()[:12] for message in actual]
        self.assertEqual(len(set(identifiers)), 2)
        self.assertEqual([call["prompt"] for call in self.usage()["calls"][-2:]], identifiers)

    def test_interrupt_matches_profile_target_and_revision_and_releases_socket(self):
        def interrupt(*_args):
            uid = self.case.uid
            revision = self.case.view()["revision"]
            generation.interrupt(server.DB.parent / "other", uid)
            generation.interrupt(server.DB.parent, "other")
            generation.interrupt(server.DB.parent, uid, revision - 1)
            self.case.conn.sock.shutdown.assert_not_called()
            generation.interrupt(server.DB.parent, uid, revision)
            self.case.conn.sock.shutdown.assert_called_once()
            raise ConnectionResetError("sensitive exception")

        self.response.read.side_effect = interrupt
        result = self.case.begin()
        self.assertEqual(result["status"], 400)
        self.assertNotIn("sensitive exception", str(result))
        self.assertEqual(self.case.conn.request.call_count, 1)
        row = self.usage()["calls"][-1]
        self.assertEqual((row["status"], row["sent"], row["input"]), ("cancelled", True, None))
        self.assertEqual(self.usage()["current"]["unknown"], 1)
        generation.interrupt(server.DB.parent, self.case.uid)
        self.case.conn.sock.shutdown.assert_called_once()

    def test_pause_during_socket_wait_interrupts_read_and_prevents_a_second_send(self):
        waiting, stopped = Event(), Event()

        def wait_for_stop(*_args):
            waiting.set()
            if not stopped.wait(5):
                raise TimeoutError()
            raise ConnectionResetError()

        self.response.read.side_effect = wait_for_stop
        self.case.conn.sock.shutdown.side_effect = lambda _: stopped.set()
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(self.case.begin)
            self.assertTrue(waiting.wait(5))
            view = self.case.view()
            self.assertEqual(view["usage"]["calls"][-1]["status"], "waiting")
            self.assertEqual(self.case.begin()["status"], 400)
            self.case.ok("pause", target=self.case.uid, revision=view["revision"])
            self.assertTrue(stopped.wait(3))
            self.assertEqual(result.result(timeout=5)["status"], 400)
        view = self.case.view()
        self.assertTrue(view["paused"])
        self.assertFalse(view["transcript"])
        self.assertEqual(view["usage"]["calls"][-1]["status"], "cancelled")
        self.assertEqual(self.case.conn.request.call_count, 1)

    def test_abandoned_waiting_row_becomes_interrupted_not_unbilled(self):
        with closing(server.connect()) as db, db:
            db.execute("""INSERT INTO calls(token,seq,target,revision,action,model,prompt,retry,started,status)
                          VALUES('old',1,?,1,'lesson',?,'test',0,?,'waiting')""",
                       (self.case.uid, providers.MODEL, time.time()-120))
        old = self.usage()["calls"][-1]
        self.assertEqual((old["status"], old["sent"]), ("interrupted", None))
        for key in ("current", "total"):
            row = self.usage()[key]
            self.assertEqual((row["unknown"], row["failed"], row["cost"]), (1, 1, None))
        self.reply()
        self.assertEqual(len(self.case.view()["transcript"]), 1)

    def test_retry_after_http_date_blocks_repeated_requests_until_the_delay(self):
        self.response.status = 429
        self.response.getheader.return_value = formatdate(1_800_000_060, usegmt=True)
        with patch.object(time, "time", return_value=1_800_000_000):
            error = self.case.begin()
            self.assertIn("60 秒", error["data"]["error"])
        with patch.object(time, "time", return_value=1_800_000_020):
            error = self.case.begin()
            self.assertIn("40 秒", error["data"]["error"])
        self.assertEqual(self.case.conn.request.call_count, 1)
