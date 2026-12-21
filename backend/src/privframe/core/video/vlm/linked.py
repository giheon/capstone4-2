"""Answer schemas, serialization and fixture responses for the V2 and V3 observations."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ScenePerson(Answer):
    ref: str
    description: str


PlaceType = Literal[
    "cafe",
    "restaurant",
    "store",
    "office",
    "school",
    "hospital",
    "street",
    "park",
    "transport",
    "vehicle",
    "home",
    "restroom",
    "event",
    "outdoor",
    "other",
    "unknown",
]
Salience = Literal["high", "ordinary", "unclear"]


class SceneAnswer(Answer):
    label_ko: str
    place_type: PlaceType
    setting: str
    scene_description: str
    privacy_contexts: list[str]
    contextual_cues: list[str]
    recording_context: str
    person_descriptions: list[ScenePerson]
    uncertainties: list[str]


class Appearance(Answer):
    kind: Literal["hair", "clothing", "belonging", "mark", "text", "build", "accessory", "other"]
    description: str
    body_region: str
    visual_salience: Salience


class SceneMatch(Answer):
    segment_id: str
    ref: str
    basis: str


class PersonFields(Answer):
    depiction: Literal["present", "printed", "screen", "reflection", "illustration", "unclear"]
    age_band: Literal["child", "teen", "adult", "senior", "unknown"]
    position_ko: str
    appearance: list[Appearance]
    description_ko: str
    role_cues: list[str]
    observed_actions: list[str]
    privacy_contexts: list[str]
    linked_cues: list[str]


class PersonObservation(PersonFields):
    uncertainties: list[str]


class PersonAnswer(PersonFields):
    scene_person_matches: list[SceneMatch]
    uncertainties: list[str]


# vlm.prompts independent-v3-boxed-crops (the user's field revision of 2026-12-09): the scene without
# privacy_contexts, the person without description_ko and without a kind on each appearance item.
class SceneAnswerV3(Answer):
    label_ko: str
    place_type: PlaceType
    setting: str
    scene_description: str
    contextual_cues: list[str]
    recording_context: str
    person_descriptions: list[ScenePerson]
    uncertainties: list[str]


class AppearanceV3(Answer):
    description: str
    body_region: str
    visual_salience: Salience


class PersonObservationV3(Answer):
    depiction: Literal["present", "printed", "screen", "reflection", "illustration", "unclear"]
    age_band: Literal["child", "teen", "adult", "senior", "unknown"]
    position_ko: str
    appearance: list[AppearanceV3]
    role_cues: list[str]
    observed_actions: list[str]
    privacy_contexts: list[str]
    linked_cues: list[str]
    uncertainties: list[str]


ANSWERS = {
    "vlm.scene.v2": SceneAnswer,
    "vlm.person.v2": PersonAnswer,
    "vlm.person.v2.independent": PersonObservation,
    "vlm.scene.v3": SceneAnswerV3,
    "vlm.person.v3.independent": PersonObservationV3,
}


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fixture_answer(schema, fixture, target):
    # Derive only what the existing scripted fixture explicitly supplies.
    v2 = schema.split(".")[2] == "v2"
    if schema.startswith("vlm.scene."):
        scene = fixture.scene(target)
        return dict(
            label_ko=scene["label_ko"],
            place_type=scene["place_type"],
            setting=scene["setting"],
            scene_description=scene["summary_ko"],
            **({"privacy_contexts": []} if v2 else {}),
            contextual_cues=[],
            recording_context="",
            person_descriptions=[],
            uncertainties=[],
        )
    person = fixture.person(target)
    return dict(
        depiction="unclear",
        age_band=person["age_band"],
        position_ko="",
        appearance=[],
        **({"description_ko": person["description_ko"]} if v2 else {}),
        role_cues=person["role_cues"],
        observed_actions=[],
        privacy_contexts=[],
        linked_cues=[],
        **({"scene_person_matches": []} if schema == "vlm.person.v2" else {}),
        uncertainties=[],
    )
