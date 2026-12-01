"""The access log never holds the secret part of a link."""
import unittest

from gunicorn.config import Config

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("gunicorn_conf", Path(__file__).with_name("gunicorn.conf.py"))
conf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(conf)


class LogTests(unittest.TestCase):
    def test_links(self):
        for line in (
            "POST /pdf-tools/public/sign/SECRETSECRETSECRET HTTP/1.1", "GET /pdf-tools/v1/public/sign/SECRETSECRETSECRET/file HTTP/1.1",
            "GET /pdf-tools/public/scan/SECRETSECRETSECRET HTTP/1.1", "GET /pdf-tools/scans?token=SECRETSECRETSECRET HTTP/1.1",
            "GET /pdf-tools/scans/photos/1.jpg?a=1&token=SECRETSECRETSECRET HTTP/1.1", "GET /api/documents/SECRETSECRETSECRET HTTP/1.1",
        ):
            shown = conf.without_secrets(line)
            self.assertNotIn("SECRET", shown)
            self.assertTrue(shown.endswith("HTTP/1.1") and "[redacted]" in shown, shown)

    def test_the_rest_is_as_it_was(self):
        for line in ("GET /api/students?school=3 HTTP/1.1", "POST /pdf-tools/jobs HTTP/1.1", "GET /pdf-tools/sign-requests HTTP/1.1"):
            self.assertEqual(conf.without_secrets(line), line)

    def test_gunicorn_takes_it(self):
        config = Config()
        config.set("logger_class", conf.QuietLogger)
        logger = config.logger_class(config)

        class Response:
            status, sent, headers = "200 OK", 5, []

        class Request:
            headers = []

        import datetime

        environ = {"REQUEST_METHOD": "GET", "RAW_URI": "/pdf-tools/public/sign/SECRETSECRET?x=1", "SERVER_PROTOCOL": "HTTP/1.1", "PATH_INFO": "/pdf-tools/public/sign/SECRETSECRET", "QUERY_STRING": "token=SECRETSECRET", "HTTP_REFERER": "https://x/pdf-tools/scans?token=SECRETSECRET"}
        atoms = logger.atoms(Response, Request, environ, datetime.timedelta(seconds=1))
        for key in ("r", "U", "q", "f"):
            self.assertNotIn("SECRET", atoms[key], key)


if __name__ == "__main__":
    unittest.main()
