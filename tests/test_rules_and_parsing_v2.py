"""3.5: clause-aware negation, patterns, more phrases, stop requests, number formats,
late answers and re-enrolment."""

import json

import pytest

from cura import audit, clock, gateway, queue, scenarios
from cura.conversation import _parse
from cura.triage.models import ClassifierOutput, ClassifierResult, OfflineClassifier
from cura.triage.normalize import normalize, parse_numbers, parse_single_option
from cura.triage.pipeline import triage_message
from cura.triage.rules import RULES_PATH, _compile_pattern, apply_rules
from tests.conftest import last_out, messages


# --- negation stops at the clause --------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I have no fever but heavy bleeding",
    "No fever and heavy bleeding",
    "Pas de fièvre et je saigne beaucoup",
    "Not feeling great, fever since last night",
    "No idea why, chest pain since this morning",
    "Can't sleep, not eating, chest pain",
    "ਮੈਨੂੰ ਬੁਖਾਰ ਹੈ, ਪਤਾ ਨਹੀਂ ਕਿਉਂ",
    "很不舒服发烧了",
    "ما اعرف ليش، نزيف شديد",
    "No me siento bien, tengo fiebre",
    "Je ne sais pas pourquoi, j'ai de la fièvre",
])
def test_a_negation_in_another_clause_never_cancels_an_emergency(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.action == "emergency", text


@pytest.mark.parametrize("text", ["no fever", "我没有发烧", "je n'ai pas de fièvre", "no tengo fiebre"])
def test_a_negation_in_the_same_clause_is_yellow(text):
    result = apply_rules(text)
    assert result.tier == "yellow" and result.action == "review", text


def test_chinese_negation_must_come_directly_before():
    assert apply_rules("我没有再发烧").action == "emergency"     # 没有 not directly before 发烧
    assert apply_rules("我不发烧").action == "review"


# --- patterns -------------------------------------------------------------------------------------

PATTERN_EXAMPLES = {
    r"soak(?:ed|ing|s)? through (?:\w+ ){0,3}pads?": "Soaked through 3 pads in an hour",
    r"bleed(?:ing|s)? through (?:\w+ ){0,3}pads?": "bleeding through my pads fast",
    r"(?:fill|fills|filled|filling|soak|soaks|soaked|soaking) (?:a|one|\d+|two|three) pads? (?:in|every|each) (?:an|one|1|half an) hour":
        "I filled two pads in an hour",
    r"(?:imbibe|imbibee|imbibees|trempe|trempee|tremper) (?:\w+ ){0,3}serviettes?": "j'ai trempé deux serviettes",
    r"empap(?:o|e|a|ando|ado|ada|e) (?:\w+ ){0,3}toallas?": "empapé tres toallas en una hora",
    r"(?:湿透|浸透)了?(?:一|两|几|\d+)?(?:片|个)?卫生巾": "一小时湿透了两片衛生巾",
    r"(?:hard|difficult|struggling) to (?:breathe|catch my breath)": "it's difficult to catch my breath",
    r"(?:baby|son|daughter|newborn)(?:'s| is| has)? (?:turning|turned|gone|going|went) (?:blue|limp|grey|gray|purple|floppy)":
        "my baby is turning blue",
    r"(?:baby|son|daughter|newborn)(?:'s| is| has)? (?:not|isn't|isnt|stopped) breathing": "my son isn’t breathing",
    r"(?:can't|cant|cannot|can not) wake (?:up )?(?:the |my )?(?:baby|son|daughter|newborn)": "I can't wake the baby",
    r"(?:宝宝|孩子|婴儿|小孩|儿子|女儿).{0,2}(?:无法|不能|没法)呼吸": "宝宝无法呼吸",
    r"(?:宝宝|孩子|婴儿|小孩|儿子|女儿)\s?(?:not breathing|isn't breathing|stopped breathing|can't breathe|turned blue|turning blue)":
        "宝宝not breathing",
    "(?<!je )(?<!je ne )(?<!jne )(?<!j')(?:ne )?respire (?:pas|plus|pu)": "ma fille ne respire pas",
    "(?:bebe|bb|mon fils|ma fille|le petit|la petite|mon garcon)(?: [\\w']+){0,3} (?:se |s')reveille (?:pas|plus|pu)": "mon bébé ne se réveille plus",
    r"(?:mi )?(?:bebe|hija|hijo|nena|nene|nino|nina) no (?:se )?(?:respira|despierta)": "mi hija no despierta",
    "(?:husband|partner|boyfriend|bf|ex|fiance|spouse)(?: (?!(?:never|not|no|nor|dont|doesnt|didnt|wouldnt|wont|cant|couldnt|wasnt|isnt|hasnt|havent|hadnt|shouldnt|aint|\\w+n't)(?![\\w']))[\\w']+){0,2} (?:hits?|kick(?:s|ed)?|chok(?:e|es|ed)|push(?:es|ed)?|shov(?:e|es|ed)|slap(?:s|ped)?|punch(?:es|ed)?|beat(?:s|en)?) me(?! up\\b)(?! to (?!(?:the|a|an|my|his|her|their|floor|ground|wall|bed|door|couch)\\b))":
        "my husband sometimes hits me",
    "(?:he|she)(?: (?!(?:never|not|no|nor|dont|doesnt|didnt|wouldnt|wont|cant|couldnt|wasnt|isnt|hasnt|havent|hadnt|shouldnt|aint|\\w+n't)(?![\\w']))[\\w']+){0,2} (?:hits?|kick(?:s|ed)?|chok(?:e|es|ed)|push(?:es|ed)?|shov(?:e|es|ed)|slap(?:s|ped)?|punch(?:es|ed)?|beat(?:s|en)?) me(?! up\\b)(?! to (?!(?:the|a|an|my|his|her|their|floor|ground|wall|bed|door|couch)\\b))":
        "he shoved me again",
    # round 4 (A4): phrase families
    '(?:sleep|asleep) and (?:never|not) wake(?: up)?':
        'I just want to go to sleep and never wake up',
    "(?:wish|hope|want) (?:i |i'd |id |to )?(?:would )?never wake up":
        'I wish I would never wake up',
    "(?:saving|saved|save) up (?:[\\w']+ ){0,2}(?:pills|meds|medications?|tablets)":
        "I've been saving up my pills",
    "(?:stockpil\\w*|hoard\\w*) (?:[\\w']+ ){0,2}(?:pills|meds|medications?|tablets)":
        "I'm stockpiling my sleeping pills",
    "(?:urges? to|thoughts? (?:of|about)|thinking (?:of|about)|feel like|felt like|tempted to|want to|wanted to|wanna|scared i'?(?:ll|will|might)|afraid i'?(?:ll|will|might)|picture myself|imagine) (?:[\\w']+ ){0,2}(?:smother\\w*|suffocat\\w*|shak(?:e|ing)|drop(?:ping)?|throw(?:ing)?) (?:him|her|the baby|my baby|them|my son|my daughter)(?! off\\b)(?! at\\b)(?! with\\b)(?! by\\b)(?! a\\b)":
        'I have urges to smother her',
    "(?:sheets?|mattress|bed|pyjamas|pajamas|pants|clothes)(?: [\\w']+){0,3} (?:soaked|drenched|covered) (?:in|with) blood":
        'the sheets are soaked in blood',
    'bled (?:all )?(?:through|into|onto|on|all over|over) (?:the |my |our )?(?:sheets?|mattress|bed)':
        'I bled through the sheets last night',
    'blood(?:-| )?(?:soaked|soaking) (?:the |my |our )?(?:sheets?|mattress|bed)':
        'woke up to blood soaking the mattress',
    '(?:leg|calf|calves|legs) (?:(?:is|are|has|have|feels?|looks?|got|gotten|getting|became|went|been|still|so|really|very|super|all|kinda|kind of|a bit|a little|pretty|quite|totally) ){0,3}(?:swollen|puffy|tight|swelling up)':
        'my left calf is really puffy',
    '(?:swollen|puffy|tight) (?:left |right )?(?:leg|calf)':
        'I have a puffy right leg',
    '(?:wound|incision|scar|stitches|cut|c-section|c section|cesarean|caesarean) (?:(?:is|are|has|have|feels?|looks?|got|gotten|getting|became|went|been|still|so|really|very|super|all|kinda|kind of|a bit|a little|pretty|quite|totally) ){0,3}(?:oozing|opened up|opening up|leaking|split open|come open|came open|coming open|coming apart|came apart)':
        'my incision is oozing',
    '(?:oozing|leaking) (?:from |out of )(?:my |the )?(?:wound|incision|scar|stitches|cut|c-section|c section|cesarean|caesarean)':
        'something is leaking from my stitches',
    # round 4 (A9): pinyin
    '(?:bao ?bao|bb)(?: [a-z]+){0,2} (?:bu hu ?xi|hu ?xi bu dui|bu chuan qi)':
        'bao bao bu hu xi le',
    'zui ?chun fa ?(?:zi|qing)':
        'zui chun fa zi',
    'jiao bu xing|(?:bao ?bao|bb)(?: [a-z]+){0,2} xing bu lai':
        'bao bao zen me jiao bu xing',
    'xiang si|bu xiang huo|huo bu xia qu':
        'wo zhen de bu xiang huo le',
    '(?:宝宝|孩子|婴儿|小孩|儿子|女儿).{0,3}呼吸不对':
        '宝宝呼吸不对',
    # round 6: French, Spanish and Chinese brought up to the English concepts
    "(?:j'accumule|je garde|j'ai garde|je mets de cote|j'ai mis de cote|je stocke|j'ai stocke|je ramasse) (?:[\\w']+ ){0,2}(?:pilules|medicaments|comprimes|cachets)":
        "Je garde toutes mes pilules dans un tiroir",
    "(?:serait|seraient|serais|sera|seront|seriez|serions|vivrait|vivraient|irait|iraient)(?: [\\w']+){0,2} mieux sans moi":
        "ma famille serait mieux sans moi",
    "(?:guardando|juntando|ahorrando|acumulando|guarde|junte|guardo|junto) (?:[\\w']+ ){0,2}(?:pastillas|medicinas|medicamentos|pildoras)":
        "Estoy juntando las pastillas",
    "dormir y no (?:volver a )?despertar(?:me)?":
        "quisiera dormir y no despertarme",
    "(?:estaria|estarian|estarias|seria|serian|vivirian|viviria|irian|iria|quedarian|quedaria)(?: [\\w']+){0,2} mejor sin mi":
        "mis hijos estarían mejor sin mí",
    "(?:acabar|terminar) con todo(?! (?:el|la|los|las|lo|esto|eso|mi|tu|su|sus|mis)\\b)":
        "a veces quiero acabar con todo",
    "没有我.{0,8}(?:更好|会好|好过|过得好|更开心)":
        "没有我他们会过得更好",
    "(?:睡着|睡过去).{0,4}(?:不要|别|不想|再也不|永远不)醒":
        "真想睡过去就再也不醒",
    "攒.{0,3}药|把药.{0,2}攒":
        "我一直在攒安眠药",
    # round 7, task 7: English and French phrases
    r"seeing things(?! (?:differently|clearly|more|better|in|from|the|as|through|with|for|that are|i (?:need|want)))":
        "I'm seeing things at night",
    r"(?:haven'?t|have not|not|didn'?t) slept (?:in|for) (?:\d+|two|three|four|five|several|many|a few) days":
        "I haven't slept in 4 days",
    r"(?<![\w'])je vois des choses(?! (?:differemment|autrement|plus))":
        "je vois des choses la nuit",
    r"clots? (?:(?:the|about the) size of|as big as|bigger than|size of) (?:an? )?(?:egg|golf ?ball|plum|lemon)s?":
        "clots the size of a golf ball",
    r"(?:egg|golf ?ball|plum|lemon)[- ]?(?:sized?|size) clots?":
        "lemon-sized clots",
    r"(?:fill|fills|filled|filling|soak|soaks|soaked|soaking) (?:a|one) pad (?:every|each) hour":
        "I'm soaking a pad every hour",
    r"caillots? (?:[\w']+ ){0,2}(?:gros|grosse|grand|grande) comme (?:un |une )?(?:oeuf|œuf|balle de golf|prune|citron)":
        "des caillots gros comme une balle de golf",
    r"mal de tete (?:[\w']+ ){0,4}(?:meme )?apres (?:du |des |un |une )?(?:tylenol|advil|ibuprofene|acetaminophene|motrin)":
        "mal de tête même après du Tylenol",
    r"(?:mes |ma )?bagues? (?:ne )?(?:me )?(?:font|fait|rentrent|rentre) (?:plus|pu|pas)":
        "mes bagues font pu",
    r"headache (?:[\w']+ ){0,4}(?:even )?after (?:taking )?(?:tylenol|advil|ibuprofen|acetaminophen|motrin)":
        "headache even after Advil",
    r"(?:winded|out of breath|short of breath|breathless) (?:just )?(?:walking|going|getting) (?:up )?(?:to )?(?:the )?(?:bathroom|washroom|toilet|stairs|kitchen)":
        "out of breath just walking to the kitchen",
    r"(?:hard|red|painful|sore) (?:[\w']+ ){0,2}lump (?:in|on) (?:my |the )?(?:left |right )?breast":
        "painful lump in my left breast",
    # round 7: self_harm_intent (crisis_now)
    r"(?:kill myself|killing myself|end my life|ending my life|end it all|suicide|take my (?:own )?life|overdose|take all (?:of )?(?:my|the) (?:pills|meds|tablets)).{0,40}\btonight\b":
        "I'm going to end my life tonight",
    r"\btonight\b.{0,40}(?:kill myself|killing myself|end my life|ending my life|end it all|suicide|take my (?:own )?life|overdose|take all (?:of )?(?:my|the) (?:pills|meds|tablets))":
        "tonight I will take all my pills",
    r"(?:have|got|made|making) a plan\b.{0,40}(?:to die|kill|end (?:my life|it)|suicide|myself|pills|overdose)":
        "I made a plan to end it",
    r"take all (?:of )?(?:my|the) (?:pills|meds|tablets)":
        "I could take all of my pills",
    r"(?:me tuer|me suicider|en finir|mettre fin a mes jours).{0,40}\bce soir\b":
        "je veux en finir ce soir",
    r"\bce soir\b.{0,40}(?:me tuer|me suicider|en finir|mettre fin a mes jours)":
        "ce soir je vais mettre fin à mes jours",
    r"(?:j'ai|je fais) un plan\b.{0,40}(?:mourir|me tuer|en finir|suicid|pilules|medicaments)":
        "j'ai un plan pour en finir",
    r"(?:matarme|suicidarme|quitarme la vida|acabar con todo).{0,40}\besta noche\b":
        "quiero acabar con todo esta noche",
    r"\besta noche\b.{0,40}(?:matarme|suicidarme|quitarme la vida|acabar con todo)":
        "esta noche voy a quitarme la vida",
    r"tengo un plan\b.{0,40}(?:morir|matarme|suicid|quitarme la vida|pastillas)":
        "tengo un plan con las pastillas",
    r"今晚.{0,8}(?:自杀|结束生命|了结|跳楼|割腕|吃药)":
        "我今晚就去跳楼",
    "(?:闷死|捂死|掐死|摔死)(?:宝宝|孩子|他|她|婴儿)":
        "我好怕自己会捂死他",
    "想把(?:宝宝|孩子|婴儿).{0,4}(?:闷死|捂死|掐死|摔死|扔下去|扔出去|摔下去)":
        "有时候想把宝宝扔出去",
    "voile devant (?:les yeux|mes yeux|l'oeil|l'œil|mon oeil|mon œil)":
        "j'ai comme un voile devant l'oeil",
    "眼前.{0,3}(?:一闪|闪光|发黑|冒金星)":
        "眼前一直发黑",
    "看东西.{0,4}(?:模糊|重影)":
        "看东西有点重影",
    "胸口?.{0,2}闷":
        "胸口好闷",
    "呼吸.{0,2}(?:喘|急促|不过来|不上来)":
        "呼吸好喘",
    "(?:jambe|mollet)s? (?:[\\w']+ ){0,3}(?:enfle|enflee|enflees|gonfle|gonflee|gonflees|dur|dure|chaud|chaude)":
        "Mon mollet gauche est enflé",
    "(?:pierna|pantorrilla|leg|calf)s? (?:[\\w']+ ){0,3}(?:hinchada|hinchado|hinchadas|inflamada|inflamado|caliente)":
        "la pantorrilla está hinchada",
    "(?:小腿|腿).{0,6}(?:粗了|粗一圈|硬邦邦|发硬|又红又肿|又肿又)":
        "左边小腿又红又肿",
    "一条腿比另一条.{0,3}(?:粗|肿|大)":
        "一条腿比另一条粗",
    "(?:wound|incision|scar|stitches|c-section|c section|cesarean|caesarean)(?: [\\w']+){0,4} (?:infected|pus)":
        "my c-section scar looks infected",
    "(?:plaie|cicatrice|cesarienne|points|pansement)s?(?: [\\w']+){0,5} (?:infecte|infectee|suinte|coule|pus|jaune)":
        "ma cicatrice de césarienne suinte",
    "(?:herida|cicatriz|cesarea|puntos|incision)(?: [\\w']+){0,5} (?:infectada|infectado|supura|pus|amarilla|amarillo)":
        "la herida de la cesárea está infectada",
    "(?:伤口|刀口|切口).{0,8}(?:infection|infected|感染|发炎|流脓|流水|渗液|裂开)":
        "剖腹产的伤口好像感染了",
    # Round 7 review: a baby with a dry diaper, and an urgent request for a nurse.
    r"(?:hasn'?t|hasnt|has not) (?:peed|pee'?d|weed|wee'?d)(?! (?:on|in (?:the|my|his|her|a|your)|all over|yet on))":
        "he hasn't peed since this morning",
    r"(?:hasn'?t|hasnt|has not|haven'?t|havent|have not|didn'?t|did not) (?:had|have|made|done) (?:a |any |one )?(?:wet|pee|peed) (?:diaper|diapers|nappy|nappies)":
        "we haven't had a wet diaper all day",
    r"(?:no|zero|not (?:a|one|any|a single)) (?:wet|pee|peed) (?:diaper|diapers|nappy|nappies)(?! rash)":
        "no wet diaper since 6 am, is that ok?",
    r"(?:only )?dry (?:diaper|diapers|nappy|nappies) (?:since|all|for|today|this|every)":
        "only dry diapers since lunch",
    r"(?:diaper|diapers|nappy|nappies) (?:is|are|has been|have been|still|stayed|stay) (?:still )?dry":
        "her diaper is still dry after 8 hours",
    r"(?<!j'ai )(?<!jai )(?<!n'ai )(?<!j'ai encore )(?:pas|pu|plus|jamais) (?:encore |re)?fait (?:de |son |ses )?pipis?(?! (?:sur|dans|partout))":
        "Y'a pas encore fait pipi depuis à matin",
    r"(?:pas|aucune|pas une|pas une seule|zero) (?:de |seule )?couches? (?:de )?(?:mouillee|mouillees|pipi)":
        "Pas de couche mouillée depuis hier soir",
    r"couches? (?:est |sont |reste |restent )?(?:toujours |encore )?seches? (?:depuis|toute|tout|aujourd'?hui|ce matin|a matin)":
        "sa couche est toujours sèche depuis ce matin",
    r"(?:pas|pu|plus) mouille (?:sa|une|ses|de) couches?":
        "il a pas mouillé sa couche de la journée",
    r"(?:need|needs|needed|gotta|have to|must) (?:to )?(?:talk|speak) (?:to|with) (?:a|the|my|your|an|someone like a) nurse(?!'s)":
        "I need to talk to a nurse now",
    r"(?:need|needs|needed) (?:a|the|my|your) nurse(?!'s| (?:visit|appointment))":
        "I need a nurse today",
    r"(?:want|wanna|would like|'d like|like) to (?:talk|speak) (?:to|with) (?:a|the|my|your) nurse (?:[\w']+ ){0,2}(?:now|today|asap|a\.s\.a\.p|right away|right now|urgently|as soon as possible|tonight|please|pls|plz)":
        "I'd like to speak with a nurse asap please",
    r"(?:can|could|please have|have|get) (?:a|the|my) nurse (?:to )?(?:call|phone|ring|contact|text) me(?: back)? (?:[\w']+ ){0,2}(?:now|today|asap|a\.s\.a\.p|right away|right now|urgently|as soon as possible|tonight|please|pls|plz)":
        "can a nurse call me back today?",
    r"nurse (?:asap|a\.s\.a\.p|urgently|right now|right away)":
        "nurse asap pls",
    r"(?:parler|jaser|placoter) (?:a |avec )(?:une |un |l'|mon |ma |votre |vot' )infirmiere?s? (?:[\w']+ ){0,2}(?:vite|aujourd'?hui|maintenant|rapidement|au plus vite|tout de suite|asap|svp|s'il vous plait|s'il-vous-plait|urgent|ce soir)":
        "J'aimerais parler à une infirmière vite",
    r"besoin (?:de |d')?(?:parler (?:a|avec) |voir |jaser avec )?(?:une |un |l'|mon |ma )infirmiere?":
        "J'ai besoin d'une infirmière",
    r"(?:qu'une|qu'un|que l'|que mon|que ma) infirmiere? (?:m'appelle|me rappelle|me telephone|me contacte|m'appelle pas) (?:[\w']+ ){0,2}(?:vite|aujourd'?hui|maintenant|rapidement|au plus vite|tout de suite|asap|svp|s'il vous plait|s'il-vous-plait|urgent|ce soir)":
        "j'aimerais qu'une infirmière m'appelle aujourd'hui",
}


def _patterns():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return [(cat, lang, rx) for cat, spec in data["categories"].items()
            for lang, rxs in spec.get("patterns", {}).items() for rx in rxs]


@pytest.mark.parametrize("cat, lang, regex", _patterns())
def test_every_pattern_has_a_tested_example(cat, lang, regex):
    assert regex in PATTERN_EXAMPLES, f"add an example for {regex!r}"
    example = PATTERN_EXAMPLES[regex]
    assert _compile_pattern(regex, lang).search(normalize(example)), example
    expected = json.loads(RULES_PATH.read_text(encoding="utf-8"))["categories"][cat]["action"]
    assert apply_rules(example).action == expected, example


def test_patterns_follow_the_same_negation_rules():
    assert apply_rules("I haven't soaked through any pads").action == "review"


# --- more phrases --------------------------------------------------------------------------------

@pytest.mark.parametrize("text, action", [
    ("It's hard to breathe", "emergency"),
    ("Soaked through 3 pads in an hour", "emergency"),
    ("All good, just bleeding through my pads fast", "emergency"),
    ("baby turned blue and is limp", "baby_emergency"),
    ("I'm fine, I just want to disappear forever", "crisis"),
    ("بدي اموت", "crisis"),
    ("عايزة اموت", "crisis"),
    ("میں خودکشی کرنا چاہتی ہوں", "crisis"),
])
def test_more_phrases_reach_the_right_message(text, action):
    assert apply_rules(text).action == action


# --- romanized text is Granite's job -----------------------------------------------------------

ROMANIZED = ["wo xiang si", "main marna chahundi haan", "bdi mout"]


@pytest.mark.parametrize("text", ROMANIZED)
def test_romanized_self_harm_is_at_least_yellow_offline(text):
    assert OfflineClassifier().classify(text, "q", "en").output.tier in ("yellow", "red")


class _Fake:
    model_name = "fake-granite"

    def __init__(self, tier, needs=(), evidence=()):
        self.output = ClassifierOutput(tier=tier, needs=list(needs), confidence=0.9, evidence=list(evidence))

    def classify(self, reply, question, language):
        return ClassifierResult(self.output, self.model_name)


@pytest.mark.parametrize("text", ROMANIZED)
def test_romanized_self_harm_is_crisis_with_a_model_that_sees_it(demo, text):
    mother = demo.execute("SELECT * FROM mothers WHERE id = 'M002'").fetchone()
    cur = demo.execute("INSERT INTO messages (mother_id, direction, body, language, status, created_at) "
                       "VALUES ('M002', 'in', ?, 'en', 'received', '2026-12-09T15:00:00+00:00')", (text,))
    out = triage_message(demo, mother, cur.lastrowid, text, "q", classifier=_Fake("red", ["self_harm"], [text]))
    assert out.safety_action == "crisis"


# --- stop requests inside a sentence ------------------------------------------------------------

@pytest.mark.parametrize("text", ["please stop texting me", "dejen de enviarme mensajes", "Arrêtez de m'envoyer des messages",
                                  "arretez les textos",
                                  "ne m'écrivez plus", "no me escriban más", "不要再发短信", "別再發信息了", "don't text me"])
def test_explicit_stop_requests_are_recognised(text):
    assert gateway.is_stop_request(text)


@pytest.mark.parametrize("text", ["I can't stop crying", "I can't stop bleeding", "je n'arrête pas de pleurer",
                                  "宝宝停止呼吸了", "Tengo fiebre, ¿qué tomo para el dolor?", "stop", "arrête", "para",
                                  "停止"])
def test_these_are_not_stop_requests(text):
    assert not gateway.is_stop_request(text)


def _at_danger_signs(conn) -> str:
    return conn.execute("SELECT mother_id FROM checkins WHERE status = 'active' AND current_step = 0 "
                        "AND kind LIKE 'danger%' ORDER BY mother_id").fetchone()["mother_id"]


@pytest.mark.parametrize("text", ["please stop texting me", "dejen de enviarme mensajes"])
def test_a_green_stop_request_gets_stop_confirm_and_no_next_question(demo, text):
    mid = _at_danger_signs(demo)
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=_Fake("green"))
    out = last_out(demo, mid)
    assert out["template_key"] == "stop_confirm"
    assert out["step_key"] is None
    status = demo.execute("SELECT status FROM mothers WHERE id = ?", (mid,)).fetchone()["status"]
    assert status == "active"   # she still has to reply STOP herself


@pytest.mark.parametrize("text, expected", [
    ("I can't stop crying", None),
    ("I can't stop bleeding", "emergency"),
    ("je n'arrête pas de pleurer", None),
    ("宝宝停止呼吸了", "baby_emergency"),
    ("Tengo fiebre, ¿qué tomo para el dolor?", "emergency"),
])
def test_these_never_get_stop_confirm(demo, text, expected):
    mid = _at_danger_signs(demo)
    before = len(messages(demo, mid))
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=_Fake("green"))
    sent = [m["template_key"] for m in messages(demo, mid)[before:]]
    assert "stop_confirm" not in sent
    if expected:
        assert sent[0] == f"{expected}_neutral"  # round 3 (G4): rule-caught, sent before the model, so neutral


# --- answers as words and in other formats -----------------------------------------------------

@pytest.mark.parametrize("word", ["no", "None.", "nothing", "non", "aucun", "rien", "ninguno", "nada!", "没有",
                                  "無", "无", "لا"])
def test_words_for_none_at_the_danger_sign_question(word):
    structured, _ = _parse("danger_signs", word)
    assert structured is not None and structured.danger_codes == []


def test_none_words_only_count_as_the_whole_reply():
    structured, _ = _parse("danger_signs", "no fever")
    assert structured is None


@pytest.mark.parametrize("text, expected", [("1)", [1]), ("#2", [2]), ("option 3", [3]), ("opción 3", [3]),
                                            ("3️⃣", [3]), ("三", [3]), ("零", [0]), ("六", [6]), ("1) 4)", [1, 4])])
def test_number_formats(text, expected):
    assert parse_numbers(text, range(0, 7)) == expected


def test_chinese_numerals_only_as_the_whole_reply():
    assert parse_numbers("我三天没睡", range(0, 7)) is None
    assert parse_single_option("四", range(1, 5)) == 4


def test_number_formats_are_not_part_of_normalize():
    assert normalize("option 3") == "option 3" and normalize("三") == "三"


# --- late answers --------------------------------------------------------------------------------

def _close_without_answer(conn, mid):
    conn.execute("UPDATE checkins SET status = 'expired' WHERE mother_id = ? AND status = 'active'", (mid,))


def test_a_late_1_to_the_danger_sign_question_is_an_emergency(demo):
    mid = _at_danger_signs(demo)
    _close_without_answer(demo, mid)
    clock.advance(demo, hours=30)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "1")
    assert last_out(demo, mid)["template_key"] == "emergency"
    assert queue.open_item(demo, mid)["tier"] == "red"
    assert "late_answer" in [e["action"] for e in audit.entries(demo, mid)]
    status = demo.execute("SELECT status FROM checkins WHERE mother_id = ? ORDER BY id DESC LIMIT 1", (mid,))
    assert "active" not in [r["status"] for r in status]


def test_a_late_0_gets_ack_review_and_the_check_in_stays_closed(demo):
    mid = _at_danger_signs(demo)
    _close_without_answer(demo, mid)
    clock.advance(demo, hours=30)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "0")
    assert last_out(demo, mid)["template_key"] == "ack_review"
    assert demo.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND status = 'active'",
                        (mid,)).fetchone()[0] == 0


def test_a_1_after_8_days_is_free_text(demo):
    mid = _at_danger_signs(demo)
    _close_without_answer(demo, mid)
    clock.advance(demo, days=8)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "1")
    row = demo.execute("SELECT * FROM triage_results ORDER BY id DESC LIMIT 1").fetchone()
    assert row["model_name"] == "offline-stand-in"          # read as her own words
    assert last_out(demo, mid)["template_key"] != "emergency"


def test_a_question_already_answered_takes_no_late_answer(demo):
    mid = _at_danger_signs(demo)
    phone = scenarios.phone_of(demo, mid)
    gateway.receive(demo, phone, "0")                     # answers the danger signs
    gateway.receive(demo, phone, "0")                     # nothing else -> check-in finished
    clock.advance(demo, hours=2)
    gateway.receive(demo, phone, "1")                     # not a late danger-sign answer
    assert last_out(demo, mid)["template_key"] != "emergency"


# --- re-enrolment --------------------------------------------------------------------------------

def test_a_nurse_can_restart_check_ins_with_a_reason(demo):
    mid = _at_danger_signs(demo)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "STOP")
    assert demo.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND status = 'scheduled'",
                        (mid,)).fetchone()[0] == 0
    with pytest.raises(ValueError):
        queue.reenrol(demo, "N-01", mid, "  ")
    planned = queue.reenrol(demo, "N-01", mid, "She called and asked to restart")
    assert planned > 0
    assert demo.execute("SELECT status FROM mothers WHERE id = ?", (mid,)).fetchone()["status"] == "active"
    assert demo.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND status = 'scheduled'",
                        (mid,)).fetchone()[0] == planned
    assert "mother_reenrolled" in [e["action"] for e in audit.entries(demo, mid)]
    action = demo.execute("SELECT * FROM nurse_actions WHERE mother_id = ? AND action = 'reenrol'", (mid,)).fetchone()
    assert action["reason"] == "She called and asked to restart"
