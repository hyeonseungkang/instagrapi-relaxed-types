"""Relax upstream's strict pydantic schemas at class-creation time.

Every model in ``instagrapi.types`` inherits from ``RelaxedBaseModel``
(through ``TypesBaseModel``). When a subclass is created, each of its fields is
changed so that:

* a field missing from the response becomes ``None`` instead of raising
  ``ValidationError`` (required fields get ``Optional[...]`` and default ``None``);
* a value that fails validation (``""`` for an ``HttpUrl``, ``"abc"`` for an
  ``int``, ...) is replaced with ``None`` and logged, instead of failing the
  whole model.

Keeping this logic here, and touching ``types.py`` only where
``TypesBaseModel`` is declared, means fields upstream adds or changes are
relaxed automatically. Those two lines are re-applied on every upstream sync by
``scripts/apply_relaxed_patch.py``. See ``design/`` for the reasoning.
"""

import logging
import sys
import typing
from typing import Annotated, Any, ClassVar, Optional

from pydantic import (
    BaseModel,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    WrapValidator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

logger = logging.getLogger(__name__)


def _lenient(
    value: Any, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
) -> Any:
    try:
        return handler(value)
    except ValidationError as e:
        logger.warning(
            "instagrapi-relaxed: invalid value for field %r replaced with None: %s",
            info.field_name,
            e.errors(include_url=False),
        )
        return None


_LENIENT_VALIDATOR = WrapValidator(_lenient)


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


def _is_required(cls: type, name: str) -> bool:
    if name not in cls.__dict__:
        return True
    value = cls.__dict__[name]
    return (
        isinstance(value, FieldInfo)
        and value.default is PydanticUndefined
        and value.default_factory is None
    )


class RelaxedBaseModel(BaseModel):
    """Base model whose subclasses accept partial or malformed responses."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        # Runs inside type.__new__, before pydantic collects the fields, so the
        # rewritten annotations and defaults are what pydantic sees, including
        # when it re-collects fields later to resolve forward references.
        super().__init_subclass__(**kwargs)
        annotations = _own_annotations(cls)
        required = set(getattr(cls, "__instagrapi_required__", ()))
        for name, annotation in annotations.items():
            if name.startswith("_") or name == "model_config":
                continue
            if _is_class_var(annotation):
                continue
            metadata = [_LENIENT_VALIDATOR]
            if _is_required(cls, name):
                required.add(name)
                value = cls.__dict__.get(name)
                if isinstance(value, FieldInfo):
                    # Keep alias etc. by moving Field(...) into the annotation.
                    metadata.insert(0, value)
                setattr(cls, name, None)
            annotations[name] = Annotated[(Optional[annotation], *metadata)]
        cls.__annotations__ = annotations
        # Names of fields upstream declared as required, for missing-field logs.
        cls.__instagrapi_required__ = frozenset(required)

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
