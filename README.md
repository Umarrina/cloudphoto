# Cloudphoto

Консольная утилита и HTTP-сервис с общей схемой хранения в Yandex Object Storage. Два интерфейса используют один модуль `storage.py`, расположенный в каталоге сервиса. Сохраняйте обе директории на одном уровне. Python 3.12, Bash, GNU/Linux.

## Локальная проверка

~~~bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest -q tests
./cloudphoto-cli/app/cloudphoto --help
~~~

Тесты используют Moto и имитацию ответов HTTP. Облачные ключи для тестов не нужны.

## Подключение хранилища

Создайте приватный бакет метаданных и публичный бакет с HTTPS на одноимённом домене. Статический ключ должен позволять чтение, листинг, запись и удаление объектов. В Bash задайте переменные в текущей сессии из менеджера секретов или через скрытый ввод.

~~~bash
read -rp 'Бакет метаданных > ' META_BUCKET
read -rp 'Бакет снимков > ' PHOTOS_BUCKET
read -rsp 'Идентификатор ключа > ' AWS_ACCESS_KEY_ID
echo
read -rsp 'Секрет > ' AWS_SECRET_ACCESS_KEY
echo
export META_BUCKET PHOTOS_BUCKET AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
export PUBLIC_BASE="https://$PHOTOS_BUCKET"
~~~

Endpoint `https://storage.yandexcloud.net` и регион `ru-central1` зафиксированы в коде. CLI формирует ссылки по PHOTOS_BUCKET. Сервис использует PUBLIC_BASE.

## CLI

~~~bash
C=./cloudphoto-cli/app/cloudphoto
"$C" --add-album "Природа"
"$C" --list-albums
read -rp 'ID альбома > ' A
"$C" --add-photo "$A" "Весна" ./photo.jpg
"$C" --list-photos "$A"
read -rp 'ID фотографии для удаления > ' P
"$C" --delete-photo "$A" "$P"
"$C" --delete-album "$A"
~~~

Для списков разделитель полей — табуляция. Запись и удаление не выводят текст при успехе. Ошибки выводятся в stderr и завершают процесс с ненулевым кодом. Последняя команда удаляет и все другие фотографии выбранного альбома.

## HTTP

~~~bash
docker build -t cloudphoto cloudphoto-service/app
docker run --rm -p 127.0.0.1:8090:8080 \
  -e META_BUCKET -e PHOTOS_BUCKET -e PUBLIC_BASE \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY cloudphoto
~~~

Приложение слушает PORT, по умолчанию 8080. Для POST требуется JSON. Пример во втором терминале:

~~~bash
curl -i http://127.0.0.1:8090/albums -H 'Content-Type: application/json' -d '{"name":"Лето"}'
~~~

| Метод и путь | Вход | Результат |
|---|---|---|
| POST /albums | name | 201, id и name |
| GET /albums | — | 200, albums |
| POST /albums/{id}/photos | photo и url | 201, id, name и link |
| GET /albums/{id}/photos | — | 200, id, name и photos |
| DELETE /albums/{id}/photos/{photo_id} | — | 204 |
| DELETE /albums/{id} | — | 204 |

Идентификаторы имеют формат UUIDv7. Имена сохраняются в UTF-8 по ключам `albums/A` и `photos/A/P`, сами файлы находятся в публичном бакете по ключу `photos/P`. При загрузке по ссылке допускаются публичные HTTP(S)-адреса на портах 80 и 443, JPEG до 16 МиБ. Ошибки имеют вид `{"error":{"code":"NOT_FOUND","message":"Альбом не найден"}}`. Поддержаны коды 400, 404, 415, 500 и 502.

Учебный API не требует авторизации. Открытый доступ позволяет любому клиенту добавить или удалить данные. Размещайте только тестовые фотографии, закрывайте доступ после демонстрации. Операции над двумя бакетами не атомарны. В случае сетевого сбоя или параллельного изменения данных проверьте оба бакета.

[Задание CLI](https://docs.itiscl.ru/cl/2026-2027/fall/development/cloudphoto-cli.html) · [Задание HTTP](https://docs.itiscl.ru/cl/2026-2027/fall/development/cloudphoto-service.html)
