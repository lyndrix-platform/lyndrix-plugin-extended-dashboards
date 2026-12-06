"""Regressions found in review: ids with a trailing newline, and feature
references that would carry ids of a restricted view to everyone."""

from __future__ import annotations

import pytest

from app.logic.connectors import limits
from app.model.card_schema import validate_against_schema
from app.model.dashboard import validate_dashboard_text
from app.model.issues import Issues
from app.model.sources import check_document_path, check_source_name

DASHBOARD = """\
id: tech
title: Technik
defaults: {connector: ha}
%s
views:
  - id: main
    title: Übersicht
    cards:
      - {type: room, id: hall, name: Flur}
  - id: admin
    title: Verwaltung
    access: {view: dash.tech.admin}
    cards:
      - {type: room, id: vault, name: Tresorraum}
"""


def _errors(text: str) -> list[tuple[str, str]]:
    return [(e.path, e.code) for e in validate_dashboard_text(text).errors]


def test_a_smoke_detector_may_point_at_a_room_of_an_open_view():
    features = "features: {safety: {smoke: [{entity: binary_sensor.s, room: hall}]}}"
    assert validate_dashboard_text(DASHBOARD % features).ok


def test_a_smoke_detector_may_not_point_at_a_room_of_a_restricted_view():
    """Features reach everyone who sees the dashboard; the room id of a view
    with its own access.view must not travel with them."""
    features = "features: {safety: {smoke: [{entity: binary_sensor.s, room: vault}]}}"
    assert _errors(DASHBOARD % features) == [("features.safety.smoke[0].room", "reference")]


def test_a_permission_id_with_a_trailing_newline_is_refused():
    assert validate_dashboard_text(DASHBOARD % "access: {view: dash.tech.view}").ok
    assert not validate_dashboard_text(DASHBOARD % 'access: {view: "dash.tech.view\\n"}').ok


def test_an_entity_reference_with_a_trailing_newline_is_refused():
    text = (DASHBOARD % "").replace("{type: room, id: hall, name: Flur}", '{type: sensor, entity: "sensor.power\\n"}')
    assert ("views[0].cards[0].entity", "entity") in _errors(text)


def test_schema_patterns_mean_end_of_text_not_end_of_line():
    schema = {"type": "string", "pattern": "^[a-z]+$"}
    clean, dirty = Issues(), Issues()
    validate_against_schema(schema, "abc", clean)
    validate_against_schema(schema, "abc\n", dirty)
    assert not clean and dirty


def test_a_pattern_ending_in_an_escaped_dollar_keeps_its_meaning():
    schema = {"type": "string", "pattern": "^cost\\$"}
    found = Issues()
    validate_against_schema(schema, "cost$", found)
    assert not found


def test_connector_and_entity_ids_with_a_trailing_newline_are_refused():
    assert limits.valid_entity_id("light.kitchen") and not limits.valid_entity_id("light.kitchen\n")
    assert limits.valid_connector("ha") and not limits.valid_connector("ha\n")


def test_source_and_document_names_with_a_trailing_newline_are_refused():
    check_source_name("repo")
    check_document_path("wall.yaml")
    for check, value in ((check_source_name, "repo\n"), (check_document_path, "wall.yaml\n")):
        with pytest.raises(Exception):  # noqa: B017 - the module's own error type
            check(value)
