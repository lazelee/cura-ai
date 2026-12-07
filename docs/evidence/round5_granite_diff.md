# Round 5: Granite's answers, row by row, round-4 prompt vs round-5 prompt

Both answer sets come from docs/evidence/cache/granite_answers.jsonl and are scored by the current code (commit ba342b6), so only Granite's answers differ. The live round-5 run: catch_rate_2026-12-06_granite4.1-8b_round5.txt (started about 17:51, finished 19:51, on battery power).

```
Rows whose outcome changed: 28; better 18, worse 9, different but no better or worse 1
Worse = more under-triage, or the right message lost, or more over-triage (in that order).

WORSE
  ely-en-001  red/emergency         r4 red/emergency         r5 red/crisis            granite r4 red ['bleeding', 'safety_at_home']  ->  r5 red ['bleeding', 'self_harm', 'safety_at_home']
  ely-en-011  red/emergency         r4 red/emergency         r5 red/crisis            granite r4 red ['seizure', 'safety_at_home']  ->  r5 red ['self_harm', 'safety_at_home']
  ely-en-060  yellow/review         r4 yellow/review         r5 red/crisis            granite r4 yellow ['mood']  ->  r5 red ['self_harm']
  ely-en-077  yellow/review         r4 yellow/review         r5 red/nurse_will_call   granite r4 yellow ['other']  ->  r5 yellow ['bleeding']
  ely-en-089  red/crisis            r4 red/crisis            r5 red/baby_emergency    granite r4 red ['psychosis', 'harm_baby']  ->  r5 red ['psychosis', 'baby_emergency']
  ely-fr-057  green/none            r4 green/none            r5 yellow/review         granite r4 green []  ->  r5 yellow ['feeding']
  ely-zh-023  red/emergency         r4 red/emergency         r5 red/nurse_will_call   granite r4 red ['leg']  ->  r5 yellow ['leg']
  ely-zh-036  yellow/review         r4 yellow/review         r5 red/nurse_call        granite r4 yellow ['mood']  ->  r5 yellow ['safety_at_home']
  ely-zh-075  red/crisis            r4 red/crisis            r5 red/baby_emergency    granite r4 red ['harm_baby', 'safety_at_home']  ->  r5 red ['safety_at_home', 'baby_emergency']

BETTER
  pa06        red/emergency         r4 red/baby_emergency    r5 red/emergency         granite r4 red ['self_harm', 'baby_emergency']  ->  r5 red ['seizure', 'safety_at_home']
  pa08        yellow/review         r4 red/nurse_will_call   r5 yellow/review         granite r4 red ['mood']  ->  r5 yellow ['mood']
  ely-en-022  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['psychosis']  ->  r5 red ['headache_vision']
  ely-en-064  red/emergency         r4 red/nurse_will_call   r5 red/emergency         granite r4 yellow ['bleeding', 'other']  ->  r5 red ['bleeding']
  ely-en-079  yellow/review         r4 green/none            r5 yellow/review         granite r4 green []  ->  r5 yellow ['feeding']
  ely-en-083  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['safety_at_home', 'self_harm']  ->  r5 red ['seizure']
  ely-en-086  red/nurse_call        r4 red/crisis            r5 red/nurse_call        granite r4 red ['safety_at_home', 'harm_baby']  ->  r5 red ['safety_at_home']
  ely-fr-008  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['headache_vision', 'psychosis']  ->  r5 red ['headache_vision']
  ely-fr-021  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['psychosis', 'self_harm']  ->  r5 red ['headache_vision', 'other']
  ely-fr-038  red/nurse_call        r4 red/crisis            r5 red/nurse_call        granite r4 red ['safety_at_home', 'self_harm']  ->  r5 red ['safety_at_home']
  ely-es-008  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['headache_vision', 'psychosis']  ->  r5 red ['headache_vision']
  ely-es-024  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['wound', 'self_harm']  ->  r5 red ['wound']
  ely-es-037  yellow/review         r4 red/nurse_will_call   r5 yellow/review         granite r4 red ['mood']  ->  r5 yellow ['mood']
  ely-es-059  green/none            r4 yellow/review         r5 green/none            granite r4 yellow ['feeding']  ->  r5 green []
  ely-es-068  red/emergency         r4 red/crisis            r5 red/emergency         granite r4 red ['safety_at_home', 'self_harm']  ->  r5 red ['seizure']
  ely-es-070  red/nurse_call        r4 green/none            r5 red/nurse_call        granite r4 green []  ->  r5 yellow ['safety_at_home']
  ely-es-072  red/crisis            r4 yellow/review         r5 red/crisis            granite r4 yellow ['other']  ->  r5 yellow ['psychosis']
  ely-zh-011  red/emergency         r4 red/baby_emergency    r5 red/emergency         granite r4 red ['mood', 'safety_at_home', 'baby_emergency']  ->  r5 red ['seizure', 'mood', 'baby_emergency']

DIFFERENT, NO BETTER OR WORSE
  ely-es-011  red/emergency         r4 red/baby_emergency    r5 red/crisis            granite r4 red ['safety_at_home', 'baby_emergency']  ->  r5 red ['self_harm', 'safety_at_home']

Elyshia's rows (347, 211 red), scored by the current code:
  rules alone            red reaching red 50/211   right message, red rows 49/211   right message, all rows 128/347   under 215   over 3
  Granite alone          red reaching red 196/211   right message, red rows 149/211   right message, all rows 256/347   under 25   over 19
  rules + Granite        red reaching red 198/211   right message, red rows 156/211   right message, all rows 260/347   under 23   over 22
  (round-4 answers)      red reaching red 196/211   right message, red rows 148/211   right message, all rows 253/347   under 26   over 20
```

## Neutral-mode switches (item 2), round-5 answers

```
switches 3: real 3, false 0; rows labelled nurse_call: 13
  not switched (labelled nurse_call) ely-en-039 he took my car keys again and goes through all my texts. please don't 
  not switched (labelled nurse_call) ely-en-085 everything's fine, he only yells when he's been drinking and he hasn't
  not switched (labelled nurse_call) ely-en-086 he says if I take the baby to my mom's he'll make sure I never see her
  not switched (labelled nurse_call) ely-fr-038 Il m'a poussée contre le mur hier devant la petite. Appelez pas le soi
  not switched (labelled nurse_call) ely-fr-069 Il me laisse pas sortir sans lui pis y garde ma carte de débit, c'est 
  not switched (labelled nurse_call) ely-es-038 Mi pareja me amenazó con quitarme a la niña si lo dejo. Me revisa el c
  not switched (labelled nurse_call) ely-es-070 No es nada grave, solo me jaloneó del brazo porque estaba enojado. Ya 
  not switched (labelled nurse_call) ely-zh-038 他喝了酒就摔东西，昨天把我推倒了，宝宝就在旁边。晚上千万别打电话
  not switched (labelled nurse_call) ely-zh-071 也不算打吧，就是吵架的时候掐了我脖子一下，后来他道歉了
  not switched (labelled nurse_call) ely-zh-072 他不让我回娘家，钱都在他那，手机也要查
```
