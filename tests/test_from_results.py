"""Tests for ``aind_contraqctor_to_schema_export.from_results``."""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from aind_data_schema.core.quality_control import Status
from aind_data_schema_models.modalities import Modality
from contraqctor import qc as cqc
from contraqctor.qc._context_extensions import ContextExportableObj
from contraqctor.qc.results import write_results

from aind_contraqctor_to_schema_export import (
    QC_TYPE,
    build_quality_control,
    from_results,
    results_folder_to_metrics,
)


def _result(status, test, *, message="m", description="d", context=None):
    """Build a contraqctor ``Result`` for testing."""
    return cqc.Result(
        status=status,
        result=None,
        test_name=test,
        suite_name="Suite",
        message=message,
        description=description,
        context=context,
    )


@pytest.fixture
def results_folder(tmp_path):
    """A contraqctor results folder covering every case the export handles."""
    figure = plt.figure()
    results = {
        "HarpHub": [
            # A test yielding twice, the first with a figure.
            _result(cqc.Status.PASSED, "sub", context=ContextExportableObj.as_context(figure)),
            _result(cqc.Status.FAILED, "sub"),
            _result(cqc.Status.WARNING, "lick"),
            _result(cqc.Status.SKIPPED, "skipped"),
        ],
        "HarpBehavior": [
            _result(cqc.Status.ERROR, "sub", message=""),
            # A docstring as contraqctor reports it, indentation included.
            _result(
                cqc.Status.PASSED,
                "doc",
                description="\n        Line one.\n        Line two.\n        ",
            ),
            _result(cqc.Status.PASSED, "nodoc", description=None),
        ],
    }
    plt.close(figure)
    return write_results(results, tmp_path / "out" / "raw_qc")


def test_results_folder_to_metrics(results_folder):
    """Names are unique, messages kept, tags match the grouping, references resolve."""
    qc_json_path = results_folder.parent / "quality_control.json"
    metrics = results_folder_to_metrics(results_folder, qc_json_path)

    names = [m.name for m in metrics]
    assert len(names) == len(set(names)) == 6  # the skipped result is left out
    sub = [m for m in metrics if m.tags["group"] == "HarpHub" and "sub" in m.name]
    assert [m.name[-2:] for m in sub] == [":0", ":1"]
    assert [m.status_history[-1].status for m in sub] == [Status.PASS, Status.FAIL]

    # The figure is referenced relative to quality_control.json and exists there.
    assert sub[0].reference is not None
    assert (qc_json_path.parent / sub[0].reference).exists()
    assert sub[1].reference is None

    # Each result's message is appended to the description, when it has one.
    assert sub[0].description == "d // Message: m"
    error = next(m for m in metrics if m.tags["group"] == "HarpBehavior")
    assert error.description == "d"
    assert error.status_history[-1].status == Status.FAIL

    # Docstring indentation is cleaned up; a result without a docstring keeps its message.
    doc = next(m for m in metrics if m.name.split(" @ ")[0].endswith(".doc"))
    assert doc.description == "Line one.\nLine two. // Message: m"
    nodoc = next(m for m in metrics if m.name.split(" @ ")[0].endswith(".nodoc"))
    assert nodoc.description == "Message: m"

    # Warnings pass, tagged as warnings; every metric has the grouping tags.
    lick = next(m for m in metrics if "lick" in m.name)
    assert lick.status_history[-1].status == Status.PASS
    assert lick.tags == {"type": QC_TYPE, "group": "HarpHub", "contraqctor_status": "warning"}
    assert sub[0].tags == {"type": QC_TYPE, "group": "HarpHub"}
    assert all(m.modality == Modality.BEHAVIOR for m in metrics)

    # Together they build a valid QualityControl whose failures don't fail the session.
    qc = build_quality_control(metrics)
    assert qc.evaluate_status() == Status.PASS


def test_results_folder_to_metrics_options(results_folder):
    """``qc_type`` and ``modality`` apply to every metric."""
    metrics = results_folder_to_metrics(
        results_folder,
        results_folder.parent / "quality_control.json",
        qc_type="FIP Harp QC Suite",
        modality=Modality.FIB,
    )
    assert {m.tags["type"] for m in metrics} == {"FIP Harp QC Suite"}
    assert {m.modality.abbreviation for m in metrics} == {"fib"}
    qc = build_quality_control(metrics, allow_tag_failures=["type:FIP Harp QC Suite"])
    assert qc.evaluate_status() == Status.PASS


def test_results_folder_to_metrics_rejects_unpaired_document(results_folder, monkeypatch):
    """A document that is not one metric per non-skipped result, in order, raises."""
    original = from_results.to_quality_control

    def _extra_metric(*args, **kwargs):
        """Return contraqctor's document with one metric duplicated."""
        document = original(*args, **kwargs)
        document["metrics"].append(document["metrics"][0])
        return document

    monkeypatch.setattr(from_results, "to_quality_control", _extra_metric)
    with pytest.raises(ValueError, match="one metric per"):
        results_folder_to_metrics(results_folder, results_folder.parent / "qc.json")
