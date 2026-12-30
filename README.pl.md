# DaaS Engine — automatyczny raport tygodniowy z eksportu sprzedaży

[![CI](https://github.com/emsior/daas-engine/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emsior/daas-engine/actions/workflows/ci.yml)
[![OPSEC](https://github.com/emsior/daas-engine/actions/workflows/opsec.yml/badge.svg?branch=main)](https://github.com/emsior/daas-engine/actions/workflows/opsec.yml)
[![Licencja: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

*[English README →](README.md)*

**Wysyłasz eksport sprzedaży (zamówienia) w CSV/XLSX → dostajesz gotowy raport HTML.
Co tydzień, automatycznie, bez ręcznego składania w Excelu.**

**Stan:** v2.0.0, wydane 30.12.2026 (tag `v2.0.0`; [opis wydania](https://github.com/emsior/daas-engine/releases/tag/v2.0.0), [historia zmian](CHANGELOG.md)).
Domyślny tryb to `selfhost`; kokpit www, logowanie linkiem z e-maila, role w organizacji, cotygodniowe przypomnienia o eksporcie i OAuth 2.1 dla MCP wymagają `DAAS_MODE=cloud`.

Zbudował i rozwija Proch PC z pomocą agentów AI ([jak](docs/PROCESS.md)) · [MIT](LICENSE)

▶ **[Demo wideo — 50 s](docs/daas_demo.mp4)** (bez dźwięku; przepływ selfhost z n8n z v0.3, sprzed kokpitu)

Co liczy: przychód, koszt, marża, średnia wartość zamówienia, zwroty, top produkty i kategorie,
porównanie tydzień do tygodnia, zamówienia stratne i anomalie — plus sekcja **PRAKTYCZNE WNIOSKI**
z obserwacjami z danych (bez porad). Liczby pochodzą wyłącznie z Twojego pliku; nic nie jest generowane „z głowy".

Radzi sobie z realnymi polskimi eksportami: separator `;`, kwoty `1 299,00 zł`, rabaty `30%`,
statusy `Zrealizowane / Zwrot / Anulowane`, kodowanie `cp1250`, nagłówki po polsku i angielsku. Przyjmuje CSV i XLSX (bez makr).

![Raport HTML wygenerowany z pliku klienta (client_export_pl.csv): streszczenie, WNIOSEK „MARŻA WSTĘPNA (W TYM OCZEKUJĄCE)” i sekcja „Podstawa wniosków” z kwotami, które wchodzą do wyniku](docs/demo_report.png)

*Powyżej: raport z przykładowego eksportu sklepu (15 zamówień), od uploadu pliku do gotowego HTML bez ręcznej roboty.*

Kontakt: prochpc@gmail.com

*In short (EN): Weekly KPI reports from CSV/XLSX sales exports. FastAPI + DuckDB engine, Next.js cockpit, REST API and built-in MCP server (OAuth 2.1) for AI assistants.*

<a id="choose-your-path"></a>

## Wybierz ścieżkę

| Ścieżka | Kiedy | Sekcja |
|---|---|---|
| Docker | Masz Dockera: lokalny selfhost z n8n albo cloud na VPS | [Selfhost + n8n](#quickstart--docker-compose-selfhost-with-n8n) · [Cloud na VPS](#quickstart--docker-compose-cloud-one-vps) |
| pip (bez Dockera) | Linux lub macOS, Python 3.11+ (`python3`; na wielu systemach nie ma `python`) | [Python bez Dockera](#quickstart--pip-no-docker) |
| Windows | Python, bez Dockera | [Windows](#windows) |

Każde uruchomienie zaczyna się od `git clone`; pomiń tę linię, jeśli masz już repozytorium.

---

## Co dostajesz

- **Raport tygodniowy z Twojego pliku** — HTML (do wydruku do PDF), Markdown i JSON. Domyślny raport przykładowy jest po polsku.
- **Kokpit** (tryb `cloud`) — logujesz się linkiem z e-maila (bez haseł), wgrywasz plik, widzisz postęp na żywo, otwierasz raport i masz archiwum. Blok **Sprawdź sam** liczy skrót SHA-256 pobranego raportu w przeglądarce; plik nie jest wysyłany na serwer.
- **API** — klucz per organizacja z zakresami, postęp na żywo (SSE), podpisane webhooki. Przykłady: [`docs/API.md`](docs/API.md).
- **Dostęp dla agentów (MCP)** — klienci MCP, np. Claude i ChatGPT, mogą połączyć się przez OAuth 2.1 (tryb `cloud`) albo kluczem API i odpytywać raporty. Zob. [Dostęp dla agentów (MCP)](#dostęp-dla-agentów-mcp).
- **Kolektor artefaktów + raport statusu** — kolektor PowerShell tylko do odczytu (`tools/uksc-collector.ps1`) zbiera ustawienia techniczne stacji Windows do paczki JSON ze skrótami; raport pokazuje kontrolę, wymóg (UKSC/NIS2), status i skrót artefaktu.
- **Twoje dane zostają Twoje** — każda organizacja ma własny katalog danych i własną bazę DuckDB; pliki wygasają po ustawionej retencji; nic nie idzie do dostawcy AI bez Twojej zgody.

Dostawa: uruchamiane przyciskiem w kokpicie, webhookiem n8n albo automatycznie wg harmonogramu. Workflow n8n
(`n8n/daas_workflow.json`, tryb `selfhost`; czyta źródło skonfigurowane na serwerze, nie wgrany plik) zgłasza alert
przy spadku przychodu ≥15% lub marży ≥3 pp tydzień do tygodnia tylko wtedy, gdy raport ma podstawę porównania
(`wow_basis` `ok`: zakres eksportu potwierdzony kolumnami `export_start` i `export_end`, daty RRRR-MM-DD, oraz dwa pełne,
sąsiednie tygodnie ze zweryfikowanymi wierszami). Dostajesz kod źródłowy i workflow — rozwiązanie jest Twoje.
Możesz hostować u siebie (Docker lub `pip`) albo zlecić hosting.

### Dwa tryby, jeden kod (`DAAS_MODE`)

| | `selfhost` | `cloud` |
|---|---|---|
| Dla kogo | wszystko na Twoim serwerze lub komputerze | hosting PPC albo własna usługa dla wielu organizacji |
| Organizacje | jedna (`default`) | wiele, z członkami i rolami |
| Logowanie | jeden klucz instancji (`X-API-Key`) | link z e-maila dla ludzi, klucze API dla maszyn |
| Uruchomienie raportu | `POST /run` (synchronicznie) albo zadania API v1 | zadania API v1 (asynchronicznie, postęp SSE) |
| Kokpit | brak (kokpit wymaga `cloud`) | w zestawie (`web/`) |
| Start | `docker compose up` w katalogu głównym albo `pip` | `deploy/compose.yml` na VPS |

---

<a id="quickstart--docker-compose-cloud-one-vps"></a>

## Uruchomienie — Docker Compose, tryb cloud (jeden VPS)

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
cd deploy
./gen-env.sh --domain raporty.example.com     # tworzy .env z losowymi sekretami (nie nadpisuje istniejącego)
docker compose build
docker compose --profile edge up -d           # api + web + Caddy (TLS)
docker compose exec api python -m app.cli create-org --name "Moja Firma" --owner-email wlasciciel@example.com
./smoke.sh --public https://raporty.example.com --wait 90
```

Logowanie: `https://raporty.example.com/login` i link z e-maila (w `.env` ustaw `DAAS_EMAIL_BACKEND=smtp`; przy wygenerowanym `console` link trafia wyłącznie do pliku w `runtime/outbox/` w wolumenie `runtime`, nie do dziennika).
Instalacja, aktualizacja, rollback, kopie zapasowe i dzielenie VPS z drugą aplikacją: [`deploy/README.md`](deploy/README.md).

### Tryb cloud lokalnie

Bez `--domain` skrypt `gen-env.sh` zapisuje `deploy/.env` dla `localhost` (poczta `console`, ten sam origin przez Caddy). Muszą być wolne porty 80 i 443 (Caddy) oraz 127.0.0.1:3000 i 127.0.0.1:8000 (web, api; zmienisz je przez `DAAS_WEB_PORT` / `DAAS_API_PORT` w `deploy/.env`). Caddy nasłuchuje na portach 80 i 443 na wszystkich interfejsach sieciowych, więc z profilem `edge` instancja jest dostępna także z innych komputerów w Twojej sieci, nie tylko z `localhost`; w sieci, której nie ufasz, użyj wariantu bez Caddy poniżej. `gen-env.sh` nie nadpisuje istniejącego `deploy/.env`: jeśli plik już jest, skrypt wypisuje komunikat i niczego nie zmienia, więc najpierw przenieś stary plik poza repozytorium.

```bash
cd deploy && ./gen-env.sh && docker compose --profile edge up -d --build
docker compose exec api python -m app.cli create-org --name "Demo" --owner-email wlasciciel@example.com
```

Otwórz https://localhost/login (certyfikat z lokalnego CA Caddy, więc przeglądarka pokaże ostrzeżenie) i poproś o link dla e-maila właściciela. Link jest w pliku JSON w outboxie: `docker compose exec api sh -c 'cat /data/runtime/outbox/*.json'` (pole `link`). `create-org` wypisuje też jednorazowy klucz API do API i MCP.

Bez Caddy i TLS: po `./gen-env.sh` ustaw w `deploy/.env` trzy linie (dwie istniejące zmień, trzecią dopisz), uruchom `docker compose up -d --build` (bez profilu `edge`) i otwórz http://127.0.0.1:3000:

```
NEXT_PUBLIC_API_ORIGIN=http://127.0.0.1:8000
DAAS_COCKPIT_ORIGIN=http://127.0.0.1:3000
DAAS_COOKIE_SECURE=false
```

<a id="quickstart--docker-compose-selfhost-with-n8n"></a>

## Uruchomienie — Docker Compose, tryb selfhost (z n8n)

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
cp .env.example .env
chmod 600 .env
```

Przed startem, w `.env` (`chmod 600` zostawia dostęp tylko Twojemu użytkownikowi, bo w pliku będzie klucz):

- ustaw `DAAS_API_KEY` (min. 16 znaków, tylko ASCII; losowy wypisze `openssl rand -hex 24`);
- zmień `APP_HOST=127.0.0.1` na `APP_HOST=0.0.0.0`. Compose przekazuje `.env` do kontenera, a z adresem loopback API słucha tylko wewnątrz kontenera i opublikowany port nie odpowiada. Sam port jest nadal wystawiony wyłącznie na `127.0.0.1` hosta. To ustawienie jest tylko dla Docker Compose: w ścieżce bez Dockera ta sama wartość otworzyłaby API na wszystkich interfejsach hosta.

Na hoście z Linuksem daj też użytkownikowi kontenera (UID 10001) prawo zapisu do katalogu danych: `sudo chown -R 10001 runtime`. Bez tego kontener API restartuje się w pętli z błędem `unable to open database file`. Oba kroki sprawdzone na Linuksie z Docker Engine 29 w dniu 23.12.2026; Docker Desktop na macOS i Windows nie był sprawdzany. Potem uruchom:

```bash
docker compose up --build
```

- API: http://127.0.0.1:8000 (Swagger pod `/docs` tylko z `APP_ENV=dev`)
- n8n: http://127.0.0.1:5678 (login z `.env`: `N8N_BASIC_AUTH_USER` / `N8N_BASIC_AUTH_PASSWORD`)

Import workflow do n8n: **Workflows → Import from file** (pliki są też zamontowane w kontenerze pod `/srv/workflows/`):

- `n8n/daas_workflow.json` — Manual + harmonogram (pon 07:00) → `POST /run` dla obu pipeline'ów → formatowanie → IF `needs_attention` (run nieudany, brak danych, **spadek przychodu ≥15 % tydzień-do-tygodnia lub marży ≥3 pp**, tylko przy `wow_basis` `ok`) → Alert / Digest.
![Workflow n8n: webhook → POST /upload → walidacja → POST /run → odpowiedź z linkiem do raportu](docs/n8n_client_workflow.png)

- `n8n/daas_client_report.json` — webhook `POST /webhook/daas-report` (multipart `file` + `client_name`) → `POST /upload` → `POST /run` → odpowiedź z linkiem do raportu HTML. To jest "przycisk" dla klienta: wysyła plik, dostaje link. Ustaw `DAAS_PUBLIC_URL` w env n8n, jeśli app jest za reverse proxy.
- `n8n/pilot_workflow.json` — harmonogram z bramką `/health`, wpisem logu do Notion i alertem na Slacku przy awarii runu; ustaw zmienne `NOTION_DAAS_DB_ID`, `SLACK_ALERT_CHANNEL` i `DAAS_APP_URL`.

Baza i raporty trafiają na hosta do `./runtime/` (wolumen).

<a id="quickstart--pip-no-docker"></a>

## Uruchomienie — Python bez Dockera

```bash
git clone https://github.com/emsior/daas-engine.git && cd daas-engine
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock && pip install --no-deps -e .
(umask 077; python3 -c 'import fcntl, os, re, secrets; f = open(".env", "a+", encoding="utf-8"); os.fchmod(f.fileno(), 0o600); fcntl.lockf(f, fcntl.LOCK_EX); f.seek(0); re.search("(?im)^ *(export +)?DAAS_API_KEY *=(#| *[^ #\n]).{15,}", f.read()) or f.write("\nDAAS_API_KEY=" + secrets.token_hex(24) + "\n"); f.close()')
python3 -m app.main
```

Czwarta linia tworzy klucz instancji: jedną losową wartość w `.env` (plik jest w `.gitignore`), zapisywaną tylko wtedy, gdy klucza jeszcze tam nie ma; plik jest na ten moment zablokowany, więc dwa pierwsze starty naraz nie dopiszą dwóch kluczy. Zanim cokolwiek zapisze, ta sama linia ustawia plikowi `.env` tryb `600` (czyta go tylko Twój użytkownik), także wtedy, gdy plik już istniał z szerszymi uprawnieniami. Serwer i blok klienta niżej czytają ją stamtąd, więc niczego nie trzeba wypisywać ani kopiować. Wyeksportowany `DAAS_API_KEY` ma pierwszeństwo przed `.env`: w serwerze i w bloku klienta.

`python3 -m app.main` nasłuchuje na `APP_HOST:APP_PORT` (domyślnie `127.0.0.1:8000`); zmienisz to zmiennymi środowiska albo w `.env`. W `selfhost` adres inny niż loopback wymaga `DAAS_API_KEY`. Na Linuksie i macOS interpreter to `python3` (`python` często nie istnieje, dopóki nie ma venv). Powyżej instalowane jest `requirements.lock` (zależności uruchomieniowe). `requirements-dev.lock` dokłada pytest, ruff i pozostałe narzędzia deweloperskie (potrzebne do sekcji Testy) i nie jest potrzebny, żeby powstał raport. Locki instalują się także na Windows (`uvloop` pomija tam marker platformy).

Zostaw terminal z serwerem włączony. W drugim terminalu, z katalogu głównego repozytorium, uruchom blok bash z [tras legacy selfhost](#selfhost-legacy-routes): wgrywa `data/fixtures/client_export_pl.csv`, uruchamia pipeline i zapisuje `report.html`. Lokalny raport nie potrzebuje trybu cloud, kokpitu ani `create-org`; selfhost ma jedną organizację, `default`.

### Windows

Dwie drogi, obie w Windows PowerShell 5.1 albo PowerShell 7. Żadna nie zmienia zasad wykonywania skryptów w systemie.

**Skrypt startowy.** Obejście dotyczy tylko tego jednego procesu:

```powershell
git clone https://github.com/emsior/daas-engine.git; cd daas-engine
powershell -ExecutionPolicy Bypass -File .\URUCHOM_DAAS_PYTHON.ps1
```

Zamiast drugiej linii możesz kliknąć plik prawym przyciskiem i wybrać *Uruchom w programie PowerShell*. Skrypt znajduje Pythona 3.11+, tworzy `.venv`, instaluje zależności deweloperskie, zapisuje losowy `DAAS_API_KEY` w `.env`, uruchamia wszystkie testy (8–10 minut), startuje serwer w zminimalizowanym oknie, wgrywa plik przykładowy i otwiera raport zapisany jako `runtime\demo_report.html`. Brak Pythona: `winget install Python.Python.3.12`.

**Ręcznie, sam serwer.** Polecenia wołają interpreter z `.venv` bezpośrednio, więc nie trzeba odblokowywać `Activate.ps1` (`py -m venv .venv` też działa):

```powershell
git clone https://github.com/emsior/daas-engine.git; cd daas-engine
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
& {
    $lock = New-Object Threading.Mutex($false, 'daas-engine-env'); [void]$lock.WaitOne()  # dwa pierwsze starty naraz nie dopiszą dwóch kluczy
    try {
        if (-not ((Test-Path .env) -and (Select-String -Path .env -Pattern '^\s*(export\s+)?DAAS_API_KEY\s*=(#|\s*[^\s#]).{15,}' -Quiet))) {
            '', (.\.venv\Scripts\python.exe -c "import secrets; print('DAAS_API_KEY=' + secrets.token_hex(24))") | Add-Content -Encoding ascii .env
        }
    } finally { $lock.ReleaseMutex() }
}
.\.venv\Scripts\python.exe -m app.main
```

Zostaw to okno otwarte i w drugim uruchom blok PowerShell z [tras legacy selfhost](#selfhost-legacy-routes). Po skrypcie startowym ten sam blok też działa: serwer nadal pracuje, a klucz jest w `.env`.

n8n bez Dockera: `npx n8n` (Node 18+); w workflow podmień URL `http://app:8000/run` na `http://localhost:8000/run`.

Tryb cloud ze źródeł, w bashu (nie jest potrzebny do lokalnego raportu powyżej): `DAAS_MODE=cloud DAAS_SECRET_KEY=$(openssl rand -hex 32) DAAS_ALLOW_CONSOLE_MAIL=true python3 -m app.main`, kokpit: `cd web && npm ci && npm run build` (szczegóły: [`web/README.md`](web/README.md)). `DAAS_ALLOW_CONSOLE_MAIL=true` jest na próbę: linki logowania trafiają do plików w `runtime/outbox/`, a nie na e-mail. Przy domyślnym `APP_ENV=prod` tryb cloud bez tej zmiennej nie wystartuje na poczcie `console`; wdrożenie produkcyjne ustawia zamiast niej `DAAS_EMAIL_BACKEND=smtp`.

---

## Flow „plik klienta → raport"

Tryb cloud, API v1, trzy wywołania: upload pliku (`POST /api/v1/orgs/{org_id}/uploads`), zadanie z identyfikatorem uploadu (`POST /api/v1/orgs/{org_id}/jobs`, odpowiedź `202`), a po statusie `succeeded` raport tego runu (`GET /api/v1/orgs/{org_id}/runs/{run_id}/report?fmt=html`, także `md` i `json`). Selfhost odpowiada na tych samych trasach dla swojej jedynej organizacji `default`, a kluczem jest wartość `DAAS_API_KEY`. Polecenia `curl` z przykładowymi odpowiedziami są w [`docs/API.md`](docs/API.md#from-file-to-report). [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md) prowadzi jeden przykładowy plik od uploadu do raportu i kończy się blokiem, który na świeżym klonie działa tak, jak jest zapisany (trasy selfhost). Do lokalnego raportu wystarczą krótsze [trasy legacy selfhost](#selfhost-legacy-routes).

### Co tydzień bez klikania

W kokpicie *Ustawienia → Harmonogram i powiadomienia* (albo `PUT /api/v1/orgs/{org_id}/schedule`): cotygodniowe przypomnienie e-mailem o eksporcie (np. poniedziałek 8:00 Europe/Warsaw, pomijane, gdy plik już przyszedł), automatyczne uruchomienie raportu zaraz po wgraniu pliku i e-mail z linkiem do raportu, gdy jest gotowy. Krótka wiadomość może też trafić na czat zespołu (Slack, Microsoft Teams albo dowolny webhook JSON): status, okres danych, skrót raportu i link. W wiadomościach nie ma treści raportu — dane zostają w kokpicie. Szczegóły: [`docs/API.md`](docs/API.md#schedule-and-notifications).

Ekran *Zdrowie danych* (albo `GET /api/v1/orgs/{org_id}/data-health`) mówi, czy raport w przyszły poniedziałek jest bezpieczny: pliki, raporty i błędy tydzień po tygodniu, seria tygodni z raportem i to, co naprawić, z linkiem do właściwego ekranu ([`docs/API.md`](docs/API.md#data-health)).

<a id="selfhost-legacy-routes"></a>

### Trasy legacy (selfhost)

Ten sam silnik, jedna organizacja `default`. To ścieżka lokalnego selfhost (pip, Docker Compose albo skrypt startowy na Windows). Uruchom blok w drugim terminalu, z katalogu głównego repozytorium. Bierze klucz z wyeksportowanego `DAAS_API_KEY`, a gdy go nie ma, z `.env`, w tej samej kolejności co serwer. Z `.env` bierze ostatnią linię `DAAS_API_KEY` i czyta ją tak jak serwer: z `export` albo bez, ze spacjami wokół `=`, w cudzysłowach, z komentarzem po wartości. Wyjątkiem jest odwołanie `${VAR}` w wartości: serwer je rozwija, a blok nie, więc przy takim kluczu wyeksportuj `DAAS_API_KEY` w tym terminalu. Zatrzymuje się na pierwszym błędzie i pobiera raport tego runu, który przed chwilą wykonał. `401` oznacza, że serwer wystartował z innym kluczem niż ten, który widzi ten terminal: wyeksportuj ten sam `DAAS_API_KEY` w obu terminalach albo w żadnym.

Linux i macOS (blok działa w `bash`, także gdy Twoja powłoka to zsh):

```bash
bash -eu <<'SH'
url=http://127.0.0.1:8000
key=${DAAS_API_KEY:-}
# brak wyeksportowanego klucza: ostatnia linia DAAS_API_KEY z .env, czytana tak jak przez serwer
[ -n "$key" ] || key=$(python3 -c '
import re, sys
line = re.compile(r"""\s*(?:export\s+)?(?i:DAAS_API_KEY)\s*=\s*(?:"((?:\\.|[^"\\])*)"\s*(?:#.*)?|\x27((?:\\.|[^\x27\\])*)\x27\s*(?:#.*)?|((?:(?<==)#|[^\s"\x27#]).*?|)(?:\s+#.*)?\s*)""")
key = ""
for m in filter(None, map(line.fullmatch, sys.stdin.read().splitlines())):
    key = m[3] if m[3] is not None else re.sub(r"\\([\\\x27\"])", r"\1", m[1] or m[2] or "")
print(key)' < .env)
api() { printf 'X-API-Key: %s\n' "$key" | curl -fsS -H @- "$@"; }  # nagłówek przez stdin: klucza nie widać na liście procesów

# 1. Upload CSV lub XLSX (zwraca wykryte mapowanie i gotowy run_payload)
upload=$(api -F "file=@data/fixtures/client_export_pl.csv" -F "client_name=Sklep Demo" "$url/upload")
# {"rows":15,"confidence":1.0,"ready":true,"mapping":{"revenue":"Wartość brutto",...},
#  "run_payload":{"pipeline":"ecommerce_demo","upload_id":"<32 znaki hex>","client_name":"Sklep Demo"}}
payload=$(printf '%s' "$upload" | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin)["run_payload"]))')

# 2. Run (synchronicznie). Nieudany run to też HTTP 200, więc sprawdź run_status
run=$(api -H "Content-Type: application/json" -d "$payload" "$url/run")
run_id=$(printf '%s' "$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)
if run["run_status"] != "SUCCESS":
    sys.exit("run " + run["run_status"] + ": " + str(run["error"]))
print(run["run_id"])')

# 3. Pobierz raport tego runu (fmt: html | md | json)
api "$url/reports/run/$run_id?fmt=html" -o report.html
echo "report.html zapisany, run $run_id"
SH
```

Windows PowerShell 5.1 i PowerShell 7 (`curl.exe` jest częścią Windows 10 i 11; samo `curl` to w 5.1 alias polecenia `Invoke-WebRequest`):

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $url = 'http://127.0.0.1:8000'
    $key = $env:DAAS_API_KEY
    if (-not $key) {
        # brak klucza w środowisku: ostatnia linia DAAS_API_KEY z .env, czytana tak jak przez serwer
        $line = '^\s*(?:export\s+)?(?i:DAAS_API_KEY)\s*=\s*(?:"((?:\\.|[^"\\])*)"\s*(?:#.*)?|''((?:\\.|[^''\\])*)''\s*(?:#.*)?|((?:(?<==)#|[^\s"''#]).*?|)(?:\s+#.*)?\s*)$'
        foreach ($text in Get-Content .env) {
            $m = [regex]::Match($text, $line)
            if (-not $m.Success) { continue }
            $key = if ($m.Groups[3].Success) { $m.Groups[3].Value } else { ($m.Groups[1].Value + $m.Groups[2].Value) -replace '\\([\\''"])', '$1' }
        }
    }
    $headers = @{ 'X-API-Key' = $key }

    # 1. Upload. Nagłówek idzie do curl przez stdin, więc klucza nie widać na liście procesów
    # (pusta pierwsza linia przejmuje znacznik BOM, który może dodać PowerShell 5.1)
    $json = '', "X-API-Key: $key" | curl.exe -fsS -H '@-' -F 'file=@data/fixtures/client_export_pl.csv' "$url/upload"
    if ($LASTEXITCODE -ne 0) { throw 'upload nieudany' }
    $payload = ($json | ConvertFrom-Json).run_payload
    $payload.client_name = 'Sklep Demo'

    # 2. Run. Nieudany run to też HTTP 200, więc sprawdź run_status
    $run = Invoke-RestMethod -Method Post -Uri "$url/run" -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ($payload | ConvertTo-Json)
    if ($run.run_status -ne 'SUCCESS') { throw "run $($run.run_status): $($run.error)" }

    # 3. Pobierz raport tego runu
    Invoke-WebRequest -UseBasicParsing -Uri "$url/reports/run/$($run.run_id)?fmt=html" -Headers $headers -OutFile report.html
    "report.html zapisany, run $($run.run_id)"
}
```

Otwórz `report.html` po linii z potwierdzeniem: `xdg-open report.html` (Linux), `open report.html` (macOS) albo `Start-Process report.html` (PowerShell); na serwerze nie ma czego otwierać. Serwer trzyma też najnowszy raport jako `runtime/tenants/default/reports/ecommerce_demo_latest.html` (trasa `/reports/ecommerce_demo/latest`); następny run go zastępuje. Przykładowy plik wraca jako 15 wierszy; polski raport pokazuje wstępną marżę `30,26 %`.

`run_status`: `SUCCESS` / `PARTIAL` (0 rekordów) / `FAILED` (wyjątek — nadal HTTP 200, szczegół w `error`).
`data_status`: `LIVE_DATA` / `MOCK_DATA` / `BLOCKED_MISSING_SECRET` (brak sekretu **i** brak fixture — nie powinno się zdarzyć w repo).

Mapper (`app/sources/csv_mapper.py`): aliasy PL/EN dla `order_id, date, product, category, quantity, revenue, cost, profit, discount, status`; auto-detekcja separatora (`;`/`,`/tab) i kodowania (utf-8/cp1250); liczby `1 299,00 zł` / `1,299.00` / `12,5%`; statusy `Zrealizowane/Wysłane/Zwrot/Anulowane/Oczekujące` → `completed/refunded/cancelled/pending`. Brakujące kolumny są dopełniane (`profit = revenue - cost`, `category = Inne`; bez kolumny statusu wiersze trafiają do wyniku jako niepotwierdzone, bez statusu) i raportowane w polu `generated`; `confidence` mówi, ile z kolumn kluczowych znaleziono w pliku. XLSX przechodzi tę samą ścieżkę po konwersji do CSV (limity: `docs/pilot/INPUT_REQUIREMENTS_PL.md`).

---

## Dostęp dla agentów (MCP)

Klienci MCP (np. Claude, ChatGPT, Codex czy Gemini) mogą używać DaaS Engine jak narzędzia: API ma wbudowany serwer MCP pod `POST /mcp` (Streamable HTTP, bezstanowy, odpowiedzi JSON). Łączysz go kluczem API organizacji w nagłówku `Authorization: Bearer <klucz>` i prosisz zwykłym językiem: „wgraj ten eksport, policz raport i powiedz, co spadło". 13 narzędzi obejmuje upload (tekst CSV albo plik XLSX), runy (opcjonalnie za wybrany okres), raporty, weryfikację hasha, status artefaktów i zużycie — zawsze w organizacji klucza; raporty są też dostępne jako zasoby MCP, a w trybie `cloud` klienci MCP, np. Claude i ChatGPT, mogą połączyć się przez OAuth 2.1 zamiast kluczem.

```bash
claude mcp add --transport http daas https://raporty.example.com/mcp --header "Authorization: Bearer $KEY"
```

Treść raportu pochodzi z plików klienta: dla agenta to dane, nie polecenia. Konfiguracja innych klientów, limity i bezpieczeństwo: [`docs/MCP.md`](docs/MCP.md).

---

## Architektura

Jeden proces FastAPI, control plane (konta, klucze, zadania, audyt; SQLite + Alembic) i data plane (katalog `runtime/tenants/<org_id>/` z własnym plikiem DuckDB, uploadami i raportami). Diagram, tryby, wykonawca zadań: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

```
app/
  api/         routes.py (legacy, selfhost), v1/ (organizacje, klucze, uploady, zadania, runy, webhooki)
  control/     control plane: modele, migracje, tenancy, executor zadań, webhooki
  core/        config.py (Pydantic Settings), auth, limity, upload_guard, import XLSX, redakcja, observability
  storage/     duckdb_client.py (schemat, upsert, odczyt runów)
  sources/     cs2_source.py, ecommerce_source.py, csv_mapper.py, uksc_source.py (LIVE → fixture fallback)
  transforms/  cs2_transform.py, ecommerce_transform.py, uksc_transform.py (pandas)
  reporting/   generator.py (HTML + Markdown + JSON), narracja
  pipelines/   runner.py (orkiestracja, kontrakt "nigdy nie rzuca")
web/           kokpit Next.js 16
deploy/        compose, Caddyfile, gen-env.sh, backup.sh, restore.sh, smoke.sh
data/fixtures/ dane przykładowe (syntetyczne)
n8n/           workflowy
runtime/       dane i raporty (wolumen, gitignore)
tests/         testy offline
```

Trzy pipeline'y na jednym silniku (ta sama baza, ten sam kontrakt API):

| pipeline | domena | metryki | źródło LIVE | fallback |
|---|---|---|---|---|
| `cs2_demo` | esports statistics (portfolio) | win rate, K/D, rating, ADR, HS%, form score, breakdown map | FACEIT Data API (`FACEIT_API_KEY` + `FACEIT_PLAYER_NICKNAME`) | `data/fixtures/cs2_matches.json` |
| `ecommerce_demo` | e-commerce B2B | zamówienia, przychód, koszt, zysk, marża %, AOV, zamówienia stratne, anomalie, top kategorie/produkty | Apify dataset (`APIFY_TOKEN` + `APIFY_DATASET_ID`), własny CSV/XLSX (`ECOMMERCE_CSV_PATH`) albo upload klienta | `data/fixtures/ecommerce_orders.csv` |
| `uksc_evidence` | kolektor artefaktów + raport statusu (UKSC/NIS2) | kontrole techniczne stacji Windows zmapowane na wymogi UKSC, status i skrót artefaktu każdej kontroli, `package_sha256` | paczka JSON z `tools/uksc-collector.ps1` | `data/fixtures/uksc/host_compliant.json` |

**Zasada nr 1: brak klucza nie jest błędem.** Pipeline automatycznie przełącza się na fixtures i oznacza wynik jako `MOCK_DATA`. Wszystko działa od pierwszego uruchomienia bez żadnego sekretu źródłowego.

**Zasada nr 2: plik klienta zamiast integracji.** Upload przyjmuje eksport sprzedaży w CSV lub XLSX, mapuje kolumny eksportu sprzedaży na jeden schemat zamówień (aliasy nagłówków PL/EN, opisane wyżej przy mapperze) i zwraca gotowy payload. Wynik = `LIVE_DATA`, raport HTML pod linkiem. Demo dla klienta: 2 requesty, zero kodu.

Przepływ jednego runu: `source.fetch()` → zapis surowych rekordów do DuckDB (klucz `(run_id, id)`, idempotentnie) → `transform()` → `ReportGenerator.write()` → metadane runu do tabeli `runs` → wynik `RunResult`.

n8n **nie wykonuje** Pythona (żadnego `Execute Command`) — wyłącznie `HTTP Request`. Dzięki temu app można podmienić na cokolwiek bez ruszania workflow.

---

## Sekrety i fallback

Pełna lista zmiennych z wartościami domyślnymi: [`docs/DEPLOY.md`](docs/DEPLOY.md) i [`.env.example`](.env.example).

| zmienna | używana przez | brak → |
|---|---|---|
| `DAAS_API_KEY` | tryb `selfhost`: nagłówek `X-API-Key` | trasy chronione odpowiadają `401`, start poza loopbackiem odmówiony |
| `DAAS_SECRET_KEY` | tryb `cloud`: podpis sesji i webhooków (min. 32 znaki) | start odmówiony |
| `FACEIT_API_KEY` (+ `FACEIT_PLAYER_NICKNAME`) | `cs2_demo` | fixture `cs2_matches.json`, `MOCK_DATA` |
| `APIFY_TOKEN` (+ `APIFY_DATASET_ID`) | `ecommerce_demo` | `ECOMMERCE_CSV_PATH` jeśli ustawiony, inaczej fixture `ecommerce_orders.csv`, `MOCK_DATA` |
| `LIQUIPEDIA_USER_AGENT` | zarezerwowane | ignorowane |
| `DISCORD_WEBHOOK_URL` | `notify=true` w `/run` | powiadomienie pominięte, run OK |
| `ANTHROPIC_API_KEY` + zgoda (`DAAS_LLM_NARRATIVE` / ustawienie organizacji) | streszczenie wykonawcze w raporcie | deterministyczny szablon (`narrative_source: TEMPLATE`) |

Błąd sieci przy LIVE (timeout, 401, zmiana schematu API) również kończy się fallbackiem na fixture — pipeline nie wywraca się z powodu źródła. Powód jest zawsze w `source_detail`.

---

## Metryki

### CS2 (`cs2_demo`)
- **win_rate** — % meczów wygranych (remis nie liczy się jako wygrana).
- **kd_ratio** — suma killi / suma śmierci.
- **avg_rating** — średni rating meczowy (HLTV 2.0-like; dla FACEIT liczony aproksymacją z KPR/DPR/ADR).
- **avg_adr** — średni damage per round.
- **hs_pct** — % killi headshotem.
- **form_score (0-100)** — ważona forma z ostatnich 5 meczów, ostatni mecz waży najwięcej (waga 0.6ⁿ). Składowe: 35% rating (cap 1.6), 25% K/D (cap 2.0), 20% ADR (cap 120), 20% wynik. Kalibracja: rating 1.0 / K/D 1.0 / ADR 75 / WR 50% ≈ 50 pkt.
- **form_trend** — `UP`/`FLAT`/`DOWN`: różnica średniego ratingu drugiej połowy okna vs pierwszej (próg ±0.05).
- **map_breakdown** — mecze, WR, rating, ADR, K/D per mapa; `best_map`/`worst_map` po WR, potem ratingu.

### E-Commerce (`ecommerce_demo`)
- Do P&L liczą się statusy `completed` i `pending`; `refunded`/`cancelled` są raportowane, ale wykluczone z przychodu.
- **revenue_total / cost_total / profit_total**, **margin_pct** = profit / revenue.
- **avg_order_value**, **avg_discount_pct**.
- **loss_orders** — zamówienia z `profit < 0` (posortowane od najgorszego).
- **anomalies** — typy: `NEGATIVE_PROFIT` (zysk < 0), `DEEP_DISCOUNT` (rabat ≥ 25%), `MARGIN_OUTLIER` (marża < mediana − 2·MAD w kategorii), `REVENUE_OUTLIER` (przychód > Q3 + 1.5·IQR).
- **top_categories** — przychód, zysk, marża, udział w przychodzie; **top_products** — top 5 po przychodzie.
- **weekly** (v0.3) — agregacja per tydzień ISO (pon–nd): zamówienia, przychód, zysk, marża, AOV, liczba dni z danymi.
- **wow** (v0.3) — ostatni tydzień vs poprzedni: delta przychodu %, zysku %, marży (pp), zamówień; flaga `partial_week`, gdy ostatni tydzień jest niepełny. `null`, gdy w pliku jest mniej niż 2 tygodnie. **wow_basis** mówi, czy porównanie ma podstawę: `ok` albo kod pierwszego niespełnionego warunku (`no_comparison`, `export_coverage_unconfirmed`, `weeks_not_adjacent`, `non_positive_revenue`, `partial_week`, `last_week_not_range_end`, `unverified_data`). W odpowiedzi `POST /run` pola `metrics.wow`, `metrics.wow_basis` i `metrics.weeks_in_data`; IF w n8n zgłasza alert tylko przy `wow_basis` `ok` i `partial_week` równym `false`. W raporcie linia tydzień do tygodnia stoi pod sekcją „Podstawa wniosków”; bez podstawy ma dopisek „bez podstawy do wniosków”, a PRAKTYCZNE WNIOSKI nie zawierają wtedy zmian tydzień do tygodnia.

Raport Markdown kończy się sekcją **PRAKTYCZNE WNIOSKI**: fakty z pliku; zmiany tydzień do tygodnia tylko przy `wow_basis` `ok`, bez wniosku o przyczynie; bez porad o rabatach, dostawcach i zwrotach.

### Streszczenie (narrative)
Raport zaczyna się od 3-5 zdań streszczenia. Domyślnie pisze je deterministyczny szablon z policzonych metryk (`narrative_source: TEMPLATE`). Streszczenie przez model (`NARRATIVE_MODEL`, domyślnie `claude-sonnet-4-5`) jest **opt-in**: wymaga zgody (`DAAS_LLM_NARRATIVE=true` w trybie `selfhost`, ustawienie organizacji `llm_narrative` w trybie `cloud`) oraz `ANTHROPIC_API_KEY`; sam klucz niczego nie włącza. Raport `ecommerce_demo` z danych klienta (`LIVE_DATA`) zawsze używa szablonu, niezależnie od zgody: model pisze tylko dla danych przykładowych i pozostałych pipeline'ów. Zasada: **LLM nie liczy** — dostaje policzone metryki i ma je tylko opisać; treść nie jest weryfikowana z danymi, więc czytaj ją jak szkic. Raport oznacza takie streszczenie jako wygenerowane przez model (`narrative_source: LLM`).

### Raport HTML
Samodzielny plik (inline CSS, bez zależności zewnętrznych), otwiera się z dysku, z maila, drukuje do PDF (Ctrl+P). Dla każdego runu: `runtime/reports/<pipeline>_<ts>_<id>.html` + `<pipeline>_latest.html`.

Język raportu: dla organizacji z locale `en` po angielsku jest tylko tytuł, a tabele danych mają w nagłówkach surowe nazwy pól (`week_start`, `margin_pct`); nazwy sekcji, WNIOSEK, tabela metryk zbiorczych, PRAKTYCZNE WNIOSKI, streszczenie z szablonu oraz nagłówek i stopka HTML zostają po polsku. Raport `uksc_evidence` jest tylko po polsku.

---

## Dodanie nowego pipeline'u

1. `app/sources/<x>_source.py` — klasa z `fetch(force_mock) -> SourceResult` (LIVE → fixture).
2. `app/transforms/<x>_transform.py` — `transform_<x>(records) -> Metrics` (Pydantic).
3. Tabela w `SCHEMA_SQL` + metoda `write_<x>` w `duckdb_client.py`.
4. Wpis w `PIPELINES` i gałąź w `PipelineRunner.run`.
5. Renderer Markdown w `reporting/generator.py`.

Kontrakt API i workflow n8n nie zmieniają się.

---

## Testy

```bash
pytest                                  # backend, offline
cd web && npm test && npm run e2e       # kokpit: testy jednostkowe; e2e wymaga API w trybie cloud (web/README.md)
```

CI działa przy każdym pull requeście i każdym pushu na main ([Actions](https://github.com/emsior/daas-engine/actions)): ponad 2 600 testów Pythona na Python 3.11–3.13, PostgreSQL, Playwright w trzech silnikach (Chromium, Firefox, WebKit), build Dockera i skanery bezpieczeństwa. Szczegółowo (`.github/workflows/ci.yml`): pytest na Python 3.11/3.12/3.13, testy control plane na prawdziwym PostgreSQL (blokady wierszy, migracje), smoke API przez curl, skanery (gitleaks, semgrep, zizmor, pip-audit), kokpit (eslint, tsc, vitest, build), testy end-to-end Playwright w Chromium, Firefoksie i WebKicie, Lighthouse (mobile), build obrazów Docker (API i kokpit) wraz ze smoke w kontenerze. Opcjonalne hooki pre-commit (gitleaks, `.pre-commit-config.yaml`) i zadanie `security` (gitleaks) wykrywają wycieki sekretów; wymagany check `OPSEC` blokuje merge, gdy trafi reguła słownictwa albo prywatności.

Historyczna, ręczna lista kontrolna z v0.x (wrzesień 2026): [docs/history/VALIDATION.md](docs/history/VALIDATION.md). Historia zmian: [CHANGELOG.md](CHANGELOG.md). Proces pracy z agentami AI: [docs/PROCESS.md](docs/PROCESS.md) (po angielsku).

## Dokumentacja

[`docs/API.md`](docs/API.md) · [`docs/MCP.md`](docs/MCP.md) · [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/DEPLOY.md`](docs/DEPLOY.md) · [`deploy/README.md`](deploy/README.md) · [`docs/SECURITY.md`](docs/SECURITY.md) · [`docs/DPA_v1_PL.md`](docs/DPA_v1_PL.md) · materiały pilota: [`docs/pilot/`](docs/pilot) · przykład krok po kroku, od eksportu sprzedaży do raportu (po angielsku): [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md)

---

Kontakt: prochpc@gmail.com · https://prochpc.pl
