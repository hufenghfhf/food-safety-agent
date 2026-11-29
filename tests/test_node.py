from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch
import hashlib
import os

from starlette.applications import Starlette
from starlette.testclient import TestClient
from grain_agent.relay import Broker, routes
import node_worker


class RelayTest(TestCase):
    def test_authenticated_request_and_delivery(self):
        queue = Broker()
        url = "/api/foodseek/node/"
        client = TestClient(Starlette(routes=routes))
        with patch.dict(os.environ,{"FOODSEEK_NODE_SHA256":hashlib.sha256(b"test").hexdigest()}), patch("grain_agent.relay.broker",queue):
            self.assertEqual(client.post(url+"pull",json={}).status_code,401)
            client.headers["x-foodseek-node"]="test"
            with ThreadPoolExecutor() as pool:
                waiting=pool.submit(client.post,url+"pull",json={"models":["qwen"],"graph":True})
                with queue.lock:
                    self.assertTrue(queue.lock.wait_for(lambda:bool(queue.status()),timeout=2))
                output=pool.submit(queue.request,"graph_info",{},4)
                job=waiting.result().json()
                client.post(url+"result",json={"id":job["id"],"result":{"fs_chunks":7}})
                self.assertEqual(output.result(),{"fs_chunks":7})

    def test_offline(self):
        with self.assertRaises(ValueError):
            Broker().request("chat",{})

    def test_worker_uses_live_graph_and_preserves_filters(self):
        with patch.object(node_worker,"graph_config",return_value={"database":"foodseek"}), patch.object(node_worker.neo4j_graph,"retrieve",return_value={"sources":[]}) as get:
            node_worker.run_job({"action":"graph_search","payload":{"question":"食品标签","filters":{"approved_only":True},"library_filters":{"countries":["US"]},"budget":2800,"source_offset":4}})
            get.assert_called_once_with("食品标签",{"database":"foodseek"},{"approved_only":True},{"countries":["US"]},budget=2800,source_offset=4)
