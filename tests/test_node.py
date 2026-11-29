from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch
import hashlib
import os

from grain_agent.relay import Broker
from grain_agent.node_session import dispatch
import node_worker


class RelayTest(TestCase):
    def test_authenticated_request_and_delivery(self):
        queue = Broker()
        with patch.dict(os.environ,{"FOODSEEK_NODE_SHA256":hashlib.sha256(b"test").hexdigest()}), patch("grain_agent.node_session.broker",queue):
            with self.assertRaises(ValueError):
                dispatch("wrong","pull",{})
            with ThreadPoolExecutor() as pool:
                waiting=pool.submit(dispatch,"test","pull",{"models":["qwen"],"graph":True})
                with queue.lock:
                    self.assertTrue(queue.lock.wait_for(lambda:bool(queue.status()),timeout=2))
                output=pool.submit(queue.request,"graph_info",{},4)
                job=waiting.result()
                dispatch("test","result",{"id":job["id"],"result":{"fs_chunks":7}})
                self.assertEqual(output.result(),{"fs_chunks":7})

    def test_offline(self):
        with self.assertRaises(ValueError):
            Broker().request("chat",{})

    def test_worker_uses_live_graph_and_preserves_filters(self):
        with patch.object(node_worker,"graph_config",return_value={"database":"foodseek"}), patch.object(node_worker.neo4j_graph,"retrieve",return_value={"sources":[]}) as get:
            node_worker.run_job({"action":"graph_search","payload":{"question":"食品标签","filters":{"approved_only":True},"library_filters":{"countries":["US"]},"budget":2800,"source_offset":4}})
            get.assert_called_once_with("食品标签",{"database":"foodseek"},{"approved_only":True},{"countries":["US"]},budget=2800,source_offset=4)

    def test_shared_standard_search_excludes_private_documents(self):
        from grain_agent import store

        filters = {"scope": "foreign", "countries": ["US"]}
        source = {"foreign_standard": {"source_refs": ["https://www.ecfr.gov/", "/private/local/source.xml"]}}
        with patch.object(node_worker, "LIBRARY") as config, patch.object(store, "search_local", return_value=[source]) as search:
            config.is_file.return_value = True
            results = node_worker.run_job({"action": "library_search", "payload": {
                "query": "美国 21 CFR 101.9", "limit": 20, "filters": filters,
            }})
        search.assert_called_once_with("美国 21 CFR 101.9", limit=8, filters=filters, include_documents=False)
        self.assertEqual(results[0]["foreign_standard"]["source_refs"], ["https://www.ecfr.gov/"])
        self.assertTrue(results[0]["foreign_standard"]["shared"])
