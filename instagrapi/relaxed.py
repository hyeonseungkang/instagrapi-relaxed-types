"""Relax upstream's strict pydantic schemas at class-creation time.

Every model in ``instagrapi.types`` inherits from ``RelaxedBaseModel``
(through ``TypesBaseModel``). When a subclass is created, each of its fields is
changed so that:

* a field missing from the response becomes ``None`` instead of raising
  ``ValidationError`` (required fields get ``Optional[...]`` and default ``None``);
* a value that fails validation (``""`` for an ``HttpUrl``, ``"abc"`` for an
  ``int``, ...), including a failure raised by an upstream ``@field_validator``,
  is replaced with the field's fallback and logged, instead of failing the
  whole model. The fallback is the upstream default when the field has one
  (``bio_links = []`` stays a list), otherwise ``None``.

Identity fields (``STRICT_FIELDS``: ``pk``, ``id``, ``username``) keep
upstream's behavior. Upstream code relies on a validation error there to fall
back to another endpoint and to avoid caching or building requests with an
unusable identity.

A model used in ``Union[Model, dict]`` keeps unknown keys (``extra="allow"``):
once relaxed, the model branch accepts any dict, which would otherwise drop
keys the ``dict`` branch used to keep.

Keeping this logic here, and touching ``types.py`` only where
``TypesBaseModel`` is declared, means fields upstream adds or changes are
relaxed automatically. Those two lines are re-applied on every upstream sync by
``scripts/apply_relaxed_patch.py``. See ``design/`` for the reasoning.
"""

import copy
import inspect
import logging
import sys
import typing
from typing import Annotated, Any, Callable, ClassVar, Dict, Optional, Union

from pydantic import (
    BaseModel,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    WrapValidator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError, PydanticUndefined

logger = logging.getLogger(__name__)

STRICT_FIELDS = frozenset({"pk", "id", "username"})
_RELAXED_MARKER = "__instagrapi_relaxed__"


def _none() -> None:
    return None


def _make_lenient(fallback: Callable[[], Any]) -> WrapValidator:
    def _lenient(
        value: Any, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
    ) -> Any:
        try:
            return handler(value)
        except ValidationError as e:
            if _touches_identity(e):
                # A nested model's pk/id/username is invalid: keep upstream's
                # error instead of hiding the whole nested object.
                raise
            logger.warning(
                "instagrapi-relaxed: invalid value for field %r replaced with its fallback: %s",
                info.field_name,
                e.errors(include_url=False, include_input=False),
            )
            return fallback()

    return WrapValidator(_lenient)


def _touches_identity(error: ValidationError) -> bool:
    return any(
        isinstance(part, str) and part in STRICT_FIELDS
        for err in error.errors(include_url=False, include_input=False)
        for part in err["loc"]
    )


def _own_annotations(cls: type) -> dict:
    if sys.version_info >= (3, 14):
        import annotationlib

        return dict(
            annotationlib.get_annotations(cls, format=annotationlib.Format.FORWARDREF)
        )
    return dict(cls.__dict__.get("__annotations__", {}))


def _is_class_var(annotation: Any) -> bool:
    if isinstance(annotation, str):
        return annotation.replace("typing.", "").startswith("ClassVar")
    if isinstance(annotation, typing.ForwardRef):
        return _is_class_var(annotation.__forward_arg__)
    return annotation is ClassVar or typing.get_origin(annotation) is ClassVar


def _split_annotated(annotation: Any):
    """``Annotated[X, m1, m2]`` -> ``(X, [m1, m2])``; anything else -> ``(annotation, [])``."""
    if typing.get_origin(annotation) is Annotated:
        inner, *metadata = typing.get_args(annotation)
        return inner, list(metadata)
    return annotation, []


def _default_fallback(cls: type, name: str, metadata: list) -> Optional[Callable[[], Any]]:
    """The field's upstream default as a factory, or None when it has none."""
    infos = [m for m in metadata if isinstance(m, FieldInfo)]
    if name in cls.__dict__:
        value = cls.__dict__[name]
        if not isinstance(value, FieldInfo):
            return lambda: copy.deepcopy(value)
        infos.append(value)
    for info in infos:
        if info.default_factory is not None:
            factory = info.default_factory
            try:
                takes_data = len(inspect.signature(factory).parameters) == 1
            except (TypeError, ValueError):
                takes_data = False
            return (lambda: factory({})) if takes_data else factory
        if info.default is not PydanticUndefined:
            default = info.default
            return lambda: copy.deepcopy(default)
    return None


def _union_members(annotation: Any) -> list:
    inner, _ = _split_annotated(annotation)
    if typing.get_origin(inner) is Union:
        members = []
        for arg in typing.get_args(inner):
            members.extend(_union_members(arg))
        return members
    return [inner]


def _keep_unknown_keys_in_dict_unions(annotation: Any) -> None:
    members = _union_members(annotation)
    if not any(m is dict or m is Dict or typing.get_origin(m) is dict for m in members):
        return
    for model in members:
        if (
            isinstance(model, type)
            and issubclass(model, RelaxedBaseModel)
            and model.model_config.get("extra") != "allow"
        ):
            model.model_config["extra"] = "allow"
            model.model_rebuild(force=True)


def _relax_field_validators(cls: type, fallbacks: dict) -> None:
    """Make upstream ``@field_validator`` failures fall back like type errors.

    pydantic runs decorator validators outside the field's annotated metadata,
    so the lenient ``WrapValidator`` cannot catch what they raise. Each
    classmethod field validator is replaced with one that always receives the
    ``ValidationInfo`` (to know which field failed) and passes it on only if
    the upstream function takes it.
    """
    for proxy in cls.__dict__.values():
        decorator_info = getattr(proxy, "decorator_info", None)
        wrapped = getattr(proxy, "wrapped", None)
        if not isinstance(wrapped, classmethod) or not hasattr(decorator_info, "check_fields"):
            continue  # not a classmethod field_validator
        func = wrapped.__func__
        if getattr(func, _RELAXED_MARKER, False):
            continue
        mode = getattr(decorator_info, "mode", "after")
        try:
            n_params = len(inspect.signature(func).parameters)  # includes cls
        except (TypeError, ValueError):
            continue
        takes_info = n_params >= (4 if mode == "wrap" else 3)
        proxy.wrapped = classmethod(_relaxed_validator(func, mode, takes_info, fallbacks))


def _relaxed_validator(func, mode: str, takes_info: bool, fallbacks: dict):
    def call(cls, value, extra, info):
        try:
            return func(cls, value, *extra, *((info,) if takes_info else ()))
        except (ValueError, AssertionError, PydanticCustomError) as e:
            name = info.field_name
            if name in STRICT_FIELDS:
                raise
            logger.warning(
                "instagrapi-relaxed: validator %s rejected field %r; replaced with its fallback (%s)",
                func.__qualname__,
                name,
                type(e).__name__,
            )
            return fallbacks.get(name, _none)()

    if mode == "wrap":

        def relaxed(cls, value, handler, info):
            return call(cls, value, (handler,), info)

    else:

        def relaxed(cls, value, info):
            return call(cls, value, (), info)

    # No functools.wraps: pydantic must see this signature (with info), not
    # the upstream function's.
    relaxed.__name__ = func.__name__
    relaxed.__qualname__ = func.__qualname__
    relaxed.__doc__ = func.__doc__
    relaxed.__module__ = func.__module__
    setattr(relaxed, _RELAXED_MARKER, True)
    return relaxed


class RelaxedBaseModel(BaseModel):
    """Base model whose subclasses accept partial or malformed responses."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        # Runs inside type.__new__, before pydantic collects the fields, so the
        # rewritten annotations and defaults are what pydantic sees, including
        # when it re-collects fields later to resolve forward references.
        super().__init_subclass__(**kwargs)
        annotations = _own_annotations(cls)
        required = set(getattr(cls, "__instagrapi_required__", ()))
        fallbacks = dict(getattr(cls, "__instagrapi_fallbacks__", {}))
        for name, annotation in annotations.items():
            if name.startswith("_") or name == "model_config":
                continue
            if _is_class_var(annotation) or name in STRICT_FIELDS:
                continue
            if not isinstance(annotation, (str, typing.ForwardRef)):
                _keep_unknown_keys_in_dict_unions(annotation)
            inner, inner_metadata = _split_annotated(annotation)
            fallback = _default_fallback(cls, name, inner_metadata)
            if fallback is None:
                required.add(name)
                fallback = _none
                value = cls.__dict__.get(name)
                if isinstance(value, FieldInfo):
                    # Keep alias etc. by moving Field(...) into the annotation.
                    inner_metadata.append(value)
                setattr(cls, name, None)
            fallbacks[name] = fallback
            # Annotated metadata (e.g. Field(alias=...)) must stay at the top
            # level: pydantic ignores Field() nested inside Optional[...].
            annotations[name] = Annotated[
                (Optional[inner], *inner_metadata, _make_lenient(fallback))
            ]
        cls.__annotations__ = annotations
        _relax_field_validators(cls, fallbacks)
        # Names of fields upstream declared as required, for missing-field logs.
        cls.__instagrapi_required__ = frozenset(required)
        cls.__instagrapi_fallbacks__ = fallbacks

    @model_validator(mode="before")
    @classmethod
    def _log_missing_required(cls, data: Any) -> Any:
        if isinstance(data, dict) and logger.isEnabledFor(logging.DEBUG):
            missing = [
                n
                for n in getattr(cls, "__instagrapi_required__", ())
                if n not in data
                and (cls.model_fields[n].alias or n) not in data
            ]
            if missing:
                logger.debug(
                    "instagrapi-relaxed: %s is missing required fields %s",
                    cls.__name__,
                    sorted(missing),
                )
        return data
