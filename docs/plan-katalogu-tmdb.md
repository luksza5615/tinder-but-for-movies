# Frame — katalog filmów z TMDB

Katalog w bazie zastąpił plik demonstracyjny. Import działa jako osobne polecenie. FastAPI odczytuje dane przy każdym żądaniu, więc po publikacji wystarczy odświeżyć karty. Nie wykonujemy migracji starych danych. Głosy bez dostępnej karty są pomijane na listach i podczas cofania operacji.

## Pierwsze załadowanie i odświeżanie

W pliku `.env` ustaw serwerowy `TMDB_API_KEY` w wersji v3. Importer i aplikacja muszą wskazywać tę samą bazę. Domyślnie jest to lokalny SQLite w `frame.db`. Dla PostgreSQL ustaw `DATABASE_URL`. Przed importem lub uruchomieniem API wykonaj [migracje Alembic](../README.md#database-migrations). Dla istniejącej bazy bez numeru rewizji najpierw sprawdź zgodność schematu z rewizją `001`.

Najpierw można pobrać 20 filmów bez zapisu, a następnie opublikować cały katalog.

```sh
uv run --env-file .env python -m scripts.import_catalogue --limit 20 --dry-run
uv run --env-file .env python -m scripts.import_catalogue --limit 1000 --language en-US
```

**Import dodaje nowe filmy i aktualizuje istniejące po ID TMDB.** Pozostałe filmy zachowują swój status. Po przerwaniu importu użyj tych samych parametrów oraz `--resume`.

```sh
uv run --env-file .env python -m scripts.import_catalogue --limit 1000 --language en-US --resume
```

[Importer](../scripts/import_catalogue.py) zapisuje postęp w `.cache/tmdb-import.json`. Uruchomienie kolejnego importu bez `--resume` rozpoczyna nowy przebieg. W jednym katalogu projektu uruchamiaj jeden import naraz. Stan publikacji sprawdzisz przez `GET /api/health` w polu `catalogue_size`.

## Odświeżanie filmów po ID

Polecenie bez parametrów aktualizuje polskie teksty, kraje pochodzenia, popularność i dostępność VOD w Polsce. Uwzględnia też nieaktywne filmy. Nie zmienia daty importu ani statusu filmu.

```sh
uv run --env-file .env python -m scripts.refresh_catalogue --limit 20 --dry-run
uv run --env-file .env python -m scripts.refresh_catalogue --missing-only
uv run --env-file .env python -m scripts.refresh_catalogue --dynamic
uv run --env-file .env python -m scripts.refresh_catalogue --movie-id 11
```

`--missing-only` uzupełnia niesprawdzone sekcje. `--dynamic` aktualizuje popularność i oferty. Po przerwaniu powtórz polecenie z `--resume`. Program zapisuje wyniki partiami po 20 filmów. Błąd pobierania zachowuje poprzednie dane filmu. Brak ofert w poprawnej odpowiedzi usuwa stare oferty dla Polski. Brak tłumaczenia zachowuje poprzedni niepusty tekst.

## Wdrożenie z istniejącego katalogu

[Skrypt eksportu](../scripts/export_catalogue.py) odczytuje lokalny plik SQLite bez wywołań TMDB i zapisuje skrypt PostgreSQL w kodowaniu UTF-8.

```sh
uv run python -m scripts.export_catalogue
```

1. W Render sprawdź, do której bazy PostgreSQL prowadzi `DATABASE_URL` usługi. Do połączenia ze swojego komputera użyj danych połączenia zewnętrznego do tej samej bazy. Upewnij się, że pracujesz w schemacie aplikacji.
2. Otwórz `exports/frame-catalogue.sql` w kliencie SQL i wykonaj cały skrypt w jednej sesji. Możesz to zrobić przed publikacją kodu lub po niej. Wcześniejszy import pozwala uniknąć pustej talii. Gdy tabele już istnieją, skrypt pomija ich tworzenie.
3. Po wdrożeniu porównaj wynik `active_movies` z polem `catalogue_size` pod `/api/health`. Odśwież Discover. Jeżeli import zakończył się błędem, wycofaj otwartą transakcję poleceniem `ROLLBACK`, usuń przyczynę i ponów wykonanie całego pliku.

Przed wykonaniem eksportu na docelowej bazie aplikacji uruchom migracje Alembic. Eksport obejmuje aktywne filmy, gatunki, tłumaczenia, kraje pochodzenia i oferty VOD. Aktualizuje wyłącznie identyfikatory obecne w pliku. Zachowuje pozostałe filmy, profile, głosy, historię i wyniki Screenward. Kopia SQL pozostaje poza Git.

## Przepływ danych

1. [Klient TMDB](../backend/tmdb.py) pobiera [gatunki](https://developer.themoviedb.org/reference/genre-movie-list) oraz kolejne strony [Discover Movie](https://developer.themoviedb.org/reference/discover-movie) według popularności. Uwzględnia premiery do dnia rozpoczęcia importu i wyklucza pozycje oznaczone jako `adult` lub `video`. Po dojściu do [limitu 500 stron](https://developer.themoviedb.org/docs/errors) dzieli zakres dat premier, jeżeli potrzeba więcej filmów.
2. Dla unikalnych ID [szczegóły filmu](https://developer.themoviedb.org/reference/movie-details) z `append_to_response=credits,translations,watch/providers` dostarczają też tłumaczenia i oferty. Rynek PL i tłumaczenia pl-PL są niezależne od filtrów wyszukiwania. Przy prezentacji ofert należy wskazać źródło JustWatch.
3. Importer aktualizuje rekordy według ID TMDB i ich powiązania w jednej transakcji. Błąd pobierania lub transakcji pozostawia poprzedni katalog.
4. [FastAPI](../backend/main.py) korzysta z [zapytań SQLAlchemy](../backend/catalogue.py). Expo otrzymuje gotowe [karty Movie](../src/api.ts). Plakaty pobiera z CDN. Wyszukiwanie tekstowe nadal korzysta z Screenward.

## Model danych

[Modele SQLAlchemy](../backend/db.py) są wspólne dla importera i API.

| Tabela | Pola i reguły |
| --- | --- |
| `catalogue_movies` | `id` = TMDB ID jako klucz główny bez autonumeracji, `title`, `release_date`, `rating`, `vote_count`, `runtime`, `popularity`, `overview`, `tagline`, `director`, `cast`, `poster_path`, `backdrop_path`, `active`, `imported_at`. Indeks na `(active, popularity, id)`. |
| `genres` | TMDB ID i unikalna nazwa zgodna z preferencjami Frame. Zachować nazwę `Sci-Fi` dla `Science Fiction`. |
| `catalogue_movie_genres` | Klucze obce do filmu i gatunku, klucz główny `(movie_id, genre_id)`, indeks `(genre_id, movie_id)`. |

Tabela `discovered_movies` przechowuje karty z wyszukiwarki. Przy tym samym ID listy i ranking korzystają z danych katalogowych. Samo wyszukanie tytułu nie włącza go do rekomendacji.

## Odczyt i testy

- `GET /api/state` zwraca gatunki, liczbę aktywnych filmów, preferencje i decyzje konta. `PUT /api/preferences` weryfikuje nazwy gatunków w bazie.
- `GET /api/recommendations?limit=20` wyklucza ocenione filmy, uwzględnia gatunki, czas trwania i ocenę. Domyślny limit czasu wynosi 240 minut. Filmy o nieznanym czasie trwania odpadają przy filtrowaniu. Bez głosów decyduje popularność, później punktacja gatunków i ocena. Limit odpowiedzi wynosi od 1 do 50 kart.
- Po cofnięciu głosu [UI](../App.tsx) wysyła `prefer_id`. Film trafia na początek przed zastosowaniem limitu, o ile nadal kwalifikuje się do rekomendacji.
- [Testy importera](../backend/tests/test_import_catalogue.py) używają kontrolowanych odpowiedzi HTTP. [Testy API](../backend/tests/test_api.py) korzystają z tymczasowych baz SQLite lub wydzielonych schematów w PostgreSQL po ustawieniu `TEST_POSTGRES_URL`. Polecenia testowe znajdują się w [README](../README.md#verify).
