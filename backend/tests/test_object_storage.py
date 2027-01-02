from io import BytesIO

import pytest

from app import object_storage


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, **kwargs):
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "Body": kwargs["Body"], "ContentType": kwargs["ContentType"],
            "Metadata": kwargs.get("Metadata", {}),
        }
        return {"ETag": '"fake-etag"'}

    def get_object(self, **kwargs):
        item = self.objects[(kwargs["Bucket"], kwargs["Key"])]
        return {"Body": BytesIO(item["Body"]), "ContentType": item["ContentType"]}

    def delete_object(self, **kwargs):
        self.objects.pop((kwargs["Bucket"], kwargs["Key"]), None)


def test_r2_upload_download_delete(monkeypatch):
    fake = FakeS3()
    monkeypatch.setenv("R2_BUCKET_NAME", "test-bucket")
    monkeypatch.setattr(object_storage, "get_r2_client", lambda: fake)

    object_storage.upload_object("tenant/doc/original.txt", b"hello", "text/plain", "abc")
    contents, content_type = object_storage.download_object("tenant/doc/original.txt")
    assert contents == b"hello"
    assert content_type == "text/plain"

    object_storage.delete_object("tenant/doc/original.txt")
    assert ("test-bucket", "tenant/doc/original.txt") not in fake.objects


def test_r2_requires_bucket_configuration(monkeypatch):
    monkeypatch.delenv("R2_BUCKET_NAME", raising=False)
    with pytest.raises(object_storage.ObjectStorageConfigurationError):
        object_storage.get_bucket_name()


def test_r2_startup_configuration_requires_all_credentials(monkeypatch):
    monkeypatch.setenv("R2_ACCOUNT_ID", "account")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "access")
    monkeypatch.delenv("R2_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.setenv("R2_BUCKET_NAME", "documents")

    with pytest.raises(object_storage.ObjectStorageConfigurationError, match="R2_SECRET_ACCESS_KEY"):
        object_storage.check_r2_configuration()


def test_r2_startup_configuration_rejects_insecure_endpoint(monkeypatch):
    monkeypatch.setenv("R2_ACCOUNT_ID", "account")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "access")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("R2_BUCKET_NAME", "documents")
    monkeypatch.setenv("R2_ENDPOINT_URL", "http://example.invalid")

    with pytest.raises(object_storage.ObjectStorageConfigurationError, match="HTTPS"):
        object_storage.check_r2_configuration()
