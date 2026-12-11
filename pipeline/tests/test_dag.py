"""Structure tests for the Airflow DAG (requires the `airflow` dependency group).

These deliberately import Airflow at module level: if Airflow is missing the
tests fail loudly instead of being skipped.
"""

import os
from pathlib import Path
import tempfile

# Airflow writes config and logs under AIRFLOW_HOME on import; keep that out of
# the user's home directory. Must happen before the first airflow import.
os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp(prefix="cpbl-airflow-home-"))
# Airflow 3.4 dropped DagBag(include_examples=...); examples are governed by
# this setting alone, so pin it off to parse only our dags folder.
os.environ["AIRFLOW__CORE__LOAD_EXAMPLES"] = "False"

import pytest  # noqa: E402

from airflow.dag_processing.dagbag import DagBag  # noqa: E402

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"
DAG_ID = "rebas_release_sync"


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS_DIR))


def test_dag_imports_without_errors(dagbag):
    assert dagbag.import_errors == {}
    assert DAG_ID in dagbag.dags


def test_dag_task_order(dagbag):
    dag = dagbag.dags[DAG_ID]
    downstream = {t.task_id: t.downstream_task_ids for t in dag.tasks}
    assert downstream == {
        "list_releases": {"diff_against_ingested"},
        "diff_against_ingested": {"ingest_asset"},
        "ingest_asset": {"refresh_stats"},
        "refresh_stats": set(),
    }
    # One asset at a time: the same game can appear in two assets and the
    # newer published_at must win, so mapped ingests must not overlap.
    assert dag.get_task("ingest_asset").max_active_tis_per_dag == 1


def test_dag_schedule_and_catchup(dagbag):
    dag = dagbag.dags[DAG_ID]
    assert dag.schedule == "@daily"
    assert dag.catchup is False
    assert dag.max_active_runs == 1
