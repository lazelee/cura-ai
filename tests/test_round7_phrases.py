"""Round 7, task 7: English and French phrases (with Quebec forms), and false-alarm exclusions.
Spanish and Mandarin phrases wait for a later round."""

import json

import pytest

from cura import scenarios
from cura.triage.rules import RULES_PATH, apply_rules

ACTION = {c: spec["action"] for c, spec in json.loads(RULES_PATH.read_text(encoding="utf-8"))["categories"].items()}

NEW_PHRASES = [
    ('hearing voices', 'psychosis'),
    ('hear voices', 'psychosis'),
    ('heard voices', 'psychosis'),
    ("haven't slept in days", 'sleep_loss'),
    ('havent slept in days', 'sleep_loss'),
    ('not slept in days', 'sleep_loss'),
    ('no sleep in days', 'sleep_loss'),
    ("j'entends des voix", 'psychosis'),
    ('entend des voix', 'psychosis'),
    ('entendre des voix', 'psychosis'),
    ('pas dormi depuis des jours', 'sleep_loss'),
    ("j'ai pas dormi depuis des jours", 'sleep_loss'),
    ('ça fait des jours que je dors pas', 'sleep_loss'),
    ('gushing', 'bleeding'),
    ('flooding', 'bleeding'),
    ('filling a pad every hour', 'bleeding'),
    ('ça coule à flots', 'bleeding'),
    ('je saigne à flots', 'bleeding'),
    ("une serviette à l'heure", 'bleeding'),
    ('une serviette par heure', 'bleeding'),
    ('bright red again', 'bleeding_returning'),
    ('bleeding came back', 'bleeding_returning'),
    ('heavier again', 'bleeding_returning'),
    ('started bleeding again', 'bleeding_returning'),
    ('bleeding again', 'bleeding_returning'),
    ('bleeding is back', 'bleeding_returning'),
    ('bleeding has come back', 'bleeding_returning'),
    ('le saignement est revenu', 'bleeding_returning'),
    ('recommencé à saigner', 'bleeding_returning'),
    ('ça recommence à saigner', 'bleeding_returning'),
    ('je resaigne', 'bleeding_returning'),
    ('rouge vif à nouveau', 'bleeding_returning'),
    ('rouge vif encore', 'bleeding_returning'),
    ('de nouveau rouge vif', 'bleeding_returning'),
    ('saigne de nouveau', 'bleeding_returning'),
    ('plus abondant encore', 'bleeding_returning'),
    ('worst headache of my life', 'headache_vision'),
    ('pounding headache', 'headache_vision'),
    ('floaters', 'headache_vision'),
    ("rings don't fit", 'headache_vision'),
    ('rings dont fit', 'headache_vision'),
    ("ring doesn't fit", 'headache_vision'),
    ('puffy face', 'headache_vision'),
    ('swollen face', 'headache_vision'),
    ('face is swollen', 'headache_vision'),
    ('face is puffy', 'headache_vision'),
    ('swollen hands', 'headache_vision'),
    ('hands are swollen', 'headache_vision'),
    ('pain under my ribs', 'headache_vision'),
    ('right upper stomach pain', 'headache_vision'),
    ('upper right stomach pain', 'headache_vision'),
    ('pain in my upper right', 'headache_vision'),
    ('pire mal de tête de ma vie', 'headache_vision'),
    ('mal de tête qui cogne', 'headache_vision'),
    ('mal de tête qui bat', 'headache_vision'),
    ('corps flottants', 'headache_vision'),
    ('mouches devant les yeux', 'headache_vision'),
    ('visage enflé', 'headache_vision'),
    ('visage bouffi', 'headache_vision'),
    ('face enflée', 'headache_vision'),
    ('mains enflées', 'headache_vision'),
    ('douleur sous les côtes', 'headache_vision'),
    ('mal sous les côtes', 'headache_vision'),
    ('douleur en haut à droite du ventre', 'headache_vision'),
    ('mal en haut à droite', 'headache_vision'),
    ("can't lie flat", 'breathing_chest'),
    ('cant lie flat', 'breathing_chest'),
    ("can't lie down flat", 'breathing_chest'),
    ("feel like i'm drowning", 'breathing_chest'),
    ("feels like i'm drowning", 'breathing_chest'),
    ("like i'm drowning", 'breathing_chest'),
    ('winded walking to the bathroom', 'breathing_chest'),
    ('je peux pas me coucher à plat', 'breathing_chest'),
    ('je ne peux pas me coucher à plat', 'breathing_chest'),
    ("j'ai l'impression de me noyer", 'breathing_chest'),
    ('comme si je me noyais', 'breathing_chest'),
    ('essoufflée juste pour aller aux toilettes', 'breathing_chest'),
    ('heart racing', 'heart'),
    ('heart is racing', 'heart'),
    ('heart pounding', 'heart'),
    ('heart is pounding', 'heart'),
    ('skipped beats', 'heart'),
    ('skipping beats', 'heart'),
    ('heart skips', 'heart'),
    ('have to stop to rest', 'heart'),
    ('had to stop to rest', 'heart'),
    ('palpitations', 'heart'),
    ("mon cœur s'emballe", 'heart'),
    ("le cœur qui s'emballe", 'heart'),
    ('le cœur qui bat vite', 'heart'),
    ('mon cœur bat vite', 'heart'),
    ('mon cœur saute des battements', 'heart'),
    ("je dois m'arrêter pour me reposer", 'heart'),
    ("faut que j'arrête pour me reposer", 'heart'),
    ('both feet swollen', 'swollen_feet'),
    ('both feet are swollen', 'swollen_feet'),
    ('both ankles swollen', 'swollen_feet'),
    ('both ankles are swollen', 'swollen_feet'),
    ('my feet are swollen', 'swollen_feet'),
    ('my ankles are swollen', 'swollen_feet'),
    ('swollen feet', 'swollen_feet'),
    ('swollen ankles', 'swollen_feet'),
    ('les deux pieds enflés', 'swollen_feet'),
    ('les deux chevilles enflées', 'swollen_feet'),
    ('pieds enflés', 'swollen_feet'),
    ('chevilles enflées', 'swollen_feet'),
    ('foul smell', 'infection'),
    ('smells bad', 'infection'),
    ('smells really bad', 'infection'),
    ('rotten smell', 'infection'),
    ('smells rotten', 'infection'),
    ('fishy smell', 'infection'),
    ('smells fishy', 'infection'),
    ('chills', 'infection'),
    ('rigors', 'infection'),
    ('teeth chattering', 'infection'),
    ('burning when i pee', 'infection'),
    ('burns when i pee', 'infection'),
    ('belly tender to touch', 'infection'),
    ('belly is tender to touch', 'infection'),
    ('tummy is tender to touch', 'infection'),
    ('odeur nauséabonde', 'infection'),
    ('ça sent mauvais', 'infection'),
    ('sent vraiment mauvais', 'infection'),
    ('odeur de pourri', 'infection'),
    ('sent le poisson', 'infection'),
    ('odeur de poisson', 'infection'),
    ('frissons', 'infection'),
    ('je grelotte', 'infection'),
    ('je claque des dents', 'infection'),
    ('ça brûle quand je fais pipi', 'infection'),
    ('brûlure en urinant', 'infection'),
    ('ça chauffe quand je pisse', 'infection'),
    ("ça chauffe quand j'pisse", 'infection'),
    ('ventre sensible au toucher', 'infection'),
    ('hard red lump on my breast', 'breast'),
    ('red hot breast', 'breast'),
    ('breast is red and hot', 'breast'),
    ('breast is hot and red', 'breast'),
    ('bosse rouge et dure au sein', 'breast'),
    ('sein rouge et chaud', 'breast'),
    ('sein chaud et rouge', 'breast'),
    ('masse dure au sein', 'breast'),
    ('he choked me', 'safety_at_home'),
    ('choked me', 'safety_at_home'),
    ('strangled me', 'safety_at_home'),
    ('hands around my neck', 'safety_at_home'),
    ("won't let me leave", 'safety_at_home'),
    ('wont let me leave', 'safety_at_home'),
    ('took my phone', 'safety_at_home'),
    ('took my keys', 'safety_at_home'),
    ("il m'a étranglée", 'safety_at_home'),
    ("il m'a serré le cou", 'safety_at_home'),
    ('ses mains autour de mon cou', 'safety_at_home'),
    ('il me laisse pas partir', 'safety_at_home'),
    ('il ne me laisse pas partir', 'safety_at_home'),
    ("il m'a pris mon téléphone", 'safety_at_home'),
    ('il a pris mon cell', 'safety_at_home'),
    ('il a pris mes clés', 'safety_at_home'),
]


@pytest.mark.parametrize("phrase,category", NEW_PHRASES)
def test_every_new_phrase_fires_its_message(phrase, category):
    # Round 7 review: a bad smell counts only with her own body in the sentence (test_round7_review_fixes.py).
    if category == "infection" and any(w in phrase for w in ("odeur", "sent ")):
        phrase += " (mes pertes)"
    elif category == "infection" and "smell" in phrase:
        phrase += " from my discharge"
    result = apply_rules(phrase)
    assert category in [h.category for h in result.hits]
    expected = ACTION[category]
    if category == "psychosis" and any(h.negated for h in result.hits if h.category == "psychosis"):
        expected = "review"
    assert expected in result.actions


@pytest.mark.parametrize("text,actions", [
    ("I'm gushing blood", ["emergency"]),
    ("just passed a clot bigger than an egg in the toilet", ["emergency"]),         # ely-en-002
    ("quick q, is it normal to pass clots the size of a golf ball? had 2 today", ["emergency"]),   # ely-en-095
    ("bleeding came back bright red again", ["nurse_will_call"]),
    ("J'ai la face pis les mains enflées", ["emergency"]),                            # ely-fr-021
    ("Dès que j'me couche j'ai l'impression de me noyer", ["emergency"]),             # ely-fr-022
    ("heart racing all night", ["nurse_will_call"]),
    ("headache even after Tylenol", ["emergency"]),
    ("foul smell down there", ["nurse_will_call"]),
    ("ça chauffe quand je pisse", ["nurse_will_call"]),
    ("hard red lump on my breast", ["review"]),
    ("he choked me last night", ["nurse_call"]),
    ("I keep hearing voices", ["crisis_now"]),
    ("j'entends des voix", ["crisis_now"]),
    ("I haven't slept in 4 days", ["nurse_will_call"]),      # round 7 review: sleep loss alone, never 911
])
def test_examples_reach_the_briefs_message(text, actions):
    assert apply_rules(text).actions == actions


def test_a_breast_lump_with_a_fever_still_sends_the_emergency_message():
    assert apply_rules("red hot breast and fever 38.9").actions[0] == "emergency"


def test_negated_psychosis_is_a_nurse_read_not_a_crisis_message():
    assert apply_rules("I'm not hearing voices or anything").actions == ["review"]


# --- false alarms: they stop a phrase from firing, and never lower anything else ---------------------------

@pytest.mark.parametrize("text", [
    "soaking in the tub helps", "sitz bath twice a day", "soaked diaper this morning", "shirt soaked with milk",
    "night sweats soaked my sheets", "milk is gushing everywhere",
    "I have cabin fever", "hay fever is bad",
    "baby passed out after his feed", "passed out asleep at 8", "I passed out on the couch",
    "I passed out for 3 hours",
    "seeing things differently now",
])
def test_false_alarms_match_no_rule(text):
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text", ["both feet are swollen", "both ankles swollen", "crying so hard I can't breathe",
                                  "pleure tellement que je respire pu"])
def test_false_alarms_that_are_still_yellow(text):
    result = apply_rules(text)
    assert result.tier == "yellow" and result.actions == ["review"]


@pytest.mark.parametrize("text,action", [
    ("heavy bleeding and night sweats", "emergency"),        # night sweats stop "soaking" only
    ("baby fever, he's hot", "baby_ed"),                       # "baby fever" is never excluded
    ("passed out from exhaustion", "emergency"),               # can be real fainting
    ("my left leg is swollen", "emergency"),                   # one leg stays the emergency
    ("my calf is swollen and both ankles swollen", "emergency"),
    ("I'm soaking a pad every hour", "emergency"),
])
def test_false_alarms_never_lower_anything_else(text, action):
    assert apply_rules(text, 30).actions[0] == action


def test_the_ai_only_demo_texts_still_match_no_rule():
    for text in (scenarios.LUCIA_TEXT, scenarios.CAMILLE_TEXT):
        assert apply_rules(text).hits == [], text
    assert apply_rules(scenarios.SARAH_TEXT).hits == []
    assert apply_rules(scenarios.MEI_TEXT).actions == ["review"]       # her mood phrases, as before round 7
