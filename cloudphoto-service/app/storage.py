"""Единая схема ключей S3 для CLI и HTTP."""
import os
from contextlib import closing, suppress
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from uuid6 import uuid7


class Missing(LookupError):
    pass


def required(name):
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Не задана переменная {name}")
    return value


def valid_id(value):
    try:
        uid = UUID(value)
        return uid.version == 7 and str(uid) == value
    except ValueError:
        return False


class Gallery:
    def __init__(self, client, meta, public, base):
        self.s3 = client
        self.meta = meta
        self.public = public
        self.base = base.rstrip("/")

    @classmethod
    def from_env(cls, *, service=False):
        meta, public = required("META_BUCKET"), required("PHOTOS_BUCKET")
        base = required("PUBLIC_BASE") if service else f"https://{public}"
        client = boto3.client(
            "s3", endpoint_url="https://storage.yandexcloud.net", region_name="ru-central1",
            aws_access_key_id=required("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=required("AWS_SECRET_ACCESS_KEY"),
            config=Config(
                signature_version="s3v4", s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                connect_timeout=4, read_timeout=10, retries={"total_max_attempts": 2},
            ),
        )
        return cls(client, meta, public, base)

    def _read(self, prefix, uid, label):
        if not valid_id(uid):
            raise Missing(label)
        try:
            obj = self.s3.get_object(Bucket=self.meta, Key=prefix + uid)
        except ClientError as error:
            if error.response["Error"]["Code"] in {"NoSuchKey", "NotFound", "404"}:
                raise Missing(label) from error
            raise
        with closing(obj["Body"]) as stream:
            return stream.read().decode("utf-8")

    def _name(self, key, name):
        self.s3.put_object(Bucket=self.meta, Key=key, Body=name.encode("utf-8"),
                           ContentType="text/plain; charset=utf-8")

    def _ids(self, prefix):
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.meta, Prefix=prefix)
        for page in pages:
            for item in page.get("Contents", []):
                uid = item["Key"][len(prefix):]
                if valid_id(uid):
                    yield uid

    def album_name(self, aid):
        return self._read("albums/", aid, "Альбом не найден")

    def add_album(self, name):
        aid = str(uuid7())
        self._name(f"albums/{aid}", name)
        return {"id": aid, "name": name}

    def albums(self):
        rows = ({"id": aid, "name": self.album_name(aid)} for aid in self._ids("albums/"))
        return sorted(rows, key=lambda row: row["name"])

    def _photo(self, pid, name):
        return {"id": pid, "name": name, "link": f"{self.base}/photos/{pid}"}

    def photos(self, aid):
        title = self.album_name(aid)
        prefix = f"photos/{aid}/"
        rows = [self._photo(pid, self._read(prefix, pid, "Фотография не найдена"))
                for pid in self._ids(prefix)]
        return {"id": aid, "name": title, "photos": sorted(rows, key=lambda row: row["name"])}

    def add_photo(self, aid, name, body, mime="image/jpeg"):
        self.album_name(aid)
        pid = str(uuid7())
        key = f"photos/{pid}"
        self.s3.put_object(Bucket=self.public, Key=key, Body=body, ContentType=mime)
        try:
            self._name(f"photos/{aid}/{pid}", name)
        except Exception:
            # При сбое записи имени стараемся не оставить доступный по ссылке файл.
            with suppress(ClientError, BotoCoreError):
                self.s3.delete_object(Bucket=self.public, Key=key)
            raise
        return self._photo(pid, name)

    def _remove_pair(self, aid, pid):
        self.s3.delete_object(Bucket=self.public, Key=f"photos/{pid}")
        self.s3.delete_object(Bucket=self.meta, Key=f"photos/{aid}/{pid}")

    def delete_photo(self, aid, pid):
        self.album_name(aid)
        self._read(f"photos/{aid}/", pid, "Фотография не найдена")
        self._remove_pair(aid, pid)

    def delete_album(self, aid):
        self.album_name(aid)
        # Сначала дочитываем страницы, чтобы удаление не меняло выборку в процессе.
        for pid in list(self._ids(f"photos/{aid}/")):
            self._remove_pair(aid, pid)
        self.s3.delete_object(Bucket=self.meta, Key=f"albums/{aid}")
