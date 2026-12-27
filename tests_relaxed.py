"""Offline tests for instagrapi-relaxed-types (no Instagram account needed)."""

import importlib
import logging
import pkgutil
from typing import Annotated, List, Optional, Union

import pytest
from pydantic import BaseModel, Field, ValidationError, field_validator

import instagrapi
from instagrapi.relaxed import STRICT_FIELDS, RelaxedBaseModel
from instagrapi.types import Location, Media, TypesBaseModel, User, UserShort


def _discover_models():
    """Every pydantic model defined anywhere in the instagrapi package."""
    for info in pkgutil.walk_packages(instagrapi.__path__, "instagrapi."):
        importlib.import_module(info.name)
    found, stack = set(), [BaseModel]
    while stack:
        for sub in stack.pop().__subclasses__():
            if sub not in found:
                found.add(sub)
                stack.append(sub)
    return sorted(
        (
            m
            for m in found
            if m.__module__.startswith("instagrapi.")
            and m not in (RelaxedBaseModel, TypesBaseModel)
        ),
        key=lambda m: (m.__module__, m.__qualname__),
    )


ALL_MODELS = _discover_models()
MODEL_IDS = [f"{m.__module__}.{m.__qualname__}" for m in ALL_MODELS]


def test_discovery_finds_upstream_models():
    assert {User, Media, UserShort, Location} <= set(ALL_MODELS)


@pytest.mark.parametrize("model", ALL_MODELS, ids=MODEL_IDS)
def test_every_model_inherits_relaxed_base(model):
    """Guards against upstream adding a model that bypasses TypesBaseModel."""
    assert issubclass(model, TypesBaseModel), (
        f"{model.__module__}.{model.__qualname__} does not inherit TypesBaseModel, "
        "so its schema is not relaxed"
    )


def _strict_required(model):
    return [n for n, f in model.model_fields.items() if f.is_required()]


@pytest.mark.parametrize("model", ALL_MODELS, ids=MODEL_IDS)
def test_every_model_accepts_a_response_with_only_identity_fields(model):
    model(**{name: "1" for name in _strict_required(model)})


@pytest.mark.parametrize("model", ALL_MODELS, ids=MODEL_IDS)
def test_only_identity_fields_stay_required(model):
    assert set(_strict_required(model)) <= STRICT_FIELDS


def test_missing_fields_become_none():
    user = User(pk="1", username="someone")
    assert user.pk == "1"
    assert user.username == "someone"
    assert user.full_name is None
    assert user.follower_count is None


@pytest.mark.parametrize(
    "data",
    [{"username": "someone"}, {"pk": None, "username": "someone"}, {"pk": "1"}],
    ids=["pk-missing", "pk-null", "username-missing"],
)
def test_identity_fields_keep_upstream_validation(data):
    """Upstream falls back to another endpoint on these errors; keep them."""
    with pytest.raises(ValidationError):
        User(**data)


def test_present_fields_are_still_validated_and_coerced():
    user = User(
        pk=123, username="u", follower_count="42", profile_pic_url="https://example.com/a.jpg"
    )
    assert user.pk == "123"  # coerce_numbers_to_str kept from upstream
    assert user.follower_count == 42
    assert str(user.profile_pic_url) == "https://example.com/a.jpg"


def test_upstream_defaults_are_kept():
    user = User(pk="1", username="u")
    assert user.biography == ""
    assert user.bio_links == []


def test_invalid_value_falls_back_to_upstream_default():
    user = User(pk="1", username="u", bio_links="not a list")
    assert user.bio_links == []
    assert User(pk="2", username="v", bio_links="x").bio_links is not user.bio_links


def test_invalid_values_become_none_and_are_logged_without_input(caplog):
    with caplog.at_level(logging.WARNING, logger="instagrapi.relaxed"):
        user = User(
            pk="1", username="u", profile_pic_url="secret-value", follower_count="abc"
        )
    assert user.profile_pic_url is None
    assert user.follower_count is None
    logged = caplog.text
    assert "profile_pic_url" in logged and "follower_count" in logged
    assert "secret-value" not in logged


def test_nested_models_are_relaxed():
    media = Media(pk="1", id="1_2", code="c", user={"pk": "2"}, location={"name": "Seoul"})
    assert isinstance(media.user, UserShort)
    assert media.user.pk == "2"
    assert media.user.username is None
    assert isinstance(media.location, Location)
    assert media.location.name == "Seoul"


def test_invalid_item_in_nested_model_does_not_fail_parent():
    media = Media(pk="1", id="1_2", code="c", user={"pk": "2", "profile_pic_url": "not a url"})
    assert media.user.pk == "2"
    assert media.user.profile_pic_url is None


def test_nested_identity_error_still_fails_parent():
    with pytest.raises(ValidationError):
        Media(pk="1", id="1_2", code="c", user={"pk": ["not", "an", "id"]})


def test_missing_required_fields_logged_at_debug(caplog):
    with caplog.at_level(logging.DEBUG, logger="instagrapi.relaxed"):
        User(pk="1", username="u")
    assert "User is missing required fields" in caplog.text
    assert "'full_name'" in caplog.text
    assert "'pk'" not in caplog.text


def test_plain_pydantic_models_are_untouched():
    class Plain(BaseModel):
        pk: str

    with pytest.raises(Exception):
        Plain()


class _FwdParent(TypesBaseModel):
    name: str
    tags: List["_FwdChild"] = []
    alias_field: int = Field(alias="aliasField")


class _FwdChild(TypesBaseModel):
    pk: str
    count: int


def test_forward_references_are_relaxed():
    """Upstream uses forward refs such as List["Usertag"]; pydantic resolves
    them later by re-collecting fields, which must not undo the relaxation."""
    parent = _FwdParent(tags=[{"pk": "1", "count": "x"}])
    assert parent.name is None
    assert parent.alias_field is None
    assert parent.tags == [_FwdChild(pk="1", count=None)]
    assert _FwdParent(tags="not a list").tags == []
    assert _FwdParent(aliasField="5").alias_field == 5


class _Validated(TypesBaseModel):
    pk: str
    url: str
    note: str = "default"

    @field_validator("url", "note")
    @classmethod
    def _reject_bad(cls, v):
        if v == "bad":
            raise ValueError("bad value")
        return v

    @field_validator("pk")
    @classmethod
    def _reject_bad_pk(cls, v):
        if v == "bad":
            raise ValueError("bad pk")
        return v


def test_upstream_field_validator_errors_fall_back(caplog):
    with caplog.at_level(logging.WARNING, logger="instagrapi.relaxed"):
        model = _Validated(pk="1", url="bad", note="bad")
    assert model.url is None
    assert model.note == "default"
    assert "_reject_bad" in caplog.text
    assert _Validated(pk="1", url="ok").url == "ok"


def test_field_validator_on_identity_field_still_raises():
    with pytest.raises(ValidationError):
        _Validated(pk="bad")


class _AnnotatedAlias(TypesBaseModel):
    pk: str
    value: Annotated[str, Field(alias="Value")]
    items: Annotated[List[int], Field(default_factory=list)]


def test_annotated_field_metadata_is_kept():
    model = _AnnotatedAlias(pk="1", Value="v")
    assert model.value == "v"
    assert _AnnotatedAlias.model_fields["value"].alias == "Value"
    assert _AnnotatedAlias(pk="1").value is None
    assert _AnnotatedAlias(pk="1", items="x").items == []


class _Clip(TypesBaseModel):
    name: str


class _HasDictUnion(TypesBaseModel):
    pk: str
    clip: Optional[Union[_Clip, dict]] = None


def test_model_in_dict_union_keeps_unknown_keys():
    model = _HasDictUnion(pk="1", clip={"future_key": "keep"})
    data = model.clip.model_dump() if isinstance(model.clip, BaseModel) else model.clip
    assert data["future_key"] == "keep"


class _ValidatorShapes(TypesBaseModel):
    pk: str
    with_info: str = "a"
    wrapped: int = 7

    @field_validator("with_info")
    @classmethod
    def _uses_info(cls, v, info):
        if v == "bad":
            raise ValueError(f"bad {info.field_name}")
        return v

    @field_validator("wrapped", mode="wrap")
    @classmethod
    def _wraps(cls, v, handler):
        if v == "boom":
            raise ValueError("boom")
        return handler(v)


def test_validator_with_info_and_wrap_mode_fall_back():
    model = _ValidatorShapes(pk="1", with_info="bad", wrapped="boom")
    assert model.with_info == "a"
    assert model.wrapped == 7
    ok = _ValidatorShapes(pk="1", with_info="fine", wrapped="3")
    assert (ok.with_info, ok.wrapped) == ("fine", 3)
