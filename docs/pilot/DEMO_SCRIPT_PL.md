# Scenariusz Demonstracji dla Klienta (Demo Script)

**Czas trwania:** 5–7 minut  
**Cel:** Pokazanie drogi od surowego pliku CSV lub XLSX do przejrzystego raportu zarządczego.  
**Przygotowanie:** organizacja demonstracyjna w kokpicie (tryb `cloud`) albo lokalna instancja (`docker compose up`); plik `data/fixtures/client_export_pl.csv` (dane syntetyczne).

---

### Krok 1: Wprowadzenie problemu (1 min)
- „Większość e-commerce ma dane w plikach CSV/Excel, ale wyciągnięcie marży per produkt i wykrycie transakcji ze stratą wymaga żmudnej pracy analityka lub Excela.”

### Krok 2: Wrzucenie pliku (2 min)
- Pokazujemy surowy plik `data/fixtures/client_export_pl.csv` (polskie nagłówki: „Numer zamówienia”, „Wartość brutto”, „Koszt zakupu”, „Rabat”). Ten sam kreator przyjmie plik `.xlsx` (bez makr).
- Logowanie do kokpitu linkiem z e-maila (bez hasła), ekran **Wgraj plik**.
- Kreator od razu pokazuje rozpoznanie kolumn (zgodność 100 %), liczbę wierszy (15) i podgląd mapowania.
- Wariant dla integratora: ta sama operacja przez API kluczem organizacji: `POST /api/v1/orgs/{id}/uploads` z nagłówkiem `X-API-Key` (przykłady `curl`: `docs/API.md`).

### Krok 3: Wygenerowanie raportu (1 min)
- Start zadania przyciskiem; postęp na żywo („wiersz X z Y”), całość trwa ułamek sekundy (przetwarzanie w pamięci DuckDB).
- Wariant API: `POST /api/v1/orgs/{id}/jobs`, odpowiedź `202`, potem raport pod `.../runs/{run_id}/report`.

### Krok 4: Prezentacja raportu HTML (2 min)
- Raport otwiera się w kokpicie (ramka izolowana); można go pobrać jako HTML, Markdown lub JSON.
- Omówienie sekcji:
  1. **WNIOSEK:** werdykt marży z kwotą, która go uzasadnia (np. „MARŻA WSTĘPNA (W TYM OCZEKUJĄCE)”, gdy w wyniku są
     zamówienia oczekujące).
  2. **Podstawa wniosków:** które kwoty wchodzą do wyniku (zrealizowane, oczekujące, bez statusu), skąd jest koszt
     w wierszach, czy zakres eksportu jest potwierdzony i czego raport nie wnioskuje.
  3. **Metryki zbiorcze:** przychód, koszt, zysk, marża; liczby zamówień sumują się do wszystkich zamówień w pliku.
  4. **Zamówienia stratne i anomalie:** pozycje do sprawdzenia; raport nie twierdzi, że stratę spowodował rabat.
  5. **Tydzień do tygodnia:** tabela tygodni; porównanie i akcje tylko wtedy, gdy plik potwierdza zakres eksportu
     i oba tygodnie są pełne (inaczej dopisek „bez podstawy do wniosków”).
  6. **PRAKTYCZNE WNIOSKI:** fakty z pliku (udział największej kategorii, liczba zwrotów), bez porad o rabatach,
     dostawcach i zwrotach.
- Blok **Sprawdź sam**: skrót SHA-256 pobranego pliku liczony w przeglądarce; plik nie jest wysyłany na serwer.

### Krok 5: Zamknięcie i propozycja pilota (1 min)
- „Możemy uruchomić taki raport dla Twoich danych już od następnego poniedziałku bez żadnych zmian w Twojej strukturze IT.”

---

### Wariant compliance: raport statusu artefaktów (`uksc_evidence`)
Dla klienta zainteresowanego wertykałem compliance (zamiast e-commerce) pokazujemy drugą ścieżkę:
- Uruchomienie lokalnego kolektora `tools/uksc-collector.ps1` na stacji Windows (tylko odczyt) → paczka JSON ze skrótami artefaktów.
- Wgranie paczki trasą v1 (`POST /api/v1/orgs/{org}/uploads`, w selfhost `org=default`) i uruchomienie `uksc_evidence` (`POST .../jobs {"pipeline":"uksc_evidence"}`).
- Omówienie raportu: kontrola → wymóg (UKSC/NIS2) → status → skrót artefaktu, `package_sha256`, sekcja „do poświadczenia ręcznie” oraz zmiany względem poprzedniego runu tej stacji (`diff_vs_previous`).
- Jasny komunikat: to **zapis stanu technicznego artefaktów**, nie ocena prawna ani potwierdzenie zgodności. Pełny przebieg: [`../API.md`](../API.md#status-of-collector-artifacts-uksc_evidence-end-to-end).
