from access.policy import AccessRequest, PolicyEngine

engine = PolicyEngine()


def decide(role, purpose, dataset, columns):
    return engine.evaluate(AccessRequest(role, purpose, dataset, columns))


def test_steward_can_review_identifiable_data():
    assert decide("data_steward", "anonymization_check", "dm_raw", ["SUBJID", "AGE"]).effect == "permit"


def test_internal_researcher_permitted_on_anonymized():
    d = decide("internal_researcher", "safety_analysis", "ae_anon", ["USUBJID", "AEDECOD"])
    assert d.effect == "permit" and d.allowed_columns == ["USUBJID", "AEDECOD"]


def test_sensitive_column_needs_human_review():
    d = decide("internal_researcher", "efficacy_research", "dm_anon", ["AGEGR", "RACE"])
    assert d.effect == "needs_review" and d.review_columns == ["RACE"]


def test_external_researcher_cannot_touch_identifiable_data():
    assert decide("external_researcher", "approved_secondary_research", "dm_raw", ["AGE"]).effect == "deny"


def test_wrong_purpose_is_denied():
    d = decide("internal_researcher", "marketing", "ae_anon", ["AEDECOD"])
    assert d.effect == "deny" and "default deny" in d.reasons[0]


def test_unknown_role_and_dataset_denied():
    assert decide("intern", "safety_analysis", "ae_anon", ["AEDECOD"]).effect == "deny"
    assert decide("data_steward", "data_quality_review", "secret_table", ["X"]).effect == "deny"


def test_unlisted_column_treated_as_direct_identifier():
    assert engine.column_class("SOME_NEW_COLUMN") == "direct_identifier"


def test_external_must_aggregate():
    d = decide("external_researcher", "approved_secondary_research", "ae_anon", ["AEDECOD", "AESEV"])
    assert d.effect == "permit" and "aggregate_results_only" in d.obligations
