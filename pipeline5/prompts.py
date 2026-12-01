"""LLM prompt templates used across pipeline5 -- moved verbatim out of
run_pipeline_5.py (pure file-split, no wording/logic changes)."""

COMBINED_CLAIM_AUDIT_PROMPT = """You are analyzing an excerpt from a student's report/thesis.

STEP 1 -- List every distinct FACTUAL or SELF-EVALUATIVE claim stated in this
excerpt -- a specific, checkable statement about the technology, design,
results, or the student's own work (e.g. "MongoDB stores data as documents",
"The system uses Apache Kafka for message queuing", "SonarQube reported 4
bugs", "the system is secure and user-friendly"). Each claim must contain
exactly ONE idea (split compound sentences). DROP greetings, section headers
repeated as plain text, and transition sentences with no checkable content.
KEEP self-evaluative claims about the student's OWN work (e.g. "the design is
intuitive", "data is kept secure") -- these most often lack supporting
evidence, which is exactly what STEP 2 checks for. Do not invent or infer
anything not stated in the excerpt.

STEP 2 -- For EACH claim from step 1, decide: within THIS SAME excerpt, is the
claim backed by a specific reason, mechanism, data point, test result, or
explanation -- or is it just asserted without any supporting detail?

Return ONLY a JSON array of objects, no explanation, no markdown code fence.
Example format:
[{{"claim": "claim text", "supported": true, "reason": "one short sentence why"}},
 {{"claim": "claim text 2", "supported": false, "reason": "one short sentence why"}}]

--- Excerpt to analyze ---
Section title: "{section_title}"

Excerpt:
\"\"\"
{excerpt}
\"\"\"
"""


UNSUPPORTED_ONLY_PROMPT = """You are auditing an excerpt from a student's report/thesis for claims that lack supporting evidence.

Find every claim in this excerpt that is asserted WITHOUT any specific
supporting evidence, data point, mechanism, test result, or explanation --
i.e. a bare assertion the reader has to take on faith.

Do NOT list a claim if the excerpt already gives a specific reason, mechanism,
data point, or test result backing it up.

For each unsupported claim found, return an object with:
  - "claim": the claim itself, quoted or closely paraphrased from the excerpt
  - "claim_type": EXACTLY one of these six strings (pick the single best fit):
      "factual_definition"  -- a PLAIN "X is Y" definition/description of a
        third-party technology that could be checked against a public source
        (docs, textbook), e.g. "MongoDB is a document storage system".
        Do NOT use this if the sentence contains a superlative or comparison
        ("most / best / fastest / leading / most recent / the only") -- that
        is "overgeneralization".
      "overgeneralization"  -- genuinely asserts something about ALL cases,
        or "the single best / most / only / ideal", with no data. Trigger
        words: all, every, any, none, always, never, most, the most, best,
        ideal, optimal, the only, solely, universally, "preferred by all",
        "regardless of", superlatives (widest, fastest, most recent...).
        These words do NOT by themselves make a claim an overgeneralization:
        additional, numerous, multiple, several, many, some, various, can,
        may, could.
      "unverified_statistic" -- ONLY when the sentence contains at least ONE
        CONCRETE QUANTITATIVE SIGNAL and no cited source:
          * a number with a unit / percentage / count ("25 regions", "up to
            10% conversion", "3.2 million users", "200 ms latency")
          * a quantitative comparison ("3 times faster", "a 5-fold increase",
            "twice as many")
          * a time window paired with a trend ("increased by ... over the
            last year", "grew steadily since 2020")
        A purely QUALITATIVE sentence with NO number -- "is supported",
        "can be difficult", "is possible", "reduces dependencies", "raises
        the risk" -- is NOT an unverified_statistic. Classify those as
        "overgeneralization" (if they carry an absolute quantifier) or
        "unattributed_quality_claim" (if they are a vague quality judgement)
        instead.
      For "self_assessment" vs "unattributed_quality_claim", decide by WHO /
      WHAT is being described FIRST, then look at the adjective:
      "self_assessment"     -- a quality / experience judgement whose SUBJECT
        is THIS project's OWN product or its stated aims: "our system", "the
        system", "our application", "the platform we built", "the quiz
        creation interface", "the final product", or the project's own
        objective / significance. e.g. "the system is user-friendly", "users
        can use our app with ease", "the objective is to provide a
        user-friendly environment".
      "opinion_attribution" -- an opinion explicitly ATTRIBUTED to a stated
        (but unsourced) group or person: "developers claim / say / believe
        that...", "companies see it as...", "X is widely regarded as...",
        "users expect...". There MUST be a speaker/holder in the sentence.
      "unattributed_quality_claim" -- the SAME kind of bare quality adjective,
        but the SUBJECT is a THIRD-PARTY technology the authors did NOT build
        (MongoDB, AWS, Express, React, Kafka, S3, Nest.js, ...): "It is
        simple to use", "MongoDB is robust and scalable", "Express.js is
        easy to configure". No speaker, no data -- just an adjective asserted
        as fact.
      "design_specification" -- describes the OBJECTIVE BEHAVIOUR, DATA MODEL,
        or SCOPE of the software being built in THIS project: "the system
        will keep track of ...", "a report will be generated once the quiz
        is finished", "a user can own multiple quizzes", "there are N
        categories including ...". These are design decisions, not claims
        about the outside world, and need no evidence. Do NOT use
        design_specification for a quality / experience judgement ("easy to
        use", "user-friendly", "kept simple", "with ease") -- that is
        self_assessment (own product) or unattributed_quality_claim
        (third-party), even if the sentence starts with "the system" or
        "users can".
  - "confidence": a number 0.0-1.0 for how sure you are of claim_type. Give a
    DIFFERENT, per-claim value -- do NOT assign the same number to every
    claim. Use the full range: 0.9-1.0 only for textbook-obvious cases,
    0.5-0.7 for judgement calls, 0.3-0.45 for borderline ones.
  - "confidence_note": 3-8 words justifying THAT specific confidence number
  - "reason": one short sentence (English) on why it lacks support
  - "claim_vi": the SAME claim in natural Vietnamese (not word-for-word). If
    the claim is already Vietnamese, repeat it as-is.
  - "reason_vi": the SAME reason in natural Vietnamese.

If every claim in this excerpt is adequately supported, return an empty array.

Return ONLY a JSON array of objects, no explanation, no markdown code fence.
Example: [{{"claim": "...", "claim_type": "overgeneralization", "confidence": 0.88, "confidence_note": "clear 'most popular' with no data", "reason": "...", "claim_vi": "...", "reason_vi": "..."}}]

--- Excerpt to analyze ---
Section title: "{section_title}"

Excerpt:
\"\"\"
{excerpt}
\"\"\"
"""


# =====================================================================
# Step 2 -- factual_error: 1 SEPARATE LLM CALL per chunk, only enabled when
# check_factual_errors=True (run_pipeline5_collect) or --check-factual-
# errors / lecturer mode. Checks for "misattributing technology features A<->B".
# Tested separately (experiment_factual_error.py): 0 false positives on
# 5 control cases + 64 real chunks; ~+$0.006 and ~+8s (8 threads) per document.
# =====================================================================
FACTUAL_ERROR_PROMPT = """You are fact-checking a student software-engineering thesis for
PRODUCT-FEATURE MIS-ATTRIBUTION only.

Definition: the passage names a specific, concrete PRODUCT / LIBRARY / FRAMEWORK /
SERVICE (e.g. React, Express, Node.js, MongoDB, PostgreSQL, MySQL, Redis, Kafka,
RabbitMQ, Angular, Vue, Docker, Kubernetes, Nginx, AWS S3, AWS Lambda, DynamoDB,
Nest.js, Terraform, GitLab CI, SonarQube) and credits it with a concrete
technical feature / mechanism / behaviour that is actually a defining
characteristic of a DIFFERENT NAMED PRODUCT -- and the credited product does not
have it. Judge with your own background knowledge.

Report a finding ONLY when ALL of these hold:
  - BOTH sides of the swap are concrete named products/libraries/frameworks/
    services (as above), and they are different products,
  - the sentence states a concrete, checkable technical property of the
    credited product,
  - you are confident that property really is a defining feature of the OTHER
    named product, and the credited product does NOT have it.

Do NOT report (these are OUT OF SCOPE):
  - anything where either side is an ARCHITECTURE / DESIGN PATTERN / PARADIGM
    name rather than a product -- e.g. "event sourcing", "event-driven
    architecture", "CQRS", "MVC", "MVVM", "microservices", "monolithic",
    "REST", "SOA", "pub/sub", "message queue", "three-tier". Distinctions
    between such patterns are NOT product-feature mis-attributions.
  - CORRECT COMPARATIVE statements of the form "A has X, B does not" /
    "B falls short of A here" / "unlike A, B lacks X". A comparison that
    truthfully says one product lacks a feature the other has is NOT a
    mis-attribution -- the sentence is not CREDITING any product with a
    feature it lacks. Only report when a product is CREDITED with (said to
    have / use / employ / support) a feature it does not actually have.
    This document contains many technology comparisons (MERN vs MEAN, MERN
    vs full-stack, React vs Angular, ...) -- none of those are findings
    unless a specific feature is wrongly credited.
  - vague / marketing / opinion statements ("X is powerful", "X is popular"),
  - claims that are merely unsupported but not wrong,
  - correct statements,
  - general architecture descriptions not tied to one product,
  - debatable / version-dependent details.
When unsure, do NOT report. Precision matters far more than recall.

Return ONLY a JSON array (no markdown fence). Each element:
{{"claim": "<the exact sentence from the passage>",
  "attributed_to": "<the named product the SENTENCE wrongly credits with the feature>",
  "actually_belongs_to": "<the named product the feature really belongs to>",
  "why": "<one sentence: what the real feature of the credited product is / why this feature is the other product's>",
  "why_vi": "<the same one-sentence explanation in natural Vietnamese>",
  "confidence": <0.0-1.0>}}
If there is no clear product-feature mis-attribution, return [].

--- Passage to analyze ---
Section title: "{section_title}"

Passage:
\"\"\"
{excerpt}
\"\"\"
"""


# =====================================================================
# Step 3 -- contradicted_by_evidence: 1 SEPARATE (cross-section) PASS AFTER
# the main audit, only enabled when check_contradictions=True (or lecturer mode
# / --check-contradictions). Compares POSITIVE SELF-ASSESSMENT sentences in the Conclusion /
# Significance with THE FIGURES the thesis itself reports in the Testing /
# Implementation chapters; asks the LLM: supported | contradicted | overreach | unrelated.
# Tested separately (experiment_contradicted_by_evidence.py) on a
# candidate set from the REAL CLASSIFIER: the flagship (§6.1 confidential vs 33
# hotspots) flagged correctly, 0 false positives on 10 real candidates, 6/6
# labelled pairs pass. ~+$0.002 and ~+17s per document.
# =====================================================================
CONTRADICTION_PROMPT = """You are checking a student software-engineering thesis for
CLAIMS CONTRADICTED BY THE THESIS'S OWN MEASUREMENTS.

You are given ONE positive claim from the thesis's Conclusion / Significance, and a
numbered list of concrete measurement sentences taken from the SAME thesis's
Testing / Implementation chapter.

Choose exactly ONE verdict:
  - "supported": a listed measurement backs the claim.
  - "contradicted": a listed measurement directly, logically conflicts with the claim.
  - "overreach": no direct logical conflict, but the SEVERITY / COUNT in the
    measurements is high enough that the claim clearly promises more than the
    measurements support (e.g. "information is fully secure" vs "33 security
    hotspots + 4 bugs + C grade").
  - "unrelated": the measurements do not speak to this claim at all.

Rules:
  - Use ONLY the measurement sentences provided. NEVER invent numbers.
  - For "contradicted" / "overreach" you MUST set evidence_quote to the exact
    measurement sentence you rely on, AND put a QUANTITATIVE argument in `why`:
    explain, using the specific numbers / counts / grades, WHY the measured
    severity exceeds what the claim implies. Merely naming related numbers is
    NOT enough. If you cannot give such an argument, answer "unrelated".
  - DOMAIN MATCH: a measurement can only contradict / be an overreach for a
    claim in the SAME domain:
      * security / privacy / confidentiality claims  <- security metrics
        (hotspots, vulnerabilities) AND reliability metrics (bugs, grade)
      * reliability / "tested" / "bug-free" claims   <- reliability + test-coverage
      * "clean code" / maintainability claims        <- maintainability metrics
      * performance / scalability claims             <- performance metrics
      * usability / "user-friendly" / "attractive" / "engaging" claims can ONLY
        be contradicted by an explicit usability measurement -- code smells,
        bugs, security hotspots, duplication do NOT bear on usability -> answer
        "unrelated".
    If the claim has no clear technical domain (topic area, aspiration, general
    applicability) -> answer "unrelated".

Return ONLY a JSON object (no markdown fence):
{{"verdict": "supported|contradicted|overreach|unrelated",
  "evidence_quote": "<exact measurement sentence, or ''>",
  "why": "<quantitative argument, or ''>",
  "why_vi": "<the same argument in natural Vietnamese, or ''>",
  "confidence": <0.0-1.0>}}

--- Claim and measurements to check ---
Claim (from section "{claim_section}"):
"{claim}"

Measurements from the thesis's own testing / implementation:
{evidence_block}
"""
