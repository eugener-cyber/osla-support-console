"""Запуск заглушки ASU на стенде: ``python -m stand.fake_asu`` (только 127.0.0.1)."""

import os
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server

from stand.fake_asu.app import FakeAsu

HOST = os.environ.get("FAKE_ASU_HOST", "127.0.0.1")
PORT = int(os.environ.get("FAKE_ASU_PORT", "8090"))


class ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    app = FakeAsu(os.environ["DJANGO_SECRET_KEY"])
    with make_server(HOST, PORT, app, server_class=ThreadingServer) as server:
        print(f"Заглушка ASU: http://{HOST}:{PORT}", flush=True)
        server.serve_forever()
