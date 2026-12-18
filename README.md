# ig-newsroom

Monitor pa AI për redaksinë e @diamantbajra.

- `monitor/monitor.py`: Python vetëm me stdlib + SQLite (`data/state.db`). Lexon RSS/Atom dhe faqe me lista lidhjesh me `If-None-Match` / `If-Modified-Since`, hash të përmbajtjes, URL kanonike, fingerprint titujsh dhe ngjashmëri titujsh (Jaccard) për t'i bashkuar raportimet e njëjta në një ngjarje.
- Pikët 0–100 (`monitor/config.json`): besueshmëria e burimit, produkti/platforma, fjalët e veprimit (lansim, disponueshmëri), relevanca lokale, aktualiteti, numri i burimeve të pavarura, zhurma (podcast, oferta, sport). 0–49 injorohet, 50–74 pritet, 75+ ndez Claude.
- Claude ndizet vetëm përmes `ROUTINE_FIRE_URL` + `ROUTINE_FIRE_TOKEN` (sekrete të repo-s), me një tekst kompakt: titulli, burimi, data, ekstrakti, arsyet, burimet mbështetëse.
- Buxheti: `max_fires_per_day` dhe `max_fires_per_month`. Kur arrihet, ngjarjet presin dhe run-i dështon që GitHub të të dërgojë email.
- Pauzë: krijo skedarin `PAUSED` në rrënjë ose vendos `"paused": true`. Asgjë nuk dërgohet derisa ta heqësh.
- `data/published.json`: temat e publikuara (i shkruan detyra e Claude), që të mos ndizet përsëri për të njëjtën temë.
- Testet: `python3 -m unittest discover -s tests -v`.

## Kosova e para

Kosova është vendi primar. Një ngjarje që përmend Kosovën merr +18 pikë, dhe +10 të tjera kur lidhet me ekonominë, teknologjinë, biznesin ose AI-në. Lajmet politike për Kosovën pa lidhje me këto tema mbeten nën 50 dhe nuk e aktivizojnë Claude. Shqipëria dhe rajoni marrin vetëm +6. Burimet kosovare: Koha, Gazeta Express, Nacionale, Kosovapress, Ekonomia Online, Prishtina Insight, Telegrafi, Kallxo, si edhe kërkime Google News për faqet e Qeverisë, BQK-së dhe ARKEP-it.

## Pavarësia editoriale (16.12.2026)

Ngjarjet politike ose institucionale (qeveria, ministrat, partitë, zgjedhjet, komunikatat) marrin −25 pikë, kështu që zakonisht mbeten nën 75 dhe nuk e aktivizojnë Claude. Kur një ngjarje e tillë kalon megjithatë, dërgohet me llojin "review" dhe shënimin REQUIRES_MANUAL_REVIEW: detyra nuk e planifikon në Buffer pa aprovimin e Diamantit.

## Growth Engine (18.12.2026)

`growth/metrics.py` mbledh metrikat e postimeve pa AI, një herë në ditë (`.github/workflows/growth.yml`, 05:41 UTC):

- Buffer API (sekreti `BUFFER_API_KEY`, çelës personal nga publish.buffer.com/settings/api): reach, shares, saves, follows, komente dhe kohë shikimi për çdo postim të publikuar nga 15.12.2026. Ruhen fotografitë 24h, 72h dhe 7 ditë në `data/metrics.json`.
- Instagram API (opsional, sekreti `IG_ACCESS_TOKEN`): numri i ndjekësve dhe reach-i i llogarisë sipas ndjekës/jo-ndjekës në `data/followers.json`. Pa këtë sekret, ndjekësit vijnë nga screenshot-i javor i Diamantit.
- Eksperimentet lidhen me etiketat e Buffer (`E1-building`, `E2-A-lajm`, `E2-B-praktik`, `E3-short`, `E3-long`). Skripti numëron postimet sipas etiketës, zgjedh krahun e radhës dhe jep vendimin kur mbushet numri i postimeve (`data/experiments.json`).
- `data/growth_report.md`: raporti i plotë. `data/growth_brief.txt`: një rresht që monitori mund ta shtojë te mesazhi për redaksinë, që Claude të mos i lexojë vetë metrikat.
- Testi lokal: `python3 growth/metrics.py tests/fixtures/buffer_posts.json`.
