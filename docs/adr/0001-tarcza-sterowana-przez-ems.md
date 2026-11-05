# Transformacją cen przez tarczę steruje EMS, a cena energii jest wtedy płaska

Integracja nie liczy średniej ceny energii za okres i nie decyduje, czy tarcza już działa. Wystawia tylko próg tarczy i przełącznik „transformacja cen przez tarczę”, którym steruje wyłącznie EMS (Sauron). Sama nigdy nie zmienia jego stanu, przywraca go jedynie po restarcie. `price_tge` zawsze zawiera surową cenę z giełdy, a transformacja wpływa tylko na cenę energii i ceny brutto. Gdyby nadpisywać `price_tge`, EMS liczyłby średnią z już obciętych cen: średnia spadałaby poniżej progu, EMS wyłączałby transformację, ta zaraz wracała, i tak w kółko. Do tego zniknęłaby informacja potrzebna do wykrycia rzeczywistego spadku średniej. Średnia jest ważona zużyciem, a integracja nie zna zużycia. EMS je zna i i tak wykonuje wszystkie obliczenia.

Podczas transformacji cena energii w każdej godzinie wynosi próg tarczy, także w godzinach, w których cena TGE jest niższa. Gdy średnia za okres przekracza próg, sprzedawca rozlicza cały okres po progu, więc każda dodatkowa kWh kosztuje próg niezależnie od godziny. Wariant `min(cena TGE, próg)` pokazywałby EMS fałszywie tanie godziny i prowadził do nieopłacalnych decyzji, np. ładowania baterii. To, czy tanie godziny zbiją średnią poniżej progu, EMS ocenia na surowych `price_tge`.

## Dwa liczniki kosztu energii (po stronie EMS)

Koszt liczony po płaskiej cenie podczas transformacji jest tymczasowy: jeśli tanie godziny później obniżą średnią miesiąca poniżej progu, sprzedawca rozliczy okres po cenach rynkowych. Dlatego EMS prowadzi przez cały okres dwa liczniki, niezależnie od przełącznika: **licznik rynkowy** (kWh × cena energii rynkowa) i **licznik tarczy** (kWh × cena tarczy). Rzeczywisty koszt okresu to mniejszy z nich, a warunek „licznik rynkowy > licznik tarczy” jest tym samym, co „średnia ważona zużyciem > próg”, więc steruje też przełącznikiem. Zakłada stały próg i okres rozliczeniowy równy miesiącowi.

Liczniki zostają w EMS, bo integracja nie zna zużycia. Integracja wystawia tylko gotowe, brutto ceny wejściowe (`current_energy_price_market`, `shield_energy_price`, a do liczenia dystrybucji osobno `current_distribution_price`), żeby EMS nie odtwarzał marży, obcięcia ujemnych cen, flagi `includes_exchange_fee` i VAT.

## Considered Options

- Integracja sama akumuluje zużycie i średnią (wymaga sensora importu z sieci i trwałego stanu miesiąca): odrzucone, bo duplikuje obliczenia EMS.
- Nadpisywanie `price_tge` progiem: odrzucone z powodu opisanej wyżej oscylacji.
- `min(cena TGE, próg)` podczas transformacji: odrzucone, bo nie odpowiada kosztowi krańcowemu w rozliczeniu tarczy.
