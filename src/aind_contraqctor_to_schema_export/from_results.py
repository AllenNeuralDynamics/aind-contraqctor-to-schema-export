"""Convert a ``contraqctor`` results folder into ``QCMetric`` objects for the QC portal.

``contraqctor`` (0.7+) writes its QC results to a folder (``results.json`` plus an
``assets/`` folder of figures), and its ``to_quality_control`` turns them into an
AIND ``quality_control.json`` document without depending on ``aind_data_schema``.
:func:`results_folder_to_metrics` builds on that and adds what the QC portal
needs:

- **Unique names:** a test that yields several results gets one metric per result,
  all with the same name; those are numbered (``" :0"``, ``" :1"``, ...) in yield
  order, since the portal drops metrics whose names repeat.
- **The reason for each status:** ``contraqctor`` describes a metric by its test's
  docstring only; the docstring's indentation is cleaned up and the result's message
  is appended, so a failure says why.
- **Portal grouping:** every metric is tagged with exactly the
  :data:`~.builder.DEFAULT_GROUPING` keys, ``type`` and ``group``, plus
  ``contraqctor_status: warning`` on warnings.
- **Validation:** every metric is validated as an ``aind_data_schema`` ``QCMetric``.

Warnings get the ``Pass`` status and skipped results are left out, as in
``contraqctor``.
"""

import inspect
import os
import typing as t
from collections import Counter
from pathlib import Path

from aind_data_schema.core.quality_control import QCMetric
from aind_data_schema_models.modalities import Modality
from contraqctor.qc.export import to_quality_control
from contraqctor.qc.results import read_results

from aind_contraqctor_to_schema_export.convert import GROUP_TAG, QC_TYPE, TYPE_TAG

#: Evaluator recorded on every metric status.
EVALUATOR = "Automated"

#: Tag ``(key, value)`` added to metrics whose ``contraqctor`` status is a warning.
WARNING_TAG = ("contraqctor_status", "warning")


def results_folder_to_metrics(
    results_folder: t.Union[str, os.PathLike],
    qc_json_path: t.Union[str, os.PathLike],
    *,
    qc_type: str = QC_TYPE,
    modality: Modality.ONE_OF = Modality.BEHAVIOR,
) -> t.List[QCMetric]:
    """Convert the ``contraqctor`` results in ``results_folder`` into ``QCMetric`` objects.

    Parameters
    ----------
    results_folder : str or os.PathLike
        Folder ``contraqctor`` wrote its results to (``contraqctor.qc.results.write_results``,
        or a pipeline's ``DataQcCli`` with an output path).
    qc_json_path : str or os.PathLike
        Path the ``quality_control.json`` will be written to. Only used to make each
        metric's ``reference`` (its figure, inside ``results_folder``) relative to it.
    qc_type : str, optional
        Value of every metric's ``type`` tag — the QC portal's top-level group for
        these results. Defaults to :data:`~.convert.QC_TYPE`.
    modality : Modality, optional
        Modality of every metric. Defaults to ``Modality.BEHAVIOR``.

    Returns
    -------
    list of QCMetric
        One metric per result that was not skipped, in ``contraqctor``'s order. Pass them,
        with any metrics a pipeline computes itself, to
        :func:`~.builder.build_quality_control`.

    Raises
    ------
    ValueError
        If ``contraqctor``'s document does not hold one metric per non-skipped result in
        order, which pairing metrics with their results relies on.

    Examples
    --------
    ``HarpHubTestSuite`` checks each device under one test, so its results share a name
    and are numbered::

        "HarpHubTestSuite.test_devices_are_subordinate @ behavior.harp_clock_generator :0"
        "HarpHubTestSuite.test_devices_are_subordinate @ behavior.harp_clock_generator :1"
    """
    results_folder, qc_json_path = Path(results_folder), Path(qc_json_path)
    results = read_results(results_folder)
    reference_prefix = os.path.relpath(results_folder.resolve(), qc_json_path.parent.resolve())
    document = to_quality_control(
        results,
        modality=modality.model_dump(mode="json"),
        evaluator=EVALUATOR,
        reference_prefix=reference_prefix.replace(os.sep, "/"),
    )

    entries = [entry for entry in results.results if entry.status != "skipped"]
    raw_metrics = document["metrics"]
    if len(entries) != len(raw_metrics) or any(
        entry.description != metric["description"] for entry, metric in zip(entries, raw_metrics)
    ):
        raise ValueError(
            "contraqctor's quality control document does not hold one metric per "
            "non-skipped result in order; cannot pair metrics with their results."
        )

    name_counts = Counter(metric["name"] for metric in raw_metrics)
    name_index: t.Counter[str] = Counter()
    metrics: t.List[QCMetric] = []
    for entry, metric in zip(entries, raw_metrics):
        name = metric["name"]
        if name_counts[name] > 1:
            metric["name"] = f"{name} :{name_index[name]}"
            name_index[name] += 1
        description = inspect.cleandoc(entry.description or "")
        if entry.message:
            message = f"Message: {entry.message}"
            description = f"{description} // {message}" if description else message
        metric["description"] = description or None
        tags = {TYPE_TAG: qc_type, GROUP_TAG: metric["tags"]["group"]}
        if entry.status == "warning":
            tags[WARNING_TAG[0]] = WARNING_TAG[1]
        metric["tags"] = tags
        metrics.append(QCMetric.model_validate(metric))
    return metrics
