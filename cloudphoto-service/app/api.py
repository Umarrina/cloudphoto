import os

from flask import Flask, request
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

from download import fetch_jpeg
from storage import Gallery, Missing


def fields(*names):
    obj = request.get_json(silent=True)
    if not isinstance(obj, dict):
        raise BadRequest("Нужен объект JSON")
    for key in names:
        if not isinstance(obj.get(key), str) or not obj[key].strip():
            raise BadRequest(f"Поле {key} должно быть непустой строкой")
        try:
            obj[key].encode("utf-8")
        except UnicodeError as exc:
            raise BadRequest("Недопустимый символ в строке") from exc
    return [obj[k] for k in names]


def create_app(gallery=None, download=fetch_jpeg):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 65536
    app.json.ensure_ascii = False
    gallery = gallery or Gallery.from_env(service=True)

    @app.errorhandler(Exception)
    def handle_error(error):
        if isinstance(error, Missing):
            error = NotFound(str(error))
        if isinstance(error, HTTPException):
            code = error.name.upper().replace(" ", "_")
            return {"error": {"code": code, "message": error.description}}, error.code
        # Не отправляем клиенту ни параметры S3, ни трассировку.
        app.logger.error("Ошибка операции (%s)", type(error).__name__)
        return {"error": {"code": "INTERNAL_SERVER_ERROR", "message": "Внутренняя ошибка"}}, 500

    @app.post("/albums")
    def add_album():
        return gallery.add_album(*fields("name")), 201

    @app.get("/albums")
    def albums():
        return {"albums": gallery.albums()}

    @app.post("/albums/<aid>/photos")
    def add_photo(aid):
        gallery.album_name(aid)
        name, url = fields("photo", "url")
        return gallery.add_photo(aid, name, download(url)), 201

    @app.get("/albums/<aid>/photos")
    def photos(aid):
        return gallery.photos(aid)

    @app.delete("/albums/<aid>/photos/<pid>")
    def delete_photo(aid, pid):
        gallery.delete_photo(aid, pid)
        return "", 204

    @app.delete("/albums/<aid>")
    def delete_album(aid):
        gallery.delete_album(aid)
        return "", 204

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
