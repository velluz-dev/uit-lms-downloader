"""A tiny Moodle on 127.0.0.1 for tests. It can also misbehave like the real one.

To try the app by hand without the real LMS:  python tests/fake_lms.py 8123
then start the app with UITLMS_HOME and UITLMS_SECRET_DIR set to an empty folder and
UITLMS_URL_LMS=http://127.0.0.1:8123 (any username and password work).
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

T0 = 1_796_000_000                      # upload times: late November 2026
DAY = 86400


class FakeLms:
    def __init__(self, courses=None, port=0):
        self.courses = dict(courses or {31: "CST-3115 Linear Algebra",
                                        32: "CST-3201 Operating Systems"})
        self.lectures = {cid: 2 for cid in self.courses}     # PDFs per course
        self.mode = "up"            # up, drop (hangs up), busy (503), maintenance, page (HTML)
        self.expired = False        # the token no longer works
        self.broken = set()         # course ids whose contents answer HTTP 500
        self.bad_files = set()      # file names that answer HTTP 500
        self.drop_at = None         # from this function or file name on, it hangs up
        self.seen = []              # every request: web-service function, or path
        self._http = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self._http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self._http.shutdown()
        self._http.server_close()

    # ---- what the site answers: (status, JSON-able or bytes), or None to hang up
    def answer(self, path, form):
        fn = form.get("wsfunction")
        self.seen.append(fn or path)
        if self.drop_at in (fn, path.rsplit("/", 1)[-1]) and self.drop_at:
            self.mode, self.drop_at = "drop", None
        if self.mode == "drop":
            return None
        if self.mode == "busy":
            return 503, b"<html>Service Unavailable</html>"
        if self.mode == "page":
            return 200, b"<html>Welcome to the campus Wi-Fi</html>"
        if self.mode == "maintenance":
            return 200, {"exception": "moodle_exception", "errorcode": "sitemaintenance",
                         "error": "The site is undergoing maintenance",
                         "message": "The site is undergoing maintenance"}
        if path == "/login/token.php":
            if form.get("username") and form.get("password"):
                return 200, {"token": "T"}
            return 200, {"error": "A required parameter (username) was missing",
                         "errorcode": "missingparam"}
        if fn:
            return self._function(fn, form)
        name = path.rsplit("/", 1)[-1]
        if "/pluginfile.php/" not in path:
            return 404, b"<html>Not found</html>"
        if name in self.bad_files:
            return 500, b""
        return 200, path.encode()

    def _function(self, fn, form):
        if self.expired:
            return 200, {"exception": "moodle_exception", "errorcode": "invalidtoken",
                         "message": "Invalid token - token expired"}
        if fn == "core_webservice_get_site_info":
            return 200, {"userid": 7, "username": "b12-student", "fullname": "A Student"}
        if fn == "core_user_get_users_by_field":
            return 200, [{"id": 7, "firstaccess": 0}]
        if fn == "core_enrol_get_users_courses":
            return 200, [{"id": cid, "shortname": name.split()[0], "fullname": name,
                          "startdate": 0} for cid, name in self.courses.items()]
        if fn == "core_course_get_contents":
            cid = int(form["courseid"])
            return (500, b"") if cid in self.broken else (200, self._contents(cid))
        if fn == "mod_assign_get_assignments":
            return 200, {"courses": []}
        return 200, {"quizzes": []}

    def _contents(self, cid):
        mods = []
        for i in range(1, self.lectures[cid] + 1):
            name = f"{cid}-Lecture {i}.pdf"
            mods.append({"id": cid * 100 + i, "modname": "resource", "name": f"Lecture {i}",
                         "contents": [{"type": "file", "filename": name, "filepath": "/",
                                       "fileurl": f"{self.url}/pluginfile.php/{cid}/{quote(name)}",
                                       "filesize": 40, "timecreated": T0 + i * DAY,
                                       "timemodified": T0 + i * DAY}]})
        return [{"section": 1, "name": "Lectures", "modules": mods}]


def _handler(lms):
    class Handler(BaseHTTPRequestHandler):
        def _reply(self):
            url = urlsplit(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            form = {k: v[0] for k, v in parse_qs(url.query).items()}
            form.update({k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()})
            got = lms.answer(unquote(url.path), form)
            if got is None:
                self.close_connection = True
                return
            status, body = got
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json" if data[:1] in (b"{", b"[")
                             else "application/pdf" if "/pluginfile.php/" in url.path else "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _reply

        def log_message(self, *args):
            pass
    return Handler


if __name__ == "__main__":
    site = FakeLms(port=int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(f"Fake LMS at {site.url}. Type a mode (up, drop, busy, maintenance, page), 'expired', "
          "'new' (a teacher uploads a lecture) or 'quit'.", flush=True)
    for line in sys.stdin:
        word = line.strip()
        if word == "quit":
            break
        if word == "expired":
            site.expired = not site.expired
        elif word == "new":
            site.lectures[31] += 1
        elif word in ("up", "drop", "busy", "maintenance", "page"):
            site.mode = word
        print(f"mode {site.mode}, expired {site.expired}, lectures {site.lectures}, "
              f"{len(site.seen)} requests so far", flush=True)
    site.close()
