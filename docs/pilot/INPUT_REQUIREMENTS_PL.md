# Wymagania dotyczące Danych Wejściowych (Input Requirements)

DaaS Engine obsługuje elastyczne formaty plików, jednak aby raport był w 100% precyzyjny, zalecamy spełnienie poniższych wytycznych:

### 1. Formaty plików
- Obsługiwane rozszerzenia: `.csv` i `.xlsx`. Plik w innym formacie (`.xls`, `.tsv`, `.txt`) zapisz najpierw jako CSV albo XLSX.
- Kodowanie CSV: UTF-8 lub Windows-1250 (auto-detekcja); separator `;`, `,` lub tabulator.
- **CSV:** do 10 MiB i 100 000 wierszy danych.
- **XLSX:** do 10 MiB, do 200 000 wierszy i 256 kolumn. Skoroszyt bez makr (plik `.xlsm` i skoroszyty z makrami są odrzucane), z osadzonymi obiektami też nie. Gdy skoroszyt ma kilka arkuszy, wskaż arkusz z danymi (pole `sheet` w API). Formuły nie są liczone: odczytywane są zapisane wartości.
- Pilot przewiduje pliki do 25 MB. Plik większy niż 10 MiB operator przetwarza lokalnie na instancji pilota albo prosi o podział na części.
- Paczka z lokalnego kolektora artefaktów (`.json`, pipeline `uksc_evidence`): do 5 MiB, zgodna ze schematem kolektora.

### 2. Wymagane informacje w wierszach
Plik powinien zawierać co najmniej informacje o:
- **Identyfikatorze zamówienia** (np. `ID`, `Numer`, `Order ID`, `Nr zamowienia`): jeden wiersz na zamówienie. Powtórzony albo pusty numer wśród wierszy przyjętych do importu odrzuca cały plik bez zapisu. Wiersz pominięty za brak daty albo przychodu (np. wiersz „Razem” albo pusty wiersz z samymi separatorami) pliku nie odrzuca, ale zakres eksportu (`export_start`/`export_end`) zostaje wtedy niepotwierdzony.
- **Dacie transakcji** (dowolny format daty, np. `2024-03-01`, `01.03.2024`, `01/03/2024`).
- **Przychodzie / Wartości sprzedaży** (kwota brutto lub netto, np. `1299.00`, `1 299,00 zł`).

### 3. Zalecane informacje opcjonalne (dla pełnych metryk P&L)
- **Koszt własny towaru (COGS / Zakup):** pozwala wyliczyć marżę kwotową i procentową. Wiersz bez kosztu i zysku nie jest liczony jako koszt zero: jeśli jest zrealizowany, oczekujący albo pochodzi z pliku bez kolumny statusu, zysk i marża wyniku są nieokreślone. Zwrot, anulowane zamówienie i nierozpoznany status są poza wynikiem.
- **Rabat:** procentowy (np. `10%`) lub kwotowy.
- **Produkt / Kategoria:** umożliwia stworzenie zestawienia TOP produktów i TOP kategorii.
- **Status zamówienia:** pozwala odfiltrować zwroty i anulowania. Rozpoznawane wartości (wielkość liter, polskie znaki
  i spacje nie mają znaczenia):
  - zrealizowane: `Zrealizowane`, `Opłacone`, `Zapłacone`, `Wysłane`, `Dostarczone`, `Zakończone`, `Completed`, `Paid`,
    `Shipped`, `Delivered`, `Done`, `OK`;
  - oczekujące (w wyniku, ale wniosek tylko wstępny): `Oczekujące`, `W trakcie`, `Nowe`, `Nieopłacone`, `Pending`,
    `Processing`, `New`, `Unpaid`, `Open`;
  - zwroty (poza wynikiem): `Zwrot`, `Zwrócone`, `Reklamacja`, `Refunded`, `Returned`;
  - anulowane (poza wynikiem): `Anulowane`, `Odrzucone`, `Cancelled`, `Failed`.

  Inna albo pusta wartość to status nierozpoznany: wiersz jest poza wynikiem i pokazany osobno, a wniosek brzmi
  „MARŻA NIEZWERYFIKOWANA”. Bez kolumny statusu przychód jest pokazany jako niepotwierdzony, a wniosek jako warunkowy.
- **Zakres eksportu:** kolumny `export_start` i `export_end` z datami `RRRR-MM-DD`, takimi samymi w każdym wierszu, potwierdzają, że plik obejmuje cały okres. Zakres jest potwierdzony tylko wtedy, gdy żaden wiersz nie został pominięty przy imporcie (także wiersz „Razem” albo pusty wiersz), początek nie jest późniejszy niż koniec, a każda sprzedaż mieści się w zakresie.
  Porównanie tydzień do tygodnia ma podstawę, gdy dodatkowo dwa ostatnie tygodnie (pon.–niedz.) leżą w całości w zakresie, sąsiadują ze sobą, zakres kończy się w niedzielę ostatniego z nich, oba mają dodatni przychód, plik ma kolumnę statusu, w tych tygodniach nie ma zamówień oczekujących ani o nierozpoznanym statusie, a wiersze w wyniku mają koszt. Eksport miesiąca, który nie kończy się w niedzielę (np. 1–30 listopada 2026), nie daje więc porównania. Bez tych warunków raport pokazuje zmiany tydzień do tygodnia z dopiskiem „bez podstawy do wniosków” i bez alertu o spadku.

### 4. Czego nie wysyłać
Dane transakcyjne wystarczą. Nie dołączaj imion, nazwisk, adresów, telefonów, adresów e-mail ani numerów kart konsumentów (zob. `SECURITY_SCOPE_PL.md`, sekcja 2).
