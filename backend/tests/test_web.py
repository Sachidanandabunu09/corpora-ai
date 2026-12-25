from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import mount_frontend


def test_serves_the_build_without_hiding_the_api(tmp_path):
    (tmp_path / "index.html").write_text("<title>web</title>")
    app = FastAPI()
    app.get("/api/v1/ping")(lambda: {"ok": True})
    mount_frontend(app, (tmp_path,))
    client = TestClient(app)
    assert "web" in client.get("/").text
    assert client.get("/api/v1/ping").json() == {"ok": True}
