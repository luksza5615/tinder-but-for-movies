# Logowanie Google w Frame

Po tej konfiguracji użytkownik wchodzi na stronę Frame, wybiera konto Google i uzyskuje dostęp do wspólnego profilu filmowego po zatwierdzeniu przez właściciela. Najprostsze wdrożenie udostępnia stronę i FastAPI pod jednym adresem HTTPS na Renderze.

## 1. Przygotuj adres Frame i projekt Supabase

1. W Render Dashboard otwórz istniejący Web Service i skopiuj jego publiczny adres HTTPS. Jeśli frontend jest hostowany osobno, zapisz oba adresy. W polach dotyczących powrotu użytkownika wpisuj adres **frontendu**.
2. Utwórz w Supabase projekt dla Frame. W **Connect** skopiuj **Project URL**, np. `https://<project-ref>.supabase.co`. W **Settings → API Keys** skopiuj **Publishable key** zaczynający się od `sb_publishable_`. To jedyny klucz Supabase potrzebny aplikacji do logowania. [Klucze Supabase](https://supabase.com/docs/guides/api/api-keys)
3. W **Settings → JWT Keys** sprawdź **aktualny klucz podpisujący**. Frame obsługuje asymetryczne ES256 i RS256. Dla nowego projektu wybierz ES256, jeśli panel prosi o wybór. Przy starszym projekcie używającym HS256 przeprowadź migrację do klucza asymetrycznego zgodnie z instrukcją Supabase. [Klucze podpisujące JWT](https://supabase.com/docs/guides/auth/signing-keys)
4. W **Authentication → Sign In / Providers → Google** skopiuj wyświetlany **Callback URL**. Zwykle ma postać `https://<project-ref>.supabase.co/auth/v1/callback`.

## 2. Zarejestruj Frame w Google

1. Otwórz **Google Cloud Console**, utwórz lub wybierz projekt, a następnie przejdź do **Google Auth Platform**. W **Branding** podaj nazwę Frame, adres pomocy i kontakt do właściciela.
2. W **Audience** wybierz **External**, jeśli mają logować się zwykłe konta Google spoza jednej organizacji Workspace. Na etapie **Testing** dodaj adresy testerów. W **Data Access** wybierz podstawowe zakresy tożsamości `openid`, e-mail i profil.
3. W **Clients → Create client → Web application** dodaj w **Authorized JavaScript origins** adres frontendu bez ścieżki, np. `https://twoja-usluga.onrender.com`. W **Authorized redirect URIs** wklej **Callback URL z Supabase** z kroku 1.4.
4. Utwórz klienta i skopiuj **Client ID** oraz **Client Secret**. Sekret wpiszesz wyłącznie w panelu Supabase w następnym kroku. [Instrukcja Google OAuth dla Supabase](https://supabase.com/docs/guides/auth/social-sign-in/auth-google)

## 3. Połącz Google z Supabase

1. W **Authentication → Sign In / Providers → Google** włącz Google, wklej **Client ID** i **Client Secret** i zapisz.
2. W projekcie przeznaczonym dla Frame włącz **Allow new users to sign up**, aby po pierwszym logowaniu powstało konto. Włącz wyłącznie metodę Google. Wyłącz dostawcę Email, pozostałych dostawców i logowanie anonimowe. O dostępie do filmów decyduje osobna lista po stronie FastAPI. [Ustawienia metod logowania](https://supabase.com/docs/guides/auth/general-configuration)
3. W **Authentication → URL Configuration** ustaw **Site URL** na adres frontendu. Do **Redirect URLs** dodaj dokładny adres jego strony głównej z końcowym ukośnikiem, np. `https://twoja-usluga.onrender.com/`. Frame obsługuje powrót na stronie głównej. Dla aplikacji instalowanej dodaj także `frame://login-callback`. [Adresy powrotu](https://supabase.com/docs/guides/auth/redirect-urls)

## 4. Przygotuj trwały zapis filmów

Jeśli Render ma już trwały PostgreSQL pod `DATABASE_URL`, możesz dalej go używać. Jeśli był używany domyślny plik SQLite, a zależy Ci na dotychczasowych danych, wykonaj kopię **przed kolejnym wdrożeniem**. Render Free traci lokalne pliki przy restarcie, ponownym wdrożeniu i uśpieniu. Wspólna lista startuje jako nowy profil. Dotychczasowe listy urządzeń nie są automatycznie publikowane jako wspólne. [Ograniczenia Render Free](https://render.com/docs/free)

Jeśli wybierasz bazę w nowym projekcie Supabase:

1. W ustawieniach **Data API** wyłącz **Enable Data API** przed pierwszym uruchomieniem backendu. Frame łączy się z tabelami przez FastAPI i SQLAlchemy. W tym układzie tabele filmów są dostępne dla aplikacji tylko przez chronione trasy backendu. W projekcie współdzielonym z inną aplikacją przygotuj dla Frame schemat poza listą schematów wystawianych przez Data API i ustaw go jako schemat połączenia użytkownika bazy Frame. [Ochrona tabel w Supabase](https://supabase.com/docs/guides/api/securing-your-api)
2. W **Connect → Session pooler** skopiuj URI PostgreSQL i wstaw hasło użytkownika bazy. Użyj wariantu sesyjnego, zwykle na porcie 5432. Dla SQLAlchemy zamień początek `postgresql://` na `postgresql+psycopg://` i włącz TLS parametrem `sslmode=require`. Znaki specjalne w haśle zakoduj zgodnie z formatem URL. Wynik będzie wartością `DATABASE_URL` na Renderze. Backend przy pierwszym połączeniu utworzy tabele, więc użytkownik bazy musi mieć do tego uprawnienia w docelowym schemacie. [Połączenia z PostgreSQL](https://supabase.com/docs/guides/database/connecting-to-postgres)

## 5. Wdróż kod na Render

1. Umieść zmiany w gałęzi podłączonej do usługi Render. Wdrożenie korzysta z całego repozytorium. Dla Blueprint zsynchronizuj `render.yaml`. Przy ręcznie skonfigurowanym Web Service ustaw **Build Command** na `bash scripts/render-build.sh`, **Start Command** na `uv run --no-sync uvicorn backend.main:app --host 0.0.0.0 --port $PORT` i **Health Check Path** na `/api/health`. Skrypt buduje również stronę Expo.
2. W **Environment** ustaw poniższe wartości. Zachowaj istniejące klucze wyszukiwania filmów `OPENROUTER_API_KEY` i `TMDB_API_KEY`.

   | Zmienna | Wartość i zastosowanie |
   |---|---|
   | `EXPO_PUBLIC_SUPABASE_URL` | Project URL z kroku 1. Frontend i FastAPI muszą wskazywać ten sam projekt. |
   | `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Klucz `sb_publishable_…` z tego projektu. Expo umieści go w publicznym pakiecie aplikacji. |
   | `DATABASE_URL` | Prywatny adres trwałej bazy PostgreSQL z kroku 4. Tylko backend. |
   | `SUPABASE_ALLOWED_USER_IDS` | UUID użytkowników Supabase oddzielone przecinkami. Przy pierwszym wdrożeniu możesz pominąć tę zmienną. Pusta lista blokuje dostęp do filmów wszystkim kontom. |

3. Wybierz **Save, rebuild, and deploy**. Zmiany `EXPO_PUBLIC_*` wymagają przebudowania frontendu. Gdy frontend jest hostowany osobno, ustaw na jego hoście obie publiczne zmienne Supabase oraz `EXPO_PUBLIC_API_URL` z adresem HTTPS API. Na Renderze ustaw również `CORS_ORIGINS` na dokładny origin frontendu bez końcowego ukośnika. Przy wspólnym adresie strony i API pomiń oba dodatkowe ustawienia. [Zmienne środowiskowe Render](https://render.com/docs/configure-environment-variables)
4. Otwórz `/api/health` i sprawdź, czy zwraca `status: ok`. Otwórz stronę główną. Powinien pojawić się przycisk **Continue with Google**.

## 6. Dopuść pierwszą osobę i sprawdź dostęp

1. Na stronie Frame wybierz **Continue with Google**, zaloguj się i wróć do aplikacji. Za pierwszym razem zobaczysz komunikat o braku dostępu do wspólnego profilu. Konto właśnie pojawiło się w Supabase.
2. W **Supabase → Authentication → Users** znajdź osobę po jej adresie e-mail i skopiuj **User UID**. W **Render → Environment** wpisz ten UUID jako `SUPABASE_ALLOWED_USER_IDS`. Przy kolejnych osobach dopisz UUID po przecinku. Zastosuj zmiany do działającego backendu przez **Save and deploy**. Sama zmiana listy uprawnień nie wymaga przebudowy Expo.
3. Wróć do Frame i wybierz **Try again**. Zapisz film. W osobnej przeglądarce zaloguj się drugim dopuszczonym kontem i otwórz **Watchlist**. Powinno pokazać ten sam film. Konto spoza listy powinno otrzymać odmowę. **Sign out** kończy bieżącą sesję. Po odświeżeniu strony ponownie pojawi się ekran logowania.
4. Aby odebrać dostęp, usuń dany UUID ze zmiennej na Renderze i zastosuj zmianę do backendu. FastAPI sprawdza listę przy każdym żądaniu. [Zarządzanie użytkownikami](https://supabase.com/docs/guides/auth/managing-user-data)

## Uruchomienie lokalne i telefony

- **Przeglądarka lokalnie.** Uzupełnij `.env` według `.env.example`. W Supabase dodaj do **Redirect URLs** adres, którego będziesz używać, np. `http://localhost:8000/` dla zbudowanej aplikacji albo `http://localhost:8081/` dla serwera Expo. Dodaj odpowiadający origin do klienta webowego w Google. Zainstaluj zależności i wykonaj polecenia z sekcji **Run locally** w README. Lokalny FastAPI także potrzebuje listy UUID. Backend może tu korzystać z SQLite.
- **Przeglądarka telefonu.** Otwórz adres HTTPS wdrożonej strony. Używa tej samej konfiguracji co przeglądarka komputerowa.
- **Instalowana aplikacja Expo.** Dodaj `frame://login-callback` w Supabase. W środowisku budowania ustaw obie publiczne zmienne Supabase i `EXPO_PUBLIC_API_URL=https://twoja-usluga.onrender.com`. Po `pnpm install` zbuduj i zainstaluj aplikację np. przez `pnpm exec expo run:android` lub na macOS `pnpm exec expo run:ios`. Potrzebujesz odpowiednio skonfigurowanego Android SDK lub Xcode. Użyj buildu aplikacji z jej własnym schematem. Ogólny klient Expo Go nie zarejestruje `frame://` jako adresu powrotu do Frame. Ta implementacja otwiera Google w przeglądarce systemowej i korzysta z tego samego klienta OAuth typu **Web application**. [Expo i OAuth](https://docs.expo.dev/guides/authentication/) · [Mobilne przekierowania Supabase](https://supabase.com/docs/guides/auth/native-mobile-deep-linking)

## Jak działa kod

1. **Start.** `AuthGate` subskrybuje `onAuthStateChange`. `restoreSignIn()` inicjuje klienta, sprawdza zapisaną sesję i obsługuje ewentualny adres powrotu. Przed zalogowaniem ekran nie pobiera listy filmów.
2. **Kliknięcie.** `signInWithGoogle()` używa `signInWithOAuth()` z Google i PKCE S256. SDK zapamiętuje losowy sekret na urządzeniu, a w żądaniu wysyła jego skrót. `openAuthorization()` otwiera stronę logowania.
3. **Powrót.** Google odpowiada na callback Supabase. Supabase odsyła do Frame jednorazowy kod. `finishGoogleSignIn()` sprawdza adres powrotu i wywołuje `exchangeCodeForSession()`. SDK przedstawia kod i zapamiętany sekret, otrzymuje sesję i obsługuje odświeżanie tokenu. W przeglądarce SDK używa lokalnej pamięci strony. W aplikacji natywnej dane sesji są szyfrowane, a klucz znajduje się w SecureStore. [Przepływ PKCE](https://supabase.com/docs/guides/auth/sessions/pkce-flow)
4. **Żądanie do FastAPI.** `AuthGate` otwiera `Frame`. `refresh()` pobiera stan i rekomendacje, a `request()` pobiera aktualny token sesji i dodaje nagłówek `Authorization: Bearer …`. `require_member()` sprawdza podpis kluczem publicznym projektu, wystawcę, odbiorcę, ważność, metodę logowania i UUID na liście dostępu. Zwraca 401 przy braku poprawnej sesji i 403, gdy konto nie dostało dostępu.
5. **Dane i wylogowanie.** `get_default_profile()` znajduje lub tworzy wspólny profil. `lock_default_profile()` porządkuje równoczesne zapisy, aby głos i odpowiadający mu wpis historii trafiły do jednej transakcji. `vote()`, `undo()` i `preferences()` używają tego samego profilu dla wszystkich. `signOut()` kończy bieżącą sesję, a `AuthGate` usuwa ekran z danymi.
