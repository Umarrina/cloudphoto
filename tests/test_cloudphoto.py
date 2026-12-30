"""Ни одна проверка не требует реальных ключей или сетевого доступа."""
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import boto3
import pytest
import urllib3
from moto import mock_aws
from uuid6 import uuid7

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / path / "app") for path in ("cloudphoto-service", "cloudphoto-cli")]
from api import create_app
from cli import run
from storage import Gallery
import download

A, B = "private-test", "photos.test.example"
JPEG = b"\xff\xd8\xff\xe0sample\xff\xd9"


@pytest.fixture
def gallery(monkeypatch):
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        for bucket in [A, B]:
            s3.create_bucket(Bucket=bucket)
        yield Gallery(s3, A, B, f"https://{B}/")


@pytest.fixture
def api(gallery):
    return create_app(gallery, lambda url: JPEG).test_client()


def objects(gallery, bucket):
    return sorted(item["Key"] for item in gallery.s3.list_objects_v2(Bucket=bucket).get("Contents", []))


def test_cli_round_trip(gallery, tmp_path, capsys):
    def cli(*args):
        assert run(list(args), gallery) == 0
        out, err = capsys.readouterr()
        assert err == ""
        if not args[0].startswith("--list"):
            assert out == ""
        return out
    assert cli("--list-albums") == ""
    name = "  Времена года  "
    cli("--add-album", name)
    aid, title = cli("--list-albums").removesuffix("\n").split("\t")
    assert UUID(aid).version == 7 and name == title
    assert cli("--list-photos", aid) == ""
    file = tmp_path / "img.jpg"
    file.write_bytes(JPEG)
    for _ in range(2):
        cli("--add-photo", aid, "Лето.jpg", str(file))
    rows = cli("--list-photos", aid).splitlines()
    assert len(rows) == 2
    pid, label, link = rows[0].split("\t")
    assert label == "Лето.jpg" and UUID(pid).version == 7
    assert link == f"https://{B}/photos/{pid}"
    assert f"photos/{aid}/{pid}" in objects(gallery, A)
    assert f"photos/{pid}" in objects(gallery, B)
    cli("--delete-photo", aid, pid)
    assert len(cli("--list-photos", aid).splitlines()) == 1
    assert f"photos/{pid}" not in objects(gallery, B)
    cli("--delete-album", aid)
    assert not objects(gallery, A) and not objects(gallery, B)


@pytest.mark.parametrize("args", [[], ["--unknown"], ["--add-album"], ["--list-albums", "a"],
                                  ["--delete-photo", "a"], ["--list-photos", "404"],
                                  ["--add-photo", "a", "b", "missing.jpg"]])
def test_cli_errors(args, gallery, capsys):
    assert run(args, gallery) != 0
    out, err = capsys.readouterr()
    assert not out and err


def test_wrapper():
    binary = BASE / "cloudphoto-cli/app/cloudphoto"
    result = subprocess.run([binary, "--help"], capture_output=True, text=True, check=True)
    assert len(result.stdout.splitlines()) == 6 and not result.stderr


def test_env(monkeypatch):
    for k in ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "META_BUCKET", "PHOTOS_BUCKET"]:
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ValueError):
        Gallery.from_env()
    for k, v in zip(["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "META_BUCKET", "PHOTOS_BUCKET"],
                    ["testing", "testing", A, B]):
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PUBLIC_BASE", "https://cdn.example/")
    client = Gallery.from_env()
    assert client.s3.meta.endpoint_url == "https://storage.yandexcloud.net"
    assert client.s3.meta.region_name == "ru-central1"
    assert client.base == "https://" + B
    assert Gallery.from_env(service=True).base == "https://cdn.example"


def test_api_round_trip(api, gallery):
    assert api.get("/albums").json == {"albums": []}
    titles = ["Я", "А", "А"]
    for title in titles:
        response = api.post("/albums", json={"name": title})
        assert response.status_code == 201
        assert response.json["name"] == title and UUID(response.json["id"]).version == 7
    albums = api.get("/albums").json["albums"]
    assert [row["name"] for row in albums] == sorted(titles)
    assert len({row["id"] for row in albums}) == 3
    album = albums[0]
    path = "/albums/" + album["id"]
    for name in ["Б", "  А"]:
        r = api.post(path + "/photos", json={"photo": name, "url": "https://example.org/a.jpg"})
        assert r.status_code == 201
        pid = r.json["id"]
        assert r.json == {"name": name, "id": pid, "link": f"https://{B}/photos/{pid}"}
        obj = gallery.s3.get_object(Bucket=B, Key=f"photos/{pid}")
        assert obj["ContentType"] == "image/jpeg" and obj["Body"].read() == JPEG
    listing = api.get(path + "/photos")
    assert listing.status_code == 200 and listing.json["name"] == album["name"]
    assert [p["name"] for p in listing.json["photos"]] == ["  А", "Б"]
    other = "/albums/" + albums[1]["id"]
    assert api.delete(other + "/photos/" + pid).status_code == 404
    for target in [path + "/photos/" + pid, path]:
        r = api.delete(target)
        assert r.status_code == 204 and not r.data
        assert api.delete(target).status_code == 404
    assert not objects(gallery, B)
    assert len(objects(gallery, A)) == 2


def test_cli_and_api_share_storage(gallery, api, capsys):
    run(["--add-album", "Весна"], gallery)
    album = api.get("/albums").json["albums"][0]
    assert album["name"] == "Весна"
    result = api.post(f"/albums/{album['id']}/photos", json={"photo": "Цветы", "url": "https://example.org"})
    run(["--list-photos", album["id"]], gallery)
    assert result.json["link"] in capsys.readouterr().out


@pytest.mark.parametrize("body", [b"{", b"[]", b"{}", b'{"name":0}', b'{"name":" "}', b'{"name":null}'])
def test_bad_request(api, body):
    r = api.post("/albums", data=body, content_type="application/json")
    assert r.status_code == 400 and r.json["error"]["code"] == "BAD_REQUEST"


def test_missing(api):
    path = "/albums/" + str(uuid7())
    for r in [api.delete(path), api.get(path + "/photos"), api.post(path + "/photos", json={}),
              api.delete(path + "/photos/" + str(uuid7()))]:
        assert r.status_code == 404 and r.json["error"]["code"] == "NOT_FOUND"


def test_pagination(gallery, monkeypatch):
    original = gallery.s3.get_paginator
    def small_pages(name):
        pager = original(name)
        paginate = pager.paginate
        pager.paginate = lambda **kw: paginate(**kw, PaginationConfig={"PageSize": 1})
        return pager
    monkeypatch.setattr(gallery.s3, "get_paginator", small_pages)
    for name in ["Б", "А"]:
        aid = gallery.add_album(name)["id"]
    assert len(gallery.albums()) == 2
    for name in ["3", "2", "1"]:
        gallery.add_photo(aid, name, JPEG)
    assert len(gallery.photos(aid)["photos"]) == 3
    gallery.delete_album(aid)
    assert not objects(gallery, B) and len(objects(gallery, A)) == 1


def test_rollback(gallery, api, monkeypatch):
    aid = gallery.add_album("Осень")["id"]
    def fail(*args):
        raise RuntimeError("internal detail")
    monkeypatch.setattr(gallery, "_name", fail)
    r = api.post(f"/albums/{aid}/photos", json={"photo": "а", "url": "https://example.org"})
    assert r.status_code == 500 and "internal detail" not in r.text and not objects(gallery, B)


@pytest.mark.parametrize("status,mime,data,expected", [
    (200, "image/jpeg; charset=binary", JPEG, 201),
    (200, "text/html", b"<html>", 415),
    (200, "image/jpeg", b"html", 415),
    (404, "image/jpeg", b"", 502),
    (301, "text/plain", b"", 400),
    (0, "", b"", 502),
])
def test_download(status, mime, data, expected, gallery, monkeypatch):
    api = create_app(gallery).test_client()
    aid = gallery.add_album("А")["id"]
    pool = MagicMock()
    pool.__enter__.return_value = pool
    response = pool.urlopen.return_value
    response.status = status
    response.headers = {"Content-Type": mime, "Location": "file:///invalid"}
    response.stream.return_value = [data]
    if not status:
        pool.urlopen.side_effect = urllib3.exceptions.HTTPError("timeout")
    monkeypatch.setattr(download.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 0, "", ("1.1.1.1", 443))])
    monkeypatch.setattr(download.urllib3, "HTTPSConnectionPool", lambda *a, **k: pool)
    r = api.post(f"/albums/{aid}/photos", json={"photo": "а", "url": "https://example.org"})
    assert r.status_code == expected
    if expected != 201:
        assert r.json["error"]["message"] and not objects(gallery, B)


@pytest.mark.parametrize("url", ["file:///etc/hosts", "bad", "http://127.0.0.1/", "http://[::1]/", ""])
def test_invalid_url(url, gallery):
    api = create_app(gallery).test_client()
    aid = gallery.add_album("А")["id"]
    r = api.post(f"/albums/{aid}/photos", json={"photo": "а", "url": url})
    assert r.status_code == 400
