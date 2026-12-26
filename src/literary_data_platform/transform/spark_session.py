"""The Spark session of the project, connected to the object storage.

Spark runs in ``local`` mode inside the ``spark`` container (decision D44): driver and
executor are one process, with as many tasks at a time as ``SPARK_MASTER`` says. The data
lake is read and written with S3A, the Hadoop client for S3, through ``s3a://`` paths.

``make spark-shell`` runs this module with ``python -i``: it opens an interactive Python
with the session in ``spark`` and the address of the bucket in ``lake``. While it is open,
the Spark UI is on http://127.0.0.1:4040.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from literary_data_platform.config import require_env

if TYPE_CHECKING:
    from pyspark.sql import SparkSession


def spark_conf(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Spark settings, from the environment variables that Compose gives to the container.

    The S3 keys are not here: these settings become arguments of the Java command, which
    every process of the container can read. S3A takes the keys from the environment.
    """
    return {
        "spark.master": require_env("SPARK_MASTER", environ),
        # In local mode the driver does all the work, so this is the memory of the job. It
        # must be known before Java starts: changing it in an open session has no effect.
        "spark.driver.memory": require_env("SPARK_DRIVER_MEMORY", environ),
        # Dates and times do not depend on the time zone of the machine.
        "spark.sql.session.timeZone": "UTC",
        "spark.hadoop.fs.s3a.endpoint": require_env("S3_ENDPOINT_URL", environ),
        # SeaweedFS ignores the region, but the AWS client refuses to start without one.
        "spark.hadoop.fs.s3a.endpoint.region": "us-east-1",
        # http://host/bucket/key: the AWS form, http://bucket.host/key, needs a DNS name for
        # every bucket.
        "spark.hadoop.fs.s3a.path.style.access": "true",
        "spark.hadoop.fs.s3a.aws.credentials.provider": (
            "software.amazon.awssdk.auth.credentials.EnvironmentVariableCredentialsProvider"
        ),
        # S3 has no rename, which is how Spark normally publishes its files. With the magic
        # committer every task uploads its files without completing them, and the end of the
        # job completes them all (decision D45). The two classes connect Spark to it.
        "spark.hadoop.fs.s3a.committer.name": "magic",
        "spark.sql.sources.commitProtocolClass": (
            "org.apache.spark.internal.io.cloud.PathOutputCommitProtocol"
        ),
        "spark.sql.parquet.output.committer.class": (
            "org.apache.spark.internal.io.cloud.BindingParquetOutputCommitter"
        ),
    }


def lake_url(environ: Mapping[str, str] | None = None) -> str:
    """Address of the data lake for Spark, such as ``s3a://literary-data-lake``."""
    return f"s3a://{require_env('S3_BUCKET', environ)}"


def spark_session(app_name: str, environ: Mapping[str, str] | None = None) -> SparkSession:
    """Start Spark, or return the session that is already running in this process."""
    # Imported here: PySpark is only in the Spark image, not in the .venv of the project.
    from pyspark.sql import SparkSession

    builder = SparkSession.builder.appName(app_name)
    for name, value in spark_conf(environ).items():
        builder = builder.config(name, value)
    return builder.getOrCreate()


if __name__ == "__main__":
    spark = spark_session("shell")
    lake = lake_url()
