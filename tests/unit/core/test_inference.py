from __future__ import annotations

import pytest
from pydantic import ValidationError
from revive_core.archaeology.evidence import EvidenceItem, EvidenceReference
from revive_core.archaeology.inference import infer_genome
from revive_core.models.manifest import Manifest


def test_manifest_model_matches_required_contract_and_forbids_unknown_keys():
    value = {
        "format": "revive/v1",
        "source": {"repo": "https://github.com/x/y", "commit": "abcdefg"},
        "genome_ref": "genome.json",
        "behavior": {"compatibility": "full"},
        "score": {"total": 80, "components": {}},
        "patches": [],
        "sbom_digest": "sha256:x",
        "provenance": {"evidence": [], "llm_traces": []},
        "status": "alive",
    }
    assert Manifest.model_validate(value).status == "alive"
    with pytest.raises(ValidationError):
        Manifest.model_validate({**value, "unexpected": True})
    with pytest.raises(ValidationError):
        Manifest.model_validate({**value, "score": {"total": 101, "components": {}}})
    with pytest.raises(ValidationError):
        Manifest.model_validate({**value, "source": {"repo": "not-a-uri", "commit": "abcdefg"}})


def test_system_library_inference_uses_only_explicit_evidence():
    item = EvidenceItem(
        source_kind="manifest_file",
        reference=EvidenceReference(file="system-packages.txt"),
        facts={"system_libs": ["libssl", {"name": "libpq", "version": "15"}, {"bad": "shape"}]},
    )
    genome = infer_genome([item])
    assert [(lib.image, lib.version) for lib in genome.system_libs] == [
        ("libssl", None),
        ("libpq", "15"),
    ]
    assert all(lib.evidence[0].reference == "system-packages.txt" for lib in genome.system_libs)


def test_system_library_absence_is_reported_as_negative_evidence():
    genome = infer_genome([])
    assert len(genome.system_libs) == 1
    assert genome.system_libs[0].version is None
    assert genome.system_libs[0].evidence[0].note == "no explicit system library evidence"
