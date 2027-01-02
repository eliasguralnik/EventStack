import unittest
from pathlib import Path

from eventstack import Container
from eventstack.api import ApiRequest, ApiRouter, Dispatcher
from eventstack.testing import TestStack


class ReleaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_readme_example(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        example = readme.split("```python\n", 1)[1].split("```", 1)[0]
        namespace: dict = {}
        exec(example, namespace)
        async with TestStack(namespace["AppModule"]) as stack:
            response = await stack.call(
                "users.create",
                {"name": "Ada", "email": "ada@example.com"},
            )
            self.assertTrue(response.success)
            self.assertEqual(
                response.data,
                {"id": "u_1", "name": "Ada", "email": "ada@example.com"},
            )

    def test_missing_provider(self):
        with self.assertRaisesRegex(ValueError, "not registered"):
            Container().resolve(Dispatcher)

    async def test_unknown_endpoint(self):
        response = await Dispatcher(ApiRouter()).dispatch(ApiRequest(id="1", action="missing"))
        self.assertFalse(response.success)
        self.assertEqual(response.id, "1")
        self.assertEqual(response.error, "Endpoint not found")
