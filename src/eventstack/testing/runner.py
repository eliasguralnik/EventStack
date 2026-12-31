"""Test discovery and execution for @describe / @should specs and unittest."""
from __future__ import annotations

import asyncio
import importlib.util
import inspect
import sys
import time
import traceback
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO


@dataclass(frozen=True)
class TestResult:
    suite: str | None
    description: str
    passed: bool
    duration_ms: float
    error: str | None = None


def _can_encode(stream: TextIO, text: str) -> bool:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return True
    except UnicodeEncodeError:
        return False


async def _invoke(fn: Any, *args: Any) -> Any:
    if inspect.iscoroutinefunction(fn):
        return await fn(*args)
    result = fn(*args)
    if inspect.isawaitable(result):
        return await result
    return result


def _collect_methods(spec_cls: type) -> list[Any]:
    found: list[Any] = []
    seen: set[str] = set()
    for base in spec_cls.__mro__:
        for attr_name, value in base.__dict__.items():
            if attr_name in seen:
                continue
            if getattr(value, "__eventstack_should__", None) is not None:
                seen.add(attr_name)
                found.append(value)
    found.sort(key=lambda fn: getattr(fn, "__eventstack_order__", 0))
    return found


def _collect_module_specs(module: Any) -> tuple[list[type], list[Any]]:
    suites: list[type] = []
    standalone: list[Any] = []
    for obj in vars(module).values():
        if getattr(obj, "__module__", None) != module.__name__:
            continue
        if isinstance(obj, type) and getattr(obj, "__eventstack_describe__", None) is not None:
            suites.append(obj)
        elif callable(obj) and not isinstance(obj, type) and getattr(obj, "__eventstack_should__", None) is not None:
            standalone.append(obj)
    suites.sort(key=lambda cls: getattr(cls, "__eventstack_order__", 0))
    standalone.sort(key=lambda fn: getattr(fn, "__eventstack_order__", 0))
    return suites, standalone


async def _run_suite_case(spec_cls: type, method: Any) -> TestResult:
    suite_name = spec_cls.__eventstack_describe__
    description = method.__eventstack_should__
    start = time.perf_counter()
    instance = spec_cls()
    error: str | None = None
    try:
        setup = getattr(instance, "setup", None)
        if callable(setup):
            await _invoke(setup)
        try:
            await _invoke(method, instance)
        finally:
            teardown = getattr(instance, "teardown", None)
            if callable(teardown):
                await _invoke(teardown)
    except Exception:
        error = traceback.format_exc()
    duration_ms = (time.perf_counter() - start) * 1000
    return TestResult(
        suite=suite_name,
        description=description,
        passed=error is None,
        duration_ms=duration_ms,
        error=error,
    )


async def _run_standalone_case(func: Any) -> TestResult:
    description = func.__eventstack_should__
    start = time.perf_counter()
    error: str | None = None
    try:
        await _invoke(func)
    except Exception:
        error = traceback.format_exc()
    duration_ms = (time.perf_counter() - start) * 1000
    return TestResult(
        suite=None,
        description=description,
        passed=error is None,
        duration_ms=duration_ms,
        error=error,
    )


def run_spec_module(module: Any) -> list[TestResult]:
    """Execute all @describe and @should tests defined in an imported module."""
    suites, standalone = _collect_module_specs(module)

    async def execute() -> list[TestResult]:
        results: list[TestResult] = []
        for spec_cls in suites:
            for method in _collect_methods(spec_cls):
                results.append(await _run_suite_case(spec_cls, method))
        for func in standalone:
            results.append(await _run_standalone_case(func))
        return results

    if not suites and not standalone:
        return []
    return asyncio.run(execute())


def _load_test_modules(directory: Path) -> list[Any]:
    modules: list[Any] = []
    resolved = directory.resolve()
    root = resolved.parent
    root_str = str(root)
    added_path = root_str not in sys.path
    if added_path:
        sys.path.insert(0, root_str)
    try:
        for idx, path in enumerate(sorted(resolved.rglob("test*.py"))):
            if any(part.startswith(".") or part == "__pycache__" for part in path.parts):
                continue
            mod_name = f"_eventstack_test_{idx}_{path.stem}"
            spec = importlib.util.spec_from_file_location(mod_name, path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            modules.append(module)
    finally:
        if added_path and root_str in sys.path:
            sys.path.remove(root_str)
    return modules


def _print_results(results: list[TestResult], stream: TextIO) -> None:
    ok_mark = "✓" if _can_encode(stream, "✓") else "PASS"
    fail_mark = "✗" if _can_encode(stream, "✗") else "FAIL"

    current_suite: object = object()
    failures: list[TestResult] = []
    for item in results:
        if item.suite != current_suite:
            current_suite = item.suite
            if current_suite is not None:
                print(f"\n  {current_suite}", file=stream)
        mark = ok_mark if item.passed else fail_mark
        indent = "    " if item.suite is not None else "  "
        print(f"{indent}{mark} should {item.description} ({item.duration_ms:.0f}ms)", file=stream)
        if not item.passed:
            failures.append(item)

    if failures:
        print("", file=stream)
        for item in failures:
            label = f"{item.suite} > should {item.description}" if item.suite else f"should {item.description}"
            print(f"  FAILED: {label}", file=stream)
            if item.error:
                for line in item.error.rstrip().splitlines():
                    print(f"    {line}", file=stream)

    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    total_ms = sum(r.duration_ms for r in results)
    summary = f"\n  {passed} passed"
    if failed:
        summary += f", {failed} failed"
    summary += f" in {total_ms:.0f}ms\n"
    print(summary, file=stream, flush=True)


def run_tests(directory: str | Path = "tests", *, stream: TextIO | None = None) -> int:
    """Discover and run EventStack @describe/@should specs and unittest cases."""
    out = stream or sys.stdout
    tests_dir = Path(directory)
    if not tests_dir.is_dir():
        print(f"No {tests_dir}/ directory found.", file=out)
        return 1

    modules = _load_test_modules(tests_dir)
    spec_results: list[TestResult] = []
    for module in modules:
        spec_results.extend(run_spec_module(module))

    if spec_results:
        _print_results(spec_results, out)

    loader = unittest.TestLoader()
    suite = unittest.TestSuite(loader.loadTestsFromModule(mod) for mod in modules)
    unittest_count = suite.countTestCases()
    unittest_ok = True
    if unittest_count:
        result = unittest.TextTestRunner(stream=out, verbosity=2).run(suite)
        unittest_ok = result.wasSuccessful()

    if not spec_results and not unittest_count:
        print(f"No tests found in {tests_dir}/.", file=out)
        return 1

    specs_ok = all(r.passed for r in spec_results)
    return 0 if (specs_ok and unittest_ok) else 1
