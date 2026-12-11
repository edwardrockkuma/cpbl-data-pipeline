# Airflow image for the release-sync DAG. Build context is the repo root
# (see docker-compose.yml) so db/migrations can be copied in.
# Keep the version in sync with the `airflow` dependency group in pyproject.toml.
FROM apache/airflow:3.4.0-python3.12

ARG AIRFLOW_VERSION=3.4.0

# Install the business-logic package. Pinning apache-airflow in the same pip
# call keeps pip from upgrading or downgrading the Airflow that ships in the image.
COPY --chown=airflow:root pipeline/pyproject.toml /opt/cpbl/pipeline/pyproject.toml
COPY --chown=airflow:root pipeline/cpbl_pipeline /opt/cpbl/pipeline/cpbl_pipeline
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" /opt/cpbl/pipeline

COPY --chown=airflow:root db/migrations /opt/cpbl/db/migrations
COPY --chown=airflow:root pipeline/dags /opt/airflow/dags

ENV CPBL_MIGRATIONS_DIR=/opt/cpbl/db/migrations
