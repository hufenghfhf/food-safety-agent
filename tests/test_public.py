from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from streamlit.testing.v1 import AppTest

from grain_agent import store


class PublicAppTest(unittest.TestCase):
    def test_pages_and_sensory_prediction(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "workspace_ui.py")).run(timeout=30)
        self.assertFalse(app.exception)
        for page in app.radio[0].options:
            app.radio[0].set_value(page).run()
            self.assertFalse(app.exception, page)
            if page == "机器学习模型":
                app.checkbox(key="sensory_confirm").check()
                submit = next(b for b in app.button if b.label == "运行深度学习预测")
                submit.click().run()
                score = next(m for m in app.metric if "100分制" in m.label)
                self.assertAlmostEqual(float(score.value), 94.97, places=1)

    def test_visitors_have_separate_search_results(self):
        def visit(directory, label):
            store.use_session_directory(Path(directory))
            store.save_document(dict(title=label, url="local-document:test", text="sample " + label))
            return [r["title"] for r in store.search_local("sample")]
        with TemporaryDirectory() as first, TemporaryDirectory() as second:
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(workers.map(visit, [first, second], ["one", "two"]))
        self.assertEqual(results, [["one"], ["two"]])
