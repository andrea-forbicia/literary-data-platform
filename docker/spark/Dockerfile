# PySpark with the S3A libraries, for the jobs that read and write the data lake (D44).
# Build and run it through Compose: `make spark-shell`.

# --- Jars that pip does not install -------------------------------------------------
# S3A is the Hadoop client for S3. hadoop-aws must have the same version as the Hadoop
# inside PySpark (3.5.0 in Spark 4.2.1), and the AWS SDK the one hadoop-aws was built
# with: they change together with PySpark. spark-hadoop-cloud connects the S3A committers
# to Spark. A download that does not match its checksum stops the build.
FROM scratch AS jars
ADD --chmod=644 --checksum=sha256:66bd9eefb938b1a1657487324b63c13df2d8b17164a1dd24e0ef37b905bc5baa \
    https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/3.5.0/hadoop-aws-3.5.0.jar /jars/
ADD --chmod=644 --checksum=sha256:1d6381a496cd5b4c8e43de005357dd18e83e86d9dfe3527a25a61cf8647e244e \
    https://repo1.maven.org/maven2/org/apache/spark/spark-hadoop-cloud_2.13/4.2.1/spark-hadoop-cloud_2.13-4.2.1.jar /jars/
ADD --chmod=644 --checksum=sha256:4959a9747cbb479c73c3ffbcd479bee5b014f8b2880994585a8693fb9d24675e \
    https://repo1.maven.org/maven2/software/amazon/s3/analyticsaccelerator/analyticsaccelerator-s3/1.3.1/analyticsaccelerator-s3-1.3.1.jar /jars/
ADD --chmod=644 --checksum=sha256:db4b55f24ad1b4e70f17eb1717a4de76a8dadc5a27d764be7c44ff67b2c1c677 \
    https://repo1.maven.org/maven2/software/amazon/awssdk/bundle/2.35.4/bundle-2.35.4.jar /jars/

# --- Image --------------------------------------------------------------------------
# The same Python as the project. The official Spark image has 3.10 (Ubuntu 22.04).
FROM python:3.12.16-slim-trixie

# Spark runs on the Java virtual machine; its start scripts use ps (procps).
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-21-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*

# Only the `spark` dependency group, with the versions of uv.lock: the other packages of
# the project (PyTorch above all) would add gigabytes that no Spark job uses.
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /build
COPY pyproject.toml uv.lock ./
# The cache mount stays on the build machine, not in the image: when uv.lock changes, only
# the new packages are downloaded.
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --only-group spark

COPY --from=jars /jars/ /opt/venv/lib/python3.12/site-packages/pyspark/jars/

# The code is not copied: Compose mounts src/ here, so an edit needs no new build.
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home --uid 1000 spark
USER spark
WORKDIR /app
CMD ["python", "-i", "-m", "literary_data_platform.transform.spark_session"]
