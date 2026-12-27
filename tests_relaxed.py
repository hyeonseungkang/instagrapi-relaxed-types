"""Offline tests for instagrapi-relaxed-types (no Instagram account needed)."""

import importlib
import logging
import pkgutil
from typing import List

import pytest
from pydantic import BaseModel, Field

import instagrapi
from instagrapi.relaxed import RelaxedBaseModel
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


@pytest.mark.parametrize("model", ALL_MODELS, ids=MODEL_IDS)
def test_every_model_accepts_empty_response(model):
    model()


@pytest.mark.parametrize("model", ALL_MODELS, ids=MODEL_IDS)
def test_no_field_is_required(model):
    assert [n for n, f in model.model_fields.items() if f.is_required()] == []


def test_missing_fields_become_none():
    user = User(pk="1", username="someone")
    assert user.pk == "1"
    assert user.username == "someone"
    assert user.full_name is None
    assert user.follower_count is None


def test_present_fields_are_still_validated_and_coerced():
    user = User(pk=123, follower_count="42", profile_pic_url="https://example.com/a.jpg")
    assert user.pk == "123"  # coerce_numbers_to_str kept from upstream
    assert user.follower_count == 42
    assert str(user.profile_pic_url) == "https://example.com/a.jpg"


def test_upstream_defaults_are_kept():
    user = User()
    assert user.biography == ""
    assert user.bio_links == []


def test_invalid_values_become_none_and_are_logged(caplog):
    with caplog.at_level(logging.WARNING, logger="instagrapi.relaxed"):
        user = User(pk="1", profile_pic_url="", follower_count="abc")
    assert user.pk == "1"
    assert user.profile_pic_url is None
    assert user.follower_count is None
    logged = caplog.text
    assert "profile_pic_url" in logged and "follower_count" in logged


def test_nested_models_are_relaxed():
    media = Media(pk="1", user={"pk": "2"}, location={"name": "Seoul"})
    assert isinstance(media.user, UserShort)
    assert media.user.pk == "2"
    assert media.user.username is None
    assert isinstance(media.location, Location)
    assert media.location.name == "Seoul"


def test_invalid_item_in_nested_model_does_not_fail_parent():
    media = Media(pk="1", user={"pk": "2", "profile_pic_url": "not a url"})
    assert media.user.pk == "2"
    assert media.user.profile_pic_url is None


def test_missing_required_fields_logged_at_debug(caplog):
    with caplog.at_level(logging.DEBUG, logger="instagrapi.relaxed"):
        User(pk="1")
    assert "User is missing required fields" in caplog.text
    assert "'username'" in caplog.text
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
    parent = _FwdParent(tags=[{"count": "x"}])
    assert parent.name is None
    assert parent.alias_field is None
    assert parent.tags == [_FwdChild(pk=None, count=None)]
    assert _FwdParent(tags="not a list").tags is None
    assert _FwdParent(aliasField="5").alias_field == 5
