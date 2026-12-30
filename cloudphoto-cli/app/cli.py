"""Командный интерфейс cloudphoto."""
import mimetypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cloudphoto-service" / "app"))
from storage import BotoCoreError, ClientError, Gallery, Missing

COMMANDS = {
    "--add-album": ("ИМЯ",),
    "--list-albums": (),
    "--add-photo": ("АЛЬБОМ_ID", "ИМЯ", "ПУТЬ"),
    "--list-photos": ("АЛЬБОМ_ID",),
    "--delete-photo": ("АЛЬБОМ_ID", "ФОТО_ID"),
    "--delete-album": ("АЛЬБОМ_ID",),
}


def run(args, gallery=None):
    if args == ["--help"]:
        for flag, params in COMMANDS.items():
            print("cloudphoto", flag, *params)
        return 0
    if not args or args[0] not in COMMANDS or len(args) != 1 + len(COMMANDS[args[0]]):
        print("Проверьте флаг и число аргументов. Справка — cloudphoto --help", file=sys.stderr)
        return 2
    flag, *params = args
    try:
        gallery = gallery or Gallery.from_env()
        if flag == "--add-album":
            gallery.add_album(*params)
        elif flag == "--list-albums":
            for item in gallery.albums():
                print(item["id"], item["name"], sep="\t")
        elif flag == "--add-photo":
            aid, name, filename = params
            path = Path(filename)
            if not path.is_file():
                raise ValueError(f"Файл не найден или указан каталог — {filename}")
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            with path.open("rb") as stream:
                gallery.add_photo(aid, name, stream, mime)
        elif flag == "--list-photos":
            for item in gallery.photos(*params)["photos"]:
                print(item["id"], item["name"], item["link"], sep="\t")
        elif flag == "--delete-photo":
            gallery.delete_photo(*params)
        elif flag == "--delete-album":
            gallery.delete_album(*params)
    except (OSError, ValueError, Missing) as error:
        print(error, file=sys.stderr)
        return 1
    except (ClientError, BotoCoreError) as error:
        code = error.response["Error"]["Code"] if isinstance(error, ClientError) else type(error).__name__
        print(f"Ошибка Object Storage ({code})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
