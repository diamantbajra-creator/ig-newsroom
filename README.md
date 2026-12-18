# ig-newsroom

Monitor pa AI për redaksinë e @diamantbajra.

- `monitor/monitor.py`: Python vetëm me stdlib + SQLite (`data/state.db`). Lexon RSS/Atom dhe faqe me lista lidhjesh me `If-None-Match` / `If-Modified-Since`, hash të përmbajtjes, URL kanonike, fingerprint titujsh dhe ngjashmëri titujsh (Jaccard) për t'i bashkuar raportimet e njëjta në një ngjarje.
- Pikët 0–100 (`monitor/config.json`): besueshmëria e burimit, produkti/platforma, fjalët e veprimit (lansim, disponueshmëri), relevanca lokale, aktualiteti, numri i burimeve të pavarura, zhurma (podcast, oferta, sport). 0–49 injorohet, 50–74 pritet, 75+ ndez Claude.
- Claude ndizet vetëm përmes `ROUTINE_FIRE_URL` + `ROUTINE_FIRE_TOKEN` (sekrete të repo-s), me një tekst kompakt: titulli, burimi, data, ekstrakti, arsyet, burimet mbështetëse.
- Buxheti: `max_fires_per_day` dhe `max_fires_per_month`. Kur arrihet, ngjarjet presin në outbox; run-i përfundon me sukses dhe raporton `budget_waiting` / `budget_reason`. Paralajmërimi në log deduplikohet për ditë UTC. Aktivizimet e reja numërohen sipas datës së dërgimit (UTC), jo krijimit; për rreshtat e vjetër pa këtë datë përdoret data e krijimit. Gabimet e autentikimit, retry-t e shteruar dhe pauza ruajnë njoftimin ekzistues.
- Pauzë: krijo skedarin `PAUSED` në rrënjë ose vendos `"paused": true`. Asgjë nuk dërgohet derisa ta heqësh.
- `data/published.json`: temat e publikuara (i shkruan detyra e Claude), që të mos ndizet përsëri për të njëjtën temë.
- Testet: `python3 -m unittest discover -s tests -v`.

## Kosova e para

Kosova është vendi primar. Një ngjarje që përmend Kosovën merr +18 pikë, dhe +10 të tjera kur lidhet me ekonominë, teknologjinë, biznesin ose AI-në. Lajmet politike për Kosovën pa lidhje me këto tema mbeten nën 50 dhe nuk e aktivizojnë Claude. Shqipëria dhe rajoni marrin vetëm +6. Burimet kosovare: Koha, Gazeta Express, Nacionale, Kosovapress, Ekonomia Online, Prishtina Insight, Telegrafi, Kallxo, si edhe kërkime Google News për faqet e Qeverisë, BQK-së dhe ARKEP-it.

## Pavarësia editoriale (16.12.2026)

Ngjarjet politike ose institucionale (qeveria, ministrat, partitë, zgjedhjet, komunikatat) marrin −25 pikë, kështu që zakonisht mbeten nën 75 dhe nuk e aktivizojnë Claude. Kur një ngjarje e tillë kalon megjithatë, dërgohet me llojin "review" dhe shënimin REQUIRES_MANUAL_REVIEW: detyra nuk e planifikon në Buffer pa aprovimin e Diamantit.
