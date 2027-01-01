"""Readable, typed assertions for EventStack tests."""
from __future__ import annotations

from typing import Any, Generic, TypeVar, overload
from unittest.mock import NonCallableMock, call as mock_call

from ..api import ApiResponse
from .stack import TestStack

_UNSET = object()
E = TypeVar("E", bound=BaseException)


class ResponseExpectation:
    def __init__(self, response: ApiResponse) -> None:
        self._response = response

    def ok(self, data: Any = _UNSET) -> ResponseExpectation:
        if not self._response.success:
            raise AssertionError(
                f"Expected response to succeed, but failed with error: {self._response.error!r}"
            )
        if data is not _UNSET and self._response.data != data:
            raise AssertionError(
                f"Expected response data {data!r}, got {self._response.data!r}"
            )
        return self

    def error(
        self,
        message: Any = _UNSET,
        *,
        status: int | None = None,
        code: str | None = None,
    ) -> ResponseExpectation:
        if self._response.success:
            raise AssertionError(
                f"Expected response to fail, but succeeded with data: {self._response.data!r}"
            )
        if message is not _UNSET and self._response.error != message:
            raise AssertionError(
                f"Expected response error {message!r}, got {self._response.error!r}"
            )
        if status is not None and self._response.status != status:
            raise AssertionError(
                f"Expected response status {status!r}, got {self._response.status!r}"
            )
        if code is not None and self._response.code != code:
            raise AssertionError(
                f"Expected response code {code!r}, got {self._response.code!r}"
            )
        return self


class StackExpectation:
    def __init__(self, stack: TestStack) -> None:
        self._stack = stack

    def _matches(
        self,
        topic: str,
        payload: Any = _UNSET,
        *,
        broker: str | None = None,
    ) -> list[Any]:
        result = []
        for msg in self._stack.published:
            if msg.topic != topic:
                continue
            if broker is not None and msg.broker != broker:
                continue
            if payload is not _UNSET and msg.payload != payload:
                continue
            result.append(msg)
        return result

    def published(
        self,
        topic: str,
        payload: Any = _UNSET,
        *,
        broker: str | None = None,
    ) -> StackExpectation:
        if not self._matches(topic, payload, broker=broker):
            details = [f"topic={topic!r}"]
            if payload is not _UNSET:
                details.append(f"payload={payload!r}")
            if broker is not None:
                details.append(f"broker={broker!r}")
            raise AssertionError(
                f"Expected published message ({', '.join(details)}), "
                f"got: {self._stack.published!r}"
            )
        return self

    def not_published(
        self,
        topic: str,
        *,
        broker: str | None = None,
    ) -> StackExpectation:
        found = self._matches(topic, broker=broker)
        if found:
            raise AssertionError(
                f"Expected topic {topic!r} not to be published, but found: {found!r}"
            )
        return self


class MockExpectation:
    def __init__(self, target: NonCallableMock) -> None:
        self._mock = target

    def called(self, times: int | None = None) -> MockExpectation:
        actual = self._mock.call_count
        if times is None:
            if actual < 1:
                raise AssertionError("Expected mock to have been called at least once, got 0 calls")
        elif actual != times:
            raise AssertionError(f"Expected mock to be called {times} time(s), got {actual}")
        return self

    def not_called(self) -> MockExpectation:
        if self._mock.call_count != 0:
            raise AssertionError(
                f"Expected mock not to be called, got {self._mock.call_count} call(s): "
                f"{self._mock.call_args_list!r}"
            )
        return self

    def called_with(self, *args: Any, **kwargs: Any) -> MockExpectation:
        expected = mock_call(*args, **kwargs)
        if expected not in self._mock.call_args_list:
            raise AssertionError(
                f"Expected mock to be called with {expected!r}, "
                f"actual calls: {self._mock.call_args_list!r}"
            )
        return self


class ValueExpectation:
    def __init__(self, value: Any) -> None:
        self._value = value

    def equal(self, expected: Any) -> ValueExpectation:
        if self._value != expected:
            raise AssertionError(f"Expected {self._value!r} to equal {expected!r}")
        return self

    def not_equal(self, unexpected: Any) -> ValueExpectation:
        if self._value == unexpected:
            raise AssertionError(f"Expected {self._value!r} not to equal {unexpected!r}")
        return self

    def contains(self, item: Any) -> ValueExpectation:
        if item not in self._value:
            raise AssertionError(f"Expected {self._value!r} to contain {item!r}")
        return self

    def not_contains(self, item: Any) -> ValueExpectation:
        if item in self._value:
            raise AssertionError(f"Expected {self._value!r} not to contain {item!r}")
        return self

    def length(self, expected: int) -> ValueExpectation:
        actual = len(self._value)
        if actual != expected:
            raise AssertionError(f"Expected length {expected}, got {actual} for {self._value!r}")
        return self

    def is_true(self) -> ValueExpectation:
        if self._value is not True:
            raise AssertionError(f"Expected True, got {self._value!r}")
        return self

    def is_false(self) -> ValueExpectation:
        if self._value is not False:
            raise AssertionError(f"Expected False, got {self._value!r}")
        return self

    def is_none(self) -> ValueExpectation:
        if self._value is not None:
            raise AssertionError(f"Expected None, got {self._value!r}")
        return self

    def not_none(self) -> ValueExpectation:
        if self._value is None:
            raise AssertionError("Expected value not to be None")
        return self

    def matches(self, subset: dict[str, Any]) -> ValueExpectation:
        if not isinstance(self._value, dict):
            raise AssertionError(f"Expected a dict matching {subset!r}, got {self._value!r}")
        for key, expected in subset.items():
            if key not in self._value:
                raise AssertionError(
                    f"Expected key {key!r} in {self._value!r} (matching {subset!r})"
                )
            if self._value[key] != expected:
                raise AssertionError(
                    f"Expected key {key!r} to equal {expected!r}, got {self._value[key]!r}"
                )
        return self

    def gt(self, other: Any) -> ValueExpectation:
        if not (self._value > other):
            raise AssertionError(f"Expected {self._value!r} to be greater than {other!r}")
        return self

    def lt(self, other: Any) -> ValueExpectation:
        if not (self._value < other):
            raise AssertionError(f"Expected {self._value!r} to be less than {other!r}")
        return self

    def gte(self, other: Any) -> ValueExpectation:
        if not (self._value >= other):
            raise AssertionError(f"Expected {self._value!r} to be >= {other!r}")
        return self

    def lte(self, other: Any) -> ValueExpectation:
        if not (self._value <= other):
            raise AssertionError(f"Expected {self._value!r} to be <= {other!r}")
        return self

    def empty(self) -> ValueExpectation:
        if len(self._value) != 0:
            raise AssertionError(f"Expected empty value, got {self._value!r}")
        return self

    def not_empty(self) -> ValueExpectation:
        if len(self._value) == 0:
            raise AssertionError(f"Expected non-empty value, got {self._value!r}")
        return self

    def instance_of(self, cls: type | tuple[type, ...]) -> ValueExpectation:
        if not isinstance(self._value, cls):
            raise AssertionError(
                f"Expected instance of {cls!r}, got {type(self._value).__name__} ({self._value!r})"
            )
        return self


class RaisesContext(Generic[E]):
    def __init__(
        self,
        expected: type[E] | tuple[type[E], ...],
        match: str | None = None,
    ) -> None:
        self._expected = expected
        self._match = match
        self.value: E | None = None

    def __enter__(self) -> RaisesContext[E]:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if exc_type is None:
            names = (
                ", ".join(t.__name__ for t in self._expected)
                if isinstance(self._expected, tuple)
                else self._expected.__name__
            )
            raise AssertionError(f"Expected {names} to be raised, but no exception occurred")
        if not issubclass(exc_type, self._expected):
            return False
        self.value = exc_val
        if self._match is not None and self._match not in str(exc_val):
            raise AssertionError(
                f"Expected {exc_type.__name__} message to contain {self._match!r}, "
                f"got {str(exc_val)!r}"
            ) from exc_val
        return True


class _Expect:
    @overload
    def __call__(self, target: ApiResponse) -> ResponseExpectation: ...

    @overload
    def __call__(self, target: TestStack) -> StackExpectation: ...

    @overload
    def __call__(self, target: NonCallableMock) -> MockExpectation: ...

    @overload
    def __call__(self, target: Any) -> ValueExpectation: ...

    def __call__(self, target: Any) -> Any:
        """Create a readable assertion helper for responses, TestStack, mocks, or plain values."""
        if isinstance(target, ApiResponse):
            return ResponseExpectation(target)
        if isinstance(target, TestStack):
            return StackExpectation(target)
        if isinstance(target, NonCallableMock):
            return MockExpectation(target)
        return ValueExpectation(target)

    def raises(
        self,
        expected: type[E] | tuple[type[E], ...],
        match: str | None = None,
    ) -> RaisesContext[E]:
        """Assert that a sync or async block raises the expected exception."""
        return RaisesContext(expected, match)


expect = _Expect()
