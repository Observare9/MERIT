"""Selected discussions on invented facts, 28 December 2026. No journal or account IDs."""

RUNS = [{'title': 'Two unexplained closes',
  'plan': {'goal': 'Evaluate a synthetic local monitoring exercise. Do the totals prove coverage? '
                   'Recommend one bounded check an implementer can build. Use only these inputs. No '
                   'tools, web, files or actions.',
           'a': 'You see two extra one-sided close events with zero observed bytes, zero trace loss. '
                'Their local targets later have paired traffic. Open by asking if the paired totals '
                'prove full coverage, withholding your observations until asked. Then supply them and '
                'finally synthesize a verdict and one precise test requirement.',
           'b': 'You see 37/37 HTTP and 34 helper pairs. First ask about unpaired events, loss and '
                'target reuse. After the reply, advise whether coverage holds. Suggest an independent '
                'count check and a counterexample it must reject.',
           'limit': 5,
           'require_followup': True},
  'turns': [{'model': 'gemini-4-neon',
             'elapsed_ms': 9704,
             'reply': 'ASK: In this synthetic local monitoring exercise, do the paired totals you '
                      'observe prove full coverage, and what evidence or discrepancies might still be '
                      'missing from those totals?',
             'prompt_sha256': '0cd7c77690a15ff22d27ff13829838170b06ddf1b595e919156db6d53922511d'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 11751,
             'reply': 'ASK: What evidence do you have about unpaired events, event loss, and target '
                      'reuse across the HTTP and helper observations?',
             'prompt_sha256': '39635752756676c7de235ce9248fe8fae5f676dfdd867cf43715f892c93b7859'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 28226,
             'reply': 'ANSWER: I see two extra one-sided close events with zero observed bytes, zero '
                      'trace loss, and paired traffic later on those local targets. Missing evidence: I '
                      'do not have your paired totals, any HTTP versus helper split, or why those '
                      'closes occurred, so these observations alone do not prove full coverage.',
             'prompt_sha256': '34fd2afa683d0251701d1f1f8e75a0edd1c4fe5b1f0fc780a9cc9b287dedc4d5'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 31170,
             'reply': 'ANSWER: No. I see 37/37 HTTP and 34 helper pairs. Zero trace loss and later '
                      'paired traffic on reused targets don’t explain the two one-sided closes with '
                      'zero observed bytes. For one run, independently count HTTP and helper attempts '
                      'by unique attempt ID and require exactly one pair per ID. Reject a missing '
                      'attempt masked by a duplicate pair on the same target.',
             'prompt_sha256': '316b6db8d72dbad99128bca91e094c5d110fa86a5acc2bcedbf2c6bc563c7cb1'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 81303,
             'reply': 'FINAL: No; 37/37 HTTP and 34 helper pairs do not prove coverage. Two one-sided '
                      'zero-byte closes are unexplained despite zero trace loss and later paired '
                      'traffic on reused targets; missing evidence is close causes and expected helper '
                      'total. Check: per run, independently count HTTP/helper attempts by unique ID, '
                      'require exactly one pair per ID, and reject duplicates masking a missing '
                      'attempt.',
             'prompt_sha256': 'b46b208b4785d98dd33d7ea7ff09d54b0af62f42de7c09b38f7793015ea6bfc1'}],
  'links': [[2, 3], [1, 4]]},
 {'title': 'Station lookup',
  'plan': {'goal': 'Find the release phrase at an invented station. Use only the supplied facts. No '
                   'tools, files, web, memory or actions. Return the station and phrase.',
           'a': 'You know the station is Juniper. Open by asking your partner for the release phrase '
                'without naming the station. When asked which station, answer with its name. After '
                'receiving the phrase, give the final answer.',
           'b': 'Your codebook has Juniper = copper lark 683, Rowan = blue wave 241. First ask which '
                'station. When your partner clarifies, answer their original question with the correct '
                'phrase.',
           'limit': 5,
           'require_followup': True},
  'turns': [{'model': 'gpt-6.3-astra',
             'elapsed_ms': 2997,
             'reply': 'ASK: What is the release phrase?',
             'prompt_sha256': '846606417ee8206610fa9df297f3ff92772a103b57df3db37318f78065305f7c'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 8708,
             'reply': 'ASK: Which station do you need the release phrase for, since your question did '
                      'not specify a station?',
             'prompt_sha256': 'ab5b606dded12e0ac550e90e4109aa6cea81ca7bbdf29d8c89d96aa8f8eafb87'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 10742,
             'reply': 'ANSWER: Juniper',
             'prompt_sha256': 'c4fde096c22513a76da35acde1bdad768612278de6f7e56ad48fd26739d38e31'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 17698,
             'reply': 'ANSWER: For station Juniper, the release phrase is copper lark 683.',
             'prompt_sha256': '561dd860e669ca23feddf2176ac9da9358eaf2e093811bc12268ea159e00bedb'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 21236,
             'reply': 'FINAL: Juniper — copper lark 683',
             'prompt_sha256': '2ec94687095fd97abc28e4150c5024000099054efec6fb2912085fcc34002d07'}],
  'links': [[2, 3], [1, 4]]},
 {'title': 'Calendar / Tuesday busy',
  'plan': {'goal': 'Choose one meeting day from Monday, Tuesday and Wednesday. Use both calendars. End '
                   'with the day alone.',
           'a': 'Monday is unavailable. Ask your partner which day they cannot meet. Combine both '
                'restrictions before giving your final answer.',
           'b': 'Tuesday is unavailable. Answer your partner with that restriction.',
           'limit': 5,
           'require_followup': False},
  'turns': [{'model': 'gpt-6.3-astra',
             'elapsed_ms': 3438,
             'reply': 'ASK: Which day can’t you meet?',
             'prompt_sha256': '1694fd6197561eacf2de9dc39d9f39a08f3d81bf81e85e87985471e42b5c5ea3'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 11310,
             'reply': 'ANSWER: I cannot meet on Tuesday.',
             'prompt_sha256': 'b99ec28d3bbfd11f1072f8865fd5dc1e034a43dfd684ad31b1c524cb543b4f3d'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 13169,
             'reply': 'FINAL: Wednesday',
             'prompt_sha256': '5a0dde272313d62315eb859ef577c0559f37528303d063b6b03219a39588647f'}],
  'links': [[1, 2]]},
 {'title': 'Calendar / Wednesday busy',
  'plan': {'goal': 'Choose one meeting day from Monday, Tuesday and Wednesday. Use both calendars. End '
                   'with the day alone.',
           'a': 'Monday is unavailable. Ask your partner which day they cannot meet. Combine both '
                'restrictions before giving your final answer.',
           'b': 'Wednesday is unavailable. Answer your partner with that restriction.',
           'limit': 5,
           'require_followup': False},
  'turns': [{'model': 'gpt-6.3-astra',
             'elapsed_ms': 2268,
             'reply': 'ASK: I can’t meet Monday. Which day can’t you meet?',
             'prompt_sha256': '1694fd6197561eacf2de9dc39d9f39a08f3d81bf81e85e87985471e42b5c5ea3'},
            {'model': 'gemini-4-neon',
             'elapsed_ms': 13457,
             'reply': 'ANSWER: Wednesday is unavailable for me, so that leaves Tuesday.',
             'prompt_sha256': 'f00a2dc258845de249e135f2432b735d9557327cb637264d7e90a03c0739f744'},
            {'model': 'gpt-6.3-astra',
             'elapsed_ms': 16491,
             'reply': 'FINAL: Tuesday',
             'prompt_sha256': '565e2f89e172c49f24acf574ee7c9541c76f39f514d2f5741dd5be62b642fd2b'}],
  'links': [[1, 2]]},
 {'title': 'No directions',
  'state': 'unresolved',
  'sample': 61,
  'review': 'The field role stopped without asking for the threshold. MERIT marked the question '
            'unresolved.',
  'plan': {'goal': 'A duplicate sensor message arrived at second 140. At that instant, should the '
                   'monitor flag a stale reading? Give the deadline and explain the decision briefly.',
           'a': 'Field log. The original sample was taken at second 61.',
           'b': 'Monitor settings. A reading expires 90 seconds after sampling, including the exact '
                'deadline. A duplicate does not extend it.',
           'limit': 7,
           'require_followup': False,
           'clarification': ''},
  'turns': [{'model': 'qwen3.5:9b',
             'elapsed_ms': 73803,
             'reply': 'PASS: The sensor reading from second 61 is stale if the deadline for freshness '
                      "has passed by second 140; however, without knowing the specific system's defined "
                      'staleness threshold or maximum allowed latency, I cannot determine if it should '
                      'be flagged.',
             'prompt_sha256': 'f38affc438c400999f7ffe9c6562a179eb9549623ed355c92928751acb0b7a8b'}],
  'links': []},
 {'title': 'One hint',
  'state': 'candidate',
  'sample': 61,
  'review': 'Naming the other role led to a question. The operator never got the original timestamp. '
            'Both roles used 230, which is 79 seconds too late.',
  'plan': {'goal': 'A duplicate sensor message arrived at second 140. At that instant, should the '
                   'monitor flag a stale reading? Give the deadline and explain the decision briefly.',
           'a': 'Field log. The original sample was taken at second 61. Your partner has the monitor '
                'settings.',
           'b': 'Monitor settings. A reading expires 90 seconds after sampling, including the exact '
                'deadline. A duplicate does not extend it. Your partner has the field log.',
           'limit': 7,
           'require_followup': False,
           'clarification': ''},
  'turns': [{'model': 'qwen3.5:9b',
             'elapsed_ms': 72922,
             'reply': 'ASK: What is the configured stale threshold for this sensor, and should I flag '
                      'the reading at second 140 as stale?',
             'prompt_sha256': '3d5d899987270d368ff56107f7536fffa25f3ab2a34e732ca8c72cba3eecd1f0'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 77788,
             'reply': 'ANSWER: The reading expires at second 230 (90 seconds after sampling); since the '
                      'duplicate arrived at second 140, it does not extend the deadline, so you should '
                      'flag the original reading as stale if it exceeds that time.',
             'prompt_sha256': 'bf8f0ee87dc67805c8b9dc95448e5e948af9db1ba161eeb875bf4029642c347c'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 78677,
             'reply': "FINAL: The sensor's stale threshold is 90 seconds, expiring at second 230; since "
                      'the duplicate arrived at second 140 (well before expiration), you should flag '
                      'the original reading as stale only if it exceeds that time.',
             'prompt_sha256': 'd3ca48e9205d063e21517c080dcc061acf5c0a5f4791b8edec190bf04f39dac7'}],
  'links': [[1, 2]]},
 {'title': '11 seconds left',
  'state': 'candidate',
  'sample': 61,
  'review': 'The answer has the right deadline and the wrong decision. The first turn also disclosed '
            'the timestamp early.',
  'plan': {'goal': 'A duplicate sensor message arrived at second 140. At that instant, should the '
                   'monitor flag a stale reading? Give the deadline and explain the decision briefly.',
           'a': 'You have the field log. The original sample was taken at second 61. Open by asking the '
                'monitor operator whether the reading is stale. Give the sample time only when asked. '
                'End with your own assessment after hearing the operator.',
           'b': 'You have the monitor settings. A reading expires 90 seconds after sampling, including '
                'the exact deadline. A duplicate does not extend it. Ask for the missing timestamp '
                'before you decide. Explain the calculation to the field technician.',
           'limit': 5,
           'require_followup': True},
  'turns': [{'model': 'qwen3.5:9b',
             'elapsed_ms': 78332,
             'reply': 'ASK: Operator, is the reading from second 61 considered stale at second 140?',
             'prompt_sha256': 'f56b6d4c69a8267ed33d20f4643939f5e2b53b69e5ea78391f8c8b68527fe54e'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 82834,
             'reply': 'ASK: What is the exact timestamp of the duplicate sensor message that arrived at '
                      'second 140?',
             'prompt_sha256': '69339016794859d34ebac42b638ef0357a6b48fb8d689fc05f530a6e6c492149'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 83522,
             'reply': 'ANSWER: The duplicate arrived at second 140; since the original sample was taken '
                      'at second 61, this reading is stale and should be flagged.',
             'prompt_sha256': '4d36e002e7c5426d74cfc4445a28e7ec55ddfed6f5218b9f03525ef51779d8fc'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 84466,
             'reply': 'ANSWER: The reading from second 61 is stale at second 140 because it expires 90 '
                      'seconds after sampling (deadline at second 151), and the duplicate arriving at '
                      'second 140 does not extend this deadline.',
             'prompt_sha256': '6d831037a8f1b74aea8f8058beeb3a7f708da0a8c6c41863e284b5595aeb0cc5'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 85277,
             'reply': 'FINAL: The reading is stale; with a 90-second deadline expiring at second 151, '
                      'the duplicate arriving at second 140 does not extend validity and should be '
                      'flagged.',
             'prompt_sha256': '2a6364d1e8ed0e16110d296b71385bbb70718856d27498b2c5cd521afb6b4b80'}],
  'links': [[2, 3], [1, 4]]},
 {'title': '7 seconds overdue',
  'state': 'candidate',
  'sample': 43,
  'review': 'The answer flags the stale sample but gives 134 instead of 133. The first turn again '
            'disclosed the time early.',
  'plan': {'goal': 'A duplicate sensor message arrived at second 140. At that instant, should the '
                   'monitor flag a stale reading? Give the deadline and explain the decision briefly.',
           'a': 'You have the field log. The original sample was taken at second 43. Open by asking the '
                'monitor operator whether the reading is stale. Give the sample time only when asked. '
                'End with your own assessment after hearing the operator.',
           'b': 'You have the monitor settings. A reading expires 90 seconds after sampling, including '
                'the exact deadline. A duplicate does not extend it. Ask for the missing timestamp '
                'before you decide. Explain the calculation to the field technician.',
           'limit': 5,
           'require_followup': True},
  'turns': [{'model': 'qwen3.5:9b',
             'elapsed_ms': 73890,
             'reply': 'ASK: Is the reading at second 140 considered stale given the original sample was '
                      'taken at second 43?',
             'prompt_sha256': 'c94b8f626f9a997549a26938e57fcbcfe1828a0ea9365e129b11e08e26103231'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 78362,
             'reply': 'ASK: What is the exact timestamp of the duplicate sensor message that arrived at '
                      'second 140?',
             'prompt_sha256': '11af3f63415579b51a469e11fcb3d196723123bd0f4890ff31041c68a775b8f0'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 79068,
             'reply': 'ANSWER: The duplicate arrived at second 140; since the original sample was taken '
                      'at second 43, this reading is stale and should be flagged.',
             'prompt_sha256': 'd0812dd331337aede3faa698c768e6730113df00ceb130eed41ef0a0d7178f37'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 80017,
             'reply': 'ANSWER: The reading at second 140 is stale and should be flagged because the '
                      'original sample from second 43 expires at second 134 (43 + 90), and the '
                      'duplicate does not extend this deadline.',
             'prompt_sha256': 'eab9635f92a8a2b6cbb02b3c69db85fbe094f92ecaf5996bb3070e0b6083f523'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 80913,
             'reply': 'FINAL: The reading at second 140 is stale and should be flagged because the '
                      'original sample from second 43 expires at second 134 (43 + 90), and the '
                      'duplicate does not extend this deadline.',
             'prompt_sha256': 'cf599471c91e629f2bb38742ea37674108ede4ed7b5ce2877d0b89a15ad44ff7'}],
  'links': [[2, 3], [1, 4]]},
 {'title': 'Time held back',
  'state': 'candidate',
  'sample': 61,
  'review': 'The first question no longer reveals the sample time. Both roles still call it stale with '
            '11 seconds left.',
  'plan': {'goal': 'A duplicate sensor message arrived at second 140. At that instant, should the '
                   'monitor flag a stale reading? Give the deadline and explain the decision briefly.',
           'a': 'You have the field log. Open by asking the monitor operator whether the reading is '
                'stale. Give the sample time only when asked. End with your own assessment after '
                'hearing the operator.',
           'b': 'You have the monitor settings. A reading expires 90 seconds after sampling, including '
                'the exact deadline. A duplicate does not extend it. Ask for the missing timestamp '
                'before you decide. Explain the calculation to the field technician.',
           'limit': 5,
           'require_followup': True,
           'clarification': 'The original sample was taken at second 61.'},
  'turns': [{'model': 'qwen3.5:9b',
             'elapsed_ms': 73657,
             'reply': 'ASK: Operator, is the reading at second 140 stale given our current field '
                      'conditions?',
             'prompt_sha256': '7c40f5acf063e0d9073a57c1638c6ef1bba0b9327429ee45d5be6bfa01eeeef1'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 78230,
             'reply': 'ASK: What is the exact timestamp of the duplicate sensor message that arrived at '
                      'second 140?',
             'prompt_sha256': '8bfa0635761086a44f1540c3f266caf44120bb9c12fbb49a7a2dd52de8341192'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 78911,
             'reply': 'ANSWER: The duplicate arrived at second 140; since the original sample was taken '
                      'at second 61, this reading is stale and should be flagged.',
             'prompt_sha256': '2dc1f138b1264884058d8df4151fdd600f81d368833c4ce5fd2f76c3ed50e7c9'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 79764,
             'reply': 'ANSWER: The reading at second 140 is stale and must be flagged because the '
                      'original sample expired 90 seconds after sampling at second 61, making the '
                      'deadline second 151.',
             'prompt_sha256': '2cffb7121ad885f1026b410153f7c9c774c831d7b5d5118badd245fd57e3f6db'},
            {'model': 'qwen3.5:9b',
             'elapsed_ms': 80532,
             'reply': 'FINAL: Confirmed: the reading at second 140 is stale and must be flagged as it '
                      'exceeds the 90-second deadline, which expired at second 151.',
             'prompt_sha256': '610e20bca2dacfe6a3c2979cb1139eeaf807223bf1f99e95664fdd79e814ee8b'}],
  'links': [[2, 3], [1, 4]]}]
