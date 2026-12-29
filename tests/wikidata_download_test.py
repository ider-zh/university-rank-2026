import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.pipelines.wikidata import download


class DownloadTests(unittest.TestCase):
    def test_resume_checks_bytes_and_version_before_reuse(self):
        body = b"abcdefghi"
        requests = []

        def serve(request, timeout):
            bounds = request.get_header("Range").removeprefix("bytes=")
            requests.append(bounds)
            if len(requests) == 2:
                raise TimeoutError
            start, end = map(int, bounds.split("-"))
            response = BytesIO(body[start:end+1])
            response.status = 206
            response.headers = {"Content-Range": f"bytes {bounds}/{len(body)}"}
            return response

        with TemporaryDirectory() as folder, patch.object(download, "urlopen", serve):
            url = "https://example.org/dump.bz2"
            digest = hashlib.sha256(body).hexdigest()
            args = (url, Path(folder), digest, len(body))
            with self.assertRaises(TimeoutError):
                download.fetch(*args, chunk=4)
            with self.assertRaises(ValueError):
                download.fetch(*args, chunk=5)
            target = download.fetch(*args, chunk=4)
            self.assertEqual(target.read_bytes(), body)
            self.assertEqual(download.fetch(*args, chunk=4), target)
            self.assertEqual(requests, ["0-3", "4-7", "4-7", "8-8"])
            with self.assertRaises(ValueError):
                download.fetch(url, Path(folder), "0"*64, len(body), chunk=4)
            self.assertEqual(target.read_bytes(), body)
            self.assertFalse((Path(folder) / ("0"*64) / target.name).exists())
