import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from eventstack import Container
from eventstack.api import ApiRequest, ApiRouter, Dispatcher


class ReleaseTests(unittest.IsolatedAsyncioTestCase):
    def test_readme_example(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        example = readme.split("```python\n", 1)[1].split("```", 1)[0]
        output = StringIO()
        with redirect_stdout(output):
            exec(example, {})
        self.assertEqual(output.getvalue().strip(), "Hello, Ada!")

    def test_missing_provider(self):
        with self.assertRaisesRegex(ValueError, "not registered"):
            Container().resolve(Dispatcher)

    async def test_unknown_endpoint(self):
        response = await Dispatcher(ApiRouter()).dispatch(ApiRequest(id="1", action="missing"))
        self.assertFalse(response.success)
        self.assertEqual(response.id, "1")
        self.assertEqual(response.error, "Endpoint not found")
