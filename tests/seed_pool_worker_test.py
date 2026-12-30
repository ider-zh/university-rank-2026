from unittest.mock import Mock, call, patch

from backend.pipelines.wiki.global_rank import worker
from backend.ranking.rosters import bind
from seed_pool_test import PoolFixture


class WorkerTests(PoolFixture):
    def test_consume_skips_bad_inputs_and_finishes_with_outside_queue(self):
        c = self.db
        bind.install_pool_schema(c, self.bundle)
        c.execute("DELETE FROM inputs WHERE qid='Q9'")
        c.execute("UPDATE inputs SET body='{' WHERE qid='Q10'")
        c.execute("UPDATE jobs SET next=200 WHERE qid='Q12'")
        events = Mock()
        with patch.object(worker, "now", return_value=100), patch.object(worker, "load_ok", return_value=True), \
             patch.object(worker, "extract", return_value=3) as extract:
            worker.consume(c, self.root, True, events)
            extract.assert_called_once()
            self.assertEqual(extract.call_args.args[1]["qid"], "Q11")
            self.assertEqual(events.beat.call_args_list, [call(1, 1), call(0, 1)])
            with c:
                c.execute("BEGIN IMMEDIATE")
                bind.sync_pool(c, self.bundle, "2027-03-01")
            with patch.object(worker.time, "sleep", side_effect=AssertionError("outside pool")):
                worker.consume(c, self.root, False, events)
            extract.assert_called_once()
        self.assertEqual(worker.state(c, "mode"), "complete")
        events.beat.assert_called_with(0, 0)
        self.assertEqual(bind.pool_progress(c, self.bundle, "2027-03-01")["outside_queued"], 3)
