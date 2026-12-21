# Rozszerzenie katalogu filmów

Plan wdrożono lokalnie. Rewizja Alembic `002` rozszerza schemat. Zobacz [instrukcję migracji](../README.md#database-migrations) i [obsługę katalogu](plan-katalogu-tmdb.md). Poniżej zachowano założenia projektowe.

## Zakres

Obejmujemy bazę, import TMDB, eksport SQL i API. Interfejs pozostaje bez zmian. Pobieramy oferty dla Polski, niezależnie od filtrów wyboru filmów. Odświeżamy dane ręcznie i przy każdym ponownym imporcie filmu. Nie dodajemy harmonogramu.

Punktem wyjścia jest `catalogue_movies`. W sprawdzonym lokalnym `frame.db` wszystkie 1000 filmów ma już popularność. Na każdej bazie pobieramy faktyczną listę ID, również filmów nieaktywnych, które mogą nadal występować na listach użytkowników. Pomijamy zapisane oddzielnie wyniki wyszukiwania z `discovered_movies`.

## 1. Schemat i Alembic

1. Dodać Alembic do zależności projektu. W konfiguracji użyć `Base.metadata` i istniejącej obsługi `DATABASE_URL` z `backend/db.py`. Przygotować pierwszą rewizję odtwarzającą obecny schemat i drugą rozszerzającą katalog.
2. Na pustej bazie wykonać `uv run alembic upgrade head`. Na istniejącej najpierw wykonać kopię i porównać schemat z rewizją bazową. Tylko przy zgodności oznaczyć bazę przez `alembic stamp <rewizja_bazowa>`, potem wykonać aktualizację. Dla częściowego schematu po starszym eksporcie SQL najpierw uzgodnić brakujące obiekty. Sprawdzić docelowy adres bazy przed każdym krokiem.
3. Zastąpić automatyczne `create_all` w API i importerze jawną migracją przed uruchomieniem. Uwzględnić lokalny start, Render oraz przygotowanie baz testowych. Obsłużyć niezgodną wersję czytelnym komunikatem. Migracje nie wymagają klucza TMDB ani połączenia z TMDB.

| Zmiana | Dane i ograniczenia |
| --- | --- |
| `catalogue_movies` | Dodać opcjonalne `title_pl`, `overview_pl`, `tagline_pl` oraz `metadata_checked_at` i `popularity_checked_at` w UTC. Zachować obecne teksty i pole `popularity` z indeksem. |
| `catalogue_movie_origins` | Klucz główny z `movie_id` i `country_code`. Każdy kraj z `origin_country` jako osobny dwuliterowy kod. Nie wyprowadzać kraju z języka ani lokalizacji firm produkcyjnych. |
| `vod_providers` | ID platformy z TMDB jako klucz, nazwa i opcjonalne `logo_path`. |
| `catalogue_movie_vod_markets` | Klucz z `movie_id` i `market`, data udanego sprawdzenia w UTC oraz opcjonalny link TMDB. Wiersz bez ofert oznacza, że TMDB nie zwróciło ofert dla rynku. Brak wiersza oznacza brak udanego sprawdzenia. |
| `catalogue_movie_vod_offers` | Klucz z `movie_id`, `market`, `provider_id`, `access_type`. Klucze obce do rekordu rynku filmu i platformy. Jedna platforma może oferować kilka modeli jednocześnie. |

Wszystkie relacje filmowe wskazują na ID katalogu. Na początku zapisujemy wyłącznie rynek `PL`. Modele dostępu to abonament (`flatrate`), bezpłatny (`free`), z reklamami (`ads`), wypożyczenie (`rent`) i zakup (`buy`). Nieznane typy raportować do sprawdzenia.

## 2. Jeden mechanizm pobierania danych

W `backend/tmdb.py` wydzielić pobieranie po ID i wspólną normalizację danych dla obu ścieżek. W pilotażu sprawdzić, czy szczegóły filmu z `append_to_response=credits,translations,watch/providers` zwracają komplet sekcji. Pomijać zbędne sekcje przy odświeżaniu. Jeśli łączenie zapytań nie obsługuje którejś sekcji, pobrać ją osobno. Zachować obecne ograniczenie tempa i ponawianie żądań.

- Wybrać tłumaczenie `pl-PL`. Normalizować każde pole niezależnie. Pusty tekst to `NULL`. Nie kopiować tekstu bazowego jako polskiego tłumaczenia. Proponowana zasada przy odświeżaniu to zachowanie wcześniejszego tłumaczenia, jeśli źródło przestało je zwracać, i odnotowanie tego w raporcie.
- Popularność pobierać ze szczegółów po ID, aby obie ścieżki działały bez ponownego wyszukiwania. Wartość zero jest poprawna. Zmiana popularności może zmienić kolejność rekomendacji.
- Po poprawnej odpowiedzi VOD zastąpić oferty tylko dla danego filmu i rynku, także gdy poprawny zbiór jest pusty. Brak sekcji, błędna struktura lub awaria nie mogą usunąć ofert ani przesunąć daty sprawdzenia. Analogicznie chronić kraje pochodzenia. Walidować zgodność ID.

## 3. Istniejące filmy i nowe importy

Proponowana komenda do uzupełniania bazy i późniejszych aktualizacji będzie obsługiwać trzy podstawowe tryby.

```sh
uv run --env-file .env python -m scripts.refresh_catalogue --limit 20 --dry-run
uv run --env-file .env python -m scripts.refresh_catalogue --missing-only
uv run --env-file .env python -m scripts.refresh_catalogue --dynamic
```

- Pierwsze uruchomienie sprawdza próbkę bez zapisu. Drugie uzupełnia niesprawdzone sekcje według znaczników czasu. Brak polskiego tagline’u po udanym sprawdzeniu nie powinien powodować ciągłych ponowień. Trzecie odświeża VOD i popularność wszystkich filmów. Bez flag odświeżać komplet rozszerzonych danych. Dodać wybór pojedynczego ID i `--resume`.
- Przetwarzać stabilną listę ID w małych partiach. Pobierać dane poza transakcją, zapisywać poprawne wyniki w krótkich transakcjach i zapamiętywać postęp po zatwierdzeniu. Raportować błędy z ID do ponowienia, w tym 404. Nie usuwać filmów ani nie zmieniać `active`, `imported_at`, głosów, gatunków i profili.
- W `scripts/import_catalogue.py` wzbogacać każdy wynik przed publikacją. Zachować dotychczasową atomową publikację całej partii i obsługę `--resume`. Wersjonować plik postępu, aby starszy format nie nadpisał nowych danych. Rozróżnić brak tłumaczenia od awarii pobrania. Po niewyjaśnionej awarii wymaganej sekcji wstrzymać publikację i umożliwić wznowienie. Dopasować wielkość partii do liczby parametrów SQL.

## 4. Eksport i API

- Rozszerzyć `scripts/export_catalogue.py`, `--sql` i `--sql-only`. Zachować eksport aktywnych filmów oraz samodzielny skrypt dla pustego katalogu. Dla istniejącego schematu wymagać uprzedniej migracji. Uogólnić zapis na klucze złożone. W jednej transakcji zapisać filmy i platformy, potem relacje. Chronić nowsze dane przed starszym eksportem, nie usuwać ofert spoza eksportowanych par film–rynek. Powtórzenie pliku nie tworzy duplikatów.
- Rozszerzyć `movie_cards` w `backend/catalogue.py` o `title_pl`, `overview_pl`, `tagline_pl`, `origin_countries`, `popularity` i `vod`. Zachować dotychczasowe pola. Dla każdego rynku w `vod` zwracać datę sprawdzenia, link, źródło JustWatch i listę platform z tablicami modeli dostępu. Pobierać relacje zbiorczo dla całej listy ID. Dla kart spoza katalogu dopuścić brak nowych danych.
- Zaktualizować typ odpowiedzi w `src/api.ts` bez zmian widoków. W dokumentacji API wskazać obowiązek oznaczenia JustWatch przy prezentacji ofert. Ujednolicić README i poprzedni plan katalogu z rzeczywistym zachowaniem importera, który pozostawia filmy spoza partii bez zmian.

## 5. Kryteria odbioru

1. Na kopii SQLite i testowym PostgreSQL sprawdzić instalację od zera oraz migrację starszego schematu. Porównać ID, aktywność filmów, głosy i listy przed i po operacji.
2. Przetestować koprodukcję, niepełne tłumaczenie, kilka modeli jednej platformy, zniknięcie oferty, pusty rynek, błędy 404/429/5xx oraz przerwanie i wznowienie zadania.
3. Porównać dane tego samego filmu po nowym imporcie, odświeżeniu i dwukrotnym wykonaniu eksportu w PostgreSQL. Potwierdzić zachowanie innych filmów i rynków.
4. Sprawdzić API na kartach rekomendacji i listach użytkowników. Zmierzyć liczbę zapytań przy większej liczbie kart.
5. Po pilotażu na 20 filmach uzupełnić pełną bazę. Podać liczbę sprawdzonych filmów, dostępność każdego tłumaczenia osobno, liczbę filmów z ofertami PL i bez nich oraz ID z błędami. Sukces pobrania i kompletność danych źródłowych mierzyć oddzielnie.

## Dokumentacja

[Alembic i migracje danych](https://alembic.sqlalchemy.org/en/latest/cookbook.html#data-migrations-general-techniques) · [TMDB — szczegóły](https://developer.themoviedb.org/reference/movie-details) · [Tłumaczenia](https://developer.themoviedb.org/reference/movie-translations) · [Łączenie zapytań](https://developer.themoviedb.org/docs/append-to-response) · [Oferty i obowiązek wskazania JustWatch](https://developer.themoviedb.org/reference/movie-watch-providers)
