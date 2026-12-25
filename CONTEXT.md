# TGE RDN

Dostawca danych o cenach energii elektrycznej z polskiej giełdy (TGE RDN) i o koszcie zakupu energii przez gospodarstwo domowe. Odbiorcą danych jest system EMS (Sauron), który na ich podstawie wykonuje wszystkie obliczenia i decyzje.

## Language

### Rynek i umowa

**Sprzedawca**:
Firma sprzedająca energię odbiorcy; wyznacza cenę energii i opłaty handlowe.
_Avoid_: dealer (tylko jako nazwa klucza w konfiguracji), retailer

**Dystrybutor**:
Operator sieci (OSD) dostarczający energię; wyznacza stawki dystrybucyjne zależne od strefy czasowej i opłaty stałe.
_Avoid_: DSO, operator (bez kontekstu)

**Taryfa dynamiczna**:
Taryfa sprzedawcy, w której cena energii w danej godzinie wynika z ceny TGE powiększonej o opłatę sprzedawcy.
_Avoid_: cena giełdowa (jako nazwa taryfy)

**Marża sprzedawcy**:
Opłata sprzedawcy naliczana od każdej kWh i doliczana do ceny TGE w taryfie dynamicznej (u Pstryka „opłata za obsługę”).
_Avoid_: opłata handlowa, exchange fee (poza nazwą klucza w konfiguracji)

**Opłata handlowa**:
Stała miesięczna opłata sprzedawcy, niezależna od zużycia.
_Avoid_: marża, opłata za obsługę

**Cena TGE**:
Godzinowa cena netto energii z TGE RDN (Fixing I), w PLN/MWh, przed jakimikolwiek opłatami, podatkami i tarczą.
_Avoid_: cena giełdowa brutto, price (bez kwalifikatora)

**Płaska cena weekendowa**:
Cechuje parę taryf, w której przez całą sobotę i niedzielę obowiązuje jedna najtańsza stawka dystrybucji i jedna najtańsza, stała cena energii.
_Avoid_: płaska taryfa (nie odróżnia strefy weekendowej od jednej stawki przez cały tydzień)

**Płaska stawka dystrybucji**:
Jedna stawka dystrybucji za kWh obowiązująca we wszystkich godzinach danej doby, niezależnie od ceny energii u sprzedawcy.

**Płaska cena zakupu energii**:
Jedna cena energii u sprzedawcy obowiązująca we wszystkich godzinach danej doby, bez dystrybucji. Może wynikać z taryfy statycznej lub z transformacji cen przez tarczę.
_Avoid_: płaska cena łączna (nie oznacza stałej stawki dystrybucji)

### Tarcza

**Tarcza**:
Umowny mechanizm sprzedawcy dynamicznego, który ogranicza średnią ważoną zużyciem cenę energii netto za okres rozliczeniowy do progu tarczy; nie obejmuje dystrybucji. U jednych sprzedawców działa domyślnie, u innych wymaga aktywacji.
_Avoid_: cena maksymalna, cap, gwarancja ceny, CrozmMAX

**Próg tarczy**:
Cena energii netto (bez dystrybucji), powyżej której średnia za okres jest obniżana przez tarczę; zależna od sprzedawcy i umowy klienta.
_Avoid_: limit, cena maksymalna

**Opłata za tarczę**:
Dodatkowa stała miesięczna opłata pobierana przez sprzedawcę za tarczę, doliczana do opłaty handlowej (np. Tauron); u części sprzedawców wynosi zero.
_Avoid_: opłata handlowa tarczy (sugeruje, że zastępuje opłatę handlową)

**Transformacja cen przez tarczę**:
Stan, w którym średnia cena energii netto w bieżącym okresie przekroczyła próg tarczy, więc cena energii w każdej godzinie okresu wynosi próg tarczy, niezależnie od ceny TGE. O wejściu w ten stan i wyjściu z niego decyduje wyłącznie EMS, nie integracja.
_Avoid_: tarcza aktywna (to oznacza, że klient ma tarczę w umowie, nie że już działa)

**Cena energii**:
Cena netto energii za godzinę, którą faktycznie płaci odbiorca u sprzedawcy, bez dystrybucji i VAT. W taryfie dynamicznej jest to cena TGE plus marża sprzedawcy, a podczas transformacji cen przez tarczę próg tarczy (plus marża, jeśli nie wchodzi do bazy tarczy).
_Avoid_: cena TGE (cena TGE jest tylko składnikiem ceny energii)

**Cena energii rynkowa**:
Cena energii netto, jaka obowiązywałaby bez tarczy: cena TGE plus marża sprzedawcy. Zawsze surowa, niezależna od stanu transformacji; służy EMS do prowadzenia licznika rynkowego.
_Avoid_: cena TGE (nie zawiera marży), cena energii (to cena faktycznie naliczana, po transformacji płaska)

**Cena tarczy**:
Płaska cena energii netto naliczana podczas transformacji: próg tarczy (plus marża, jeśli nie wchodzi do bazy tarczy). Niezależna od ceny TGE i od stanu przełącznika; służy EMS do prowadzenia licznika tarczy.
_Avoid_: próg tarczy (to baza ceny tarczy, bez marży i VAT)

**Licznik rynkowy** i **licznik tarczy**:
Dwa równoległe liczniki kosztu energii w EMS, prowadzone przez cały okres rozliczeniowy niezależnie od przełącznika: kWh × cena energii rynkowa oraz kWh × cena tarczy. Rzeczywisty koszt okresu to mniejszy z nich. Prowadzi je EMS, nie integracja.
_Avoid_: koszt bieżący (przy transformacji jest tymczasowy)

**Godzinowa cena energii**:
Stan, w którym cena energii zmienia się z godziny na godzinę wraz z ceną TGE: taryfa dynamiczna bez transformacji cen przez tarczę. Odrębny od typu umowy.
_Avoid_: taryfa dynamiczna (to typ umowy, który nie zmienia się w trakcie miesiąca)

**Ustawowa cena maksymalna**:
Administracyjny limit ceny energii ustalany ustawą (np. mrożenie cen 2023–2025); odrębny od tarczy i nieobjęty tą integracją.
_Avoid_: tarcza
