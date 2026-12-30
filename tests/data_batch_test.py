from unittest import TestCase, mock

from backend.pipelines import batch


class BatchTest(TestCase):
    def invoke(self, job, code):
        items = []
        with mock.patch.object(batch, "enqueue", side_effect=lambda item: items.append(item) or False), \
             mock.patch.object(batch.subprocess, "call", return_value=code):
            self.assertEqual(batch.run(job, "batch:partition", []), code)
        self.assertEqual([e["active"] for e in items if e["kind"] == "heartbeat"], [1, 0])
        tasks = [e for e in items if e["kind"] == "task"]
        self.assertEqual([e["ok"] for e in tasks], [code == 0])
        return tasks[0], [e for e in items if e["kind"] == "output"]

    def test_failed_job_and_read_only_replay_do_not_report_new_files(self):
        self.assertEqual(self.invoke("project", 1)[1], [])
        self.assertEqual(self.invoke("scores", 0)[1], [])

    def test_offline_pool_and_rerank_report_one_completed_artifact(self):
        for job, module in (("pool", "graph"), ("rerank", "ranking"), ("university-seeds", "ranking")):
            task, output = self.invoke(job, 0)
            self.assertEqual(task["module"], module)
            self.assertEqual([e["count"] for e in output], [1])
            self.assertEqual(self.invoke(job, 1)[1], [])

    def test_restarted_partition_reuses_the_task_and_output_keys(self):
        task, output = self.invoke("project", 0)
        again, replay = self.invoke("project", 0)
        self.assertEqual(task["id"], again["id"])
        self.assertEqual([e["id"] for e in output], [e["id"] for e in replay])
        self.assertEqual([e["count"] for e in output], [1])
