import os
import re

from gunicorn.glogging import Logger

# A signer's, a phone's and a document's link is the key to what it opens, so the
# log keeps the path without it (nginx's own log does the same).
SECRET_PATHS = re.compile(r"(/pdf-tools/(?:v1/)?public/(?:sign|scan)|/api/(?:v\d/)?documents)/[^\s/?]+")
SECRET_QUERY = re.compile(r"([?&]token=)[^\s&]+")


def without_secrets(text):
    return SECRET_QUERY.sub(r"\1[redacted]", SECRET_PATHS.sub(r"\1/[redacted]", text or ""))


class QuietLogger(Logger):
    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        for key in ("r", "U", "q", "f"):
            if isinstance(atoms.get(key), str):
                atoms[key] = without_secrets(("?" if key == "q" else "") + atoms[key]).removeprefix("?" if key == "q" else "")
        return atoms


logger_class = QuietLogger

bind = "0.0.0.0:8000"
workers = int(os.environ.get("GUNICORN_WORKERS", "3"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "180"))
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
capture_output = True
loglevel = "info"
# Django, behind the private Docker network, handles the trusted protocol header.
forwarded_allow_ips = "*"
