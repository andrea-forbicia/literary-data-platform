import pytest

from literary_data_platform.config import MissingSettingError
from literary_data_platform.transform.spark_session import lake_url, spark_conf

ENVIRON = {
    "SPARK_MASTER": "local[2]",
    "SPARK_DRIVER_MEMORY": "1g",
    "S3_ENDPOINT_URL": "http://seaweedfs:8333",
    "S3_ACCESS_KEY_ID": "key-id",
    "S3_SECRET_ACCESS_KEY": "very-secret",
    "S3_BUCKET": "lake",
}


def test_settings_come_from_the_environment():
    conf = spark_conf(ENVIRON)

    assert conf["spark.master"] == "local[2]"
    assert conf["spark.driver.memory"] == "1g"
    assert conf["spark.hadoop.fs.s3a.endpoint"] == "http://seaweedfs:8333"
    assert lake_url(ENVIRON) == "s3a://lake"


def test_s3_keys_are_not_in_the_settings():
    # The settings end up in the command line of the Java process.
    assert not {"key-id", "very-secret"} & set(spark_conf(ENVIRON).values())


@pytest.mark.parametrize("name", ["SPARK_MASTER", "SPARK_DRIVER_MEMORY", "S3_ENDPOINT_URL"])
def test_missing_setting_is_an_error(name):
    with pytest.raises(MissingSettingError, match=name):
        spark_conf({**ENVIRON, name: ""})
