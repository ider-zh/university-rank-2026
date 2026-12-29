from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock


class ProvinceStatusConnectionTest(TestCase):
    def test_command_releases_database_even_on_query_failure(self):
        script = Path(__file__).resolve().parents[1] / "backend/pipelines/admissions/province-lines/status.py"
        command = runpy.run_path(str(script))
        with TemporaryDirectory() as root:
            db = Path(root) / "lines #1.db"
            moved = db.with_suffix(".moved")
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE line(admission_province_id TEXT)")
                conn.executemany("INSERT INTO line VALUES (?)", [("a",), ("a",), ("b",)])
            output = io.StringIO()
            with mock.patch.object(sys, "argv", [str(script), "--db", str(db)]), redirect_stdout(output):
                self.assertEqual(command["main"](), 0)
            db.rename(moved)
            self.assertEqual(json.loads(output.getvalue())["rows"], 3)
            with closing(sqlite3.connect(moved)) as conn:
                conn.execute("DROP TABLE line")
            with self.assertRaises(sqlite3.OperationalError):
                command["build"](moved, "batch", "run", True)
            moved.rename(db)
