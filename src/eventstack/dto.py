import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, get_args, get_origin, get_type_hints

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field as _pydantic_field,
    PositiveInt,
    SecretStr,
    TypeAdapter,
    ValidationError,
    computed_field,
    field_validator,
    model_validator as _pydantic_model_validator,
)

from .exceptions import BadRequestException, EventStackException
from .guards import RequestContext

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address")
    return cleaned


def _validate_non_empty_str(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("String must not be empty")
    return cleaned


Email = Annotated[str, AfterValidator(_validate_email)]
NonEmptyStr = Annotated[str, AfterValidator(_validate_non_empty_str)]
Secret = SecretStr
DtoConfig = ConfigDict
computed = computed_field


@dataclass(frozen=True)
class _FieldError:
    error: str | EventStackException | type[EventStackException]


def Field(
    *args: Any,
    error: str | EventStackException | type[EventStackException] | None = None,
    **kwargs: Any,
) -> Any:
    """Declare field constraints and an optional custom ``error`` message or exception."""
    field_info = _pydantic_field(*args, **kwargs)
    if error is not None:
        field_info.metadata.append(_FieldError(error))
    return field_info


class Dto(BaseModel):
    """Base Data Transfer Object for EventStack endpoints.

    Unknown fields are ignored (stripped) by default to protect against
    unexpected payload fields. Override ``model_config = DtoConfig(extra="forbid")``
    on any subclass to reject unknown fields instead.
    """

    model_config = ConfigDict(
        extra="ignore",
        populate_by_name=True,
    )

    def to_dict(self, *, exclude_none: bool = False) -> dict[str, Any]:
        return self.model_dump(exclude_none=exclude_none)

    def to_json(self, *, exclude_none: bool = False) -> str:
        return self.model_dump_json(exclude_none=exclude_none)


def validator(*fields: str, mode: str = "after", check_fields: bool | None = None):
    """Field-level validator decorator for ``Dto`` classes."""
    return field_validator(*fields, mode=mode, check_fields=check_fields)


def model_validator(func: Callable | None = None, *, mode: str = "after"):
    """Model-level validator decorator for ``Dto`` classes.

    Supports both ``@model_validator`` (defaults to ``mode="after"``) and
    ``@model_validator(mode="before")``.
    """
    decorator = _pydantic_model_validator(mode=mode)
    if func is not None:
        return decorator(func)
    return decorator


@dataclass(frozen=True)
class _ParamSpec:
    name: str
    required: bool
    adapter: TypeAdapter[Any] | None


@dataclass(frozen=True)
class _HandlerSpec:
    single_model_param: tuple[str, type[BaseModel]] | None
    context_params: tuple[str, ...]
    params: tuple[_ParamSpec, ...]
    param_map: dict[str, _ParamSpec]
    has_var_keyword: bool


_HANDLER_SPEC_CACHE: dict[tuple[Any, bool], _HandlerSpec] = {}


def _is_basemodel_type(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _compile_handler_spec(handler: Callable[..., Any]) -> _HandlerSpec:
    is_bound = inspect.ismethod(handler)
    raw_func = getattr(handler, "__func__", handler)
    cache_key = (raw_func, is_bound)
    cached = _HANDLER_SPEC_CACHE.get(cache_key)
    if cached is not None:
        return cached

    sig = inspect.signature(handler if is_bound else raw_func)
    raw_params = list(sig.parameters.values())
    if not is_bound and hasattr(handler, "__func__") and raw_params and raw_params[0].name in ("self", "cls"):
        raw_params = raw_params[1:]

    try:
        hints = get_type_hints(raw_func, include_extras=True)
    except Exception:
        hints = {}

    has_var_keyword = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in raw_params)
    named_params = [
        p
        for p in raw_params
        if p.kind
        in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )
    ]

    context_params: list[str] = []
    payload_params: list[inspect.Parameter] = []
    for p in named_params:
        ann = hints.get(p.name, p.annotation)
        if isinstance(ann, type) and issubclass(ann, RequestContext):
            context_params.append(p.name)
        else:
            payload_params.append(p)

    single_model_param: tuple[str, type[BaseModel]] | None = None
    if not has_var_keyword and len(payload_params) == 1:
        only = payload_params[0]
        ann = hints.get(only.name, only.annotation)
        if _is_basemodel_type(ann):
            single_model_param = (only.name, ann)

    compiled_params: list[_ParamSpec] = []
    for p in payload_params:
        ann = hints.get(p.name, p.annotation)
        adapter: TypeAdapter[Any] | None = None
        if ann is not inspect.Parameter.empty and ann is not Any:
            try:
                adapter = TypeAdapter(ann)
            except Exception:
                adapter = None
        compiled_params.append(
            _ParamSpec(
                name=p.name,
                required=p.default is inspect.Parameter.empty,
                adapter=adapter,
            )
        )

    spec = _HandlerSpec(
        single_model_param=single_model_param,
        context_params=tuple(context_params),
        params=tuple(compiled_params),
        param_map={p.name: p for p in compiled_params},
        has_var_keyword=has_var_keyword,
    )
    _HANDLER_SPEC_CACHE[cache_key] = spec
    return spec


def _clean_message(msg: str) -> str:
    if msg.startswith("Value error, "):
        return msg[len("Value error, ") :]
    return msg


def _unwrap_model_type(annotation: Any) -> type[BaseModel] | None:
    if _is_basemodel_type(annotation):
        return annotation
    origin = get_origin(annotation)
    if origin is None:
        return None
    for arg in get_args(annotation):
        found = _unwrap_model_type(arg)
        if found is not None:
            return found
    return None


def _lookup_field_error(
    model_cls: type[BaseModel] | None,
    loc: tuple[Any, ...],
) -> str | EventStackException | type[EventStackException] | None:
    if model_cls is None or not loc:
        return None

    current_cls: type[BaseModel] | None = model_cls
    last_field_info = None
    for part in loc:
        if not isinstance(part, str):
            continue
        if current_cls is None:
            return None
        field_info = current_cls.model_fields.get(part)
        if field_info is None:
            return None
        last_field_info = field_info
        current_cls = _unwrap_model_type(field_info.annotation)

    if last_field_info is None:
        return None
    for meta in getattr(last_field_info, "metadata", ()):
        if isinstance(meta, _FieldError):
            return meta.error
    return None


def _build_validation_exception(
    exc: ValidationError,
    *,
    model_cls: type[BaseModel] | None = None,
    prefix: str | None = None,
) -> EventStackException:
    formatted: list[dict[str, str]] = []
    custom_exc: EventStackException | None = None

    for err in exc.errors():
        raw_loc = tuple(err.get("loc", ()))
        loc_parts = [str(part) for part in raw_loc]
        if prefix:
            field = ".".join([prefix, *loc_parts]) if loc_parts else prefix
        else:
            field = ".".join(loc_parts) if loc_parts else "__root__"

        message = _clean_message(str(err.get("msg", "Invalid value")))
        override = _lookup_field_error(model_cls, raw_loc)
        if isinstance(override, str):
            message = override
        elif isinstance(override, EventStackException):
            message = override.message
            if custom_exc is None:
                custom_exc = override
        elif isinstance(override, type) and issubclass(override, EventStackException):
            inst = override()
            message = inst.message
            if custom_exc is None:
                custom_exc = inst

        formatted.append({"field": field, "message": message})

    if custom_exc is not None:
        return EventStackException(
            custom_exc.message,
            custom_exc.status,
            code=custom_exc.code,
            details=custom_exc.details if custom_exc.details is not None else formatted,
        )

    return BadRequestException("Validation failed", details=formatted)


def _format_validation_errors(
    exc: ValidationError,
    *,
    prefix: str | None = None,
) -> list[dict[str, str]]:
    err = _build_validation_exception(exc, prefix=prefix)
    return err.details if isinstance(err.details, list) else []


def validate_endpoint_input(
    handler: Callable[..., Any],
    payload: dict[str, Any],
    *,
    context: RequestContext | None = None,
) -> dict[str, Any]:
    """Validate and coerce ``payload`` against ``handler``'s type annotations.

    Raises ``BadRequestException`` (400) with structured ``details`` on invalid
    or missing input. Parameters annotated as ``RequestContext`` receive
    ``context`` automatically.
    """
    spec = _compile_handler_spec(handler)
    context_kwargs: dict[str, Any] = {}
    if context is not None:
        for ctx_param in spec.context_params:
            context_kwargs[ctx_param] = context

    if spec.single_model_param is not None:
        param_name, model_cls = spec.single_model_param
        raw_input: Any = payload
        if (
            len(payload) == 1
            and param_name in payload
            and param_name not in model_cls.model_fields
            and isinstance(payload[param_name], (dict, BaseModel))
        ):
            raw_input = payload[param_name]

        try:
            validated = (
                raw_input
                if isinstance(raw_input, model_cls)
                else model_cls.model_validate(raw_input)
            )
        except ValidationError as exc:
            raise _build_validation_exception(exc, model_cls=model_cls) from None

        return {**context_kwargs, param_name: validated}

    validated_kwargs: dict[str, Any] = dict(context_kwargs)
    errors: list[dict[str, str]] = []

    for param in spec.params:
        if param.name not in payload:
            if param.required:
                errors.append({"field": param.name, "message": "Field required"})
            continue

        value = payload[param.name]
        if param.adapter is not None:
            try:
                value = param.adapter.validate_python(value)
            except ValidationError as exc:
                errors.extend(_format_validation_errors(exc, prefix=param.name))
                continue

        validated_kwargs[param.name] = value

    if spec.has_var_keyword:
        for key, value in payload.items():
            if key not in spec.param_map:
                validated_kwargs[key] = value

    if errors:
        raise BadRequestException("Validation failed", details=errors)

    return validated_kwargs


__all__ = [
    "Dto",
    "DtoConfig",
    "Email",
    "Field",
    "NonEmptyStr",
    "PositiveInt",
    "Secret",
    "computed",
    "model_validator",
    "validate_endpoint_input",
    "validator",
]

