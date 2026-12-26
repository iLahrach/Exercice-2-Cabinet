import os
import subprocess
import sys
import tempfile
import unittest


class PublicDemoTest(unittest.TestCase):
    def test_public_routes_are_limited_to_simulation(self):
        script = """
from fastapi.testclient import TestClient
from cabinet_app.public_demo import app
base = 'https://demo-test.trycloudflare.com'
with TestClient(app, base_url=base) as client:
    assert client.get('/').status_code == 200
    assert client.get('/ui.js').status_code == 200
    assert client.post('/api/simulation', json={}, headers={'Origin': base}).status_code == 200
    assert client.post('/api/live', json={}, headers={'Origin': base}).status_code == 403
    assert client.post('/api/simulation', json={}, headers={'Origin': 'https://other.test'}).status_code == 403
    assert client.get('/', headers={'Host': 'other.test'}).status_code == 403
"""
        with tempfile.TemporaryDirectory() as directory:
            env = dict(
                os.environ,
                CABINET_DATA_DIR=directory,
                CABINET_DEMO_HOST="demo-test.trycloudflare.com",
                CABINET_UI_PORT="8791",
            )
            subprocess.run([sys.executable, "-c", script], env=env, check=True)
