"""Regression: the session-scoped `migrated_sample` fixture must not leak its STUDIO_DB/DATA_DIR
into tests that don't request `sample_env`. Sorts after test_e2e_sample/test_report."""
import os

import conftest


def test_env_not_leaked(migrated_sample):
    # migrated_sample is already set up (and its env restored) by the time this test runs
    assert migrated_sample.studio.database in conftest.SAMPLE_STUDIO_DBS
    for k, v in conftest.ORIGINAL_ENV.items():
        assert os.environ.get(k) == v, k
    assert os.environ.get("STUDIO_DB") not in conftest.SAMPLE_STUDIO_DBS
