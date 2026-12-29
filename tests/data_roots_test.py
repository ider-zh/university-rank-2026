import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from backend.pipelines.education.pipeline import tasks


class ExternalDataRootTest(TestCase):
    def test_education_outputs_use_only_selected_root(self):
        with TemporaryDirectory() as folder:
            code, data = Path(folder) / "code", Path(folder) / "external"
            for batch, outputs in [(tasks.IPEDS, tasks.ipeds_outputs),
                                   (tasks.ADMISSIONS, tasks.admissions_outputs)]:
                task = SimpleNamespace(name="import", batch=batch)
                path = Path("data/updates") / batch / "generated/us-data"
                for root, n in [(code, 1), (data, 3)]:
                    (root / path).mkdir(parents=True)
                    for i in range(1, n + 1):
                        (root / path / f"Q{i}.json").write_text("{}")
                with mock.patch.object(tasks, "ROOT", code):
                    with mock.patch.dict(os.environ, UNIRANK_DATA_ROOT=str(data)):
                        self.assertEqual(outputs(task)[0]["count"], 3)
                        self.assertEqual(tasks.task_command("job.py")[1], str(code / "job.py"))
                    with mock.patch.dict(os.environ, UNIRANK_DATA_ROOT=str(data / "empty")):
                        self.assertEqual(outputs(task), [])
                    with mock.patch.dict(os.environ):
                        os.environ.pop("UNIRANK_DATA_ROOT", None)
                        self.assertEqual(outputs(task)[0]["count"], 1)

    def test_admissions_outputs_are_separate_from_programs(self):
        with TemporaryDirectory() as folder:
            result = subprocess.check_output([
                "node", "--input-type=module", "-e",
                "import {output} from './backend/pipelines/admissions/gaokao/verify-lines.mjs';"
                "console.log(JSON.stringify(output));",
            ], cwd=Path(__file__).resolve().parents[1], env={**os.environ, "UNIRANK_DATA_ROOT": folder})
            self.assertEqual(Path(json.loads(result)), Path(folder) / "public/data/gaokao-2026")
