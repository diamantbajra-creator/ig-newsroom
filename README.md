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

## Porta e tokenëve (18.12.2026)

Para 18.12 çdo ngjarje mbi 75 pikë ndizte një run të plotë të Claude (Opus, rreth 2M tokenë për run, ekuivalent $1.27 me çmimet e API-t, 85% e run-eve përfundonin pa publikim). Tani monitori vendos vetë, pa AI, para se ta zgjojë Claude:

- **Buxheti numërohet sipas orës kur ndizet Claude**, jo sipas orës kur ngjarja hyri në radhë. Gabimi i vjetër lejonte që radha e një dite të shpërthente pas mesnatës (9 run-e brenda një minute më 17.12 në 01:24 UTC).
- **Një run për cikël** dhe **së paku 180 minuta** mes run-eve; **3 run-e në ditë**, 60 në muaj; buxhet tokenësh 3M në ditë dhe 60M në muaj me vlerësim 1M për run (`monitor/config.json` → `budget`).
- **Politika financiare: $0 shtesë.** Autorizohet vetëm kapaciteti i abonimit ekzistues. Dollarët që shfaqen te `data/usage.json` janë një ekuivalent me çmimet e API-t, vetëm për krahasim, jo faturë. Asgjë në kod nuk kufizohet ose llogaritet me dollarë.
- **Kufij kapaciteti** (`budget` te `monitor/config.json`): run-e dhe tokenë për ditë, javë dhe muaj (3/12/50 run-e; 3M/12M/40M tokenë). Tokenët janë tokenët e matur të sesionit kur dihen, përndryshe vlerësimi. Ky është një përafrim i pjesës së abonimit që lejohet për këtë detyrë; matësi real i abonimit është te claude.ai/settings/usage dhe nuk lexohet nga këtu.
- **Pritja e rifreskimit pa riprova**: kur thirrja e detyrës dështon (p.sh. 429 me `Retry-After`, 503, rrjeti), monitori pret me back-off në rritje (60, 120, 240 min, deri 12 orë, ose sa `Retry-After` nëse është më i gjatë) dhe nuk riprovon në çdo cikël 30-minutësh. Gjatë pritjes monitorimi, dedup-i dhe pikëzimi vazhdojnë pa AI; GitHub dërgon email një herë në ditë.
- **Pauzë manuale**: shkruaj një datë ISO (p.sh. `2026-12-21T07:00:00Z`) te `data/hold_until.txt` për ta mbajtur Claude të fikur deri atëherë, p.sh. kur claude.ai/settings/usage tregon limit. Monitorimi vazhdon.
- **Orët e natës** 23:00–07:00 (Europe/Belgrade): ngjarjet presin mëngjesin, sepse natën nuk publikohet gjithsesi. Ngjarjet RISK nuk presin.
- **Skadimi**: një ngjarje që ka pritur mbi 12 orë nuk ndez më Claude.
- **Politike/institucionale** (`kind: review`): nuk ndezin Claude; shkojnë te `data/review.json` për vendimin e Diamantit, dhe GitHub dërgon email një herë në ditë.
- **Dyfishimet** krahasohen edhe me ngjarjet që e kanë zgjuar Claude më parë (jo vetëm me të publikuarat), me ngjashmëri titujsh dhe me emrin e produktit (p.sh. "gemini titanium", "gemini live").
- **Zhurma**: showbiz dhe kronikë (puthje, mafia, arrestim, girlfriend…) marrin −30.
- **Timeout** gjatë thirrjes së detyrës nuk riprovohet (mund të ketë nisur një run), që të mos krijohen dy sesione për një ngjarje.
- Mesazhi për Claude mban 8 temat e fundit të trajtuara, që run-i të mos e lexojë gjithë log.json për kontrollin e dyfishimit.

Prompt-i i detyrës është te `routine/prompt.md` (rruga "skip" me ≤6 thirrje; memoria dhe Buffer lexohen vetëm kur krijohet postim). Versioni i mëparshëm për rikthim: `routine/prompt-v1-15.12.md`.

Matjet: `python3 tools/record_usage.py report`. Pas 5 run-eve të matura, `python3 tools/record_usage.py calibrate after` e vendos `est_tokens_per_run` nga tokenët e matur (tokenët input, output, cache read, cache write dhe kosto për çdo run, nga `data/usage.json`). Simulimi i historikut real përmes portës, pa AI: `python3 tools/replay_gate.py`.

## Rikuperimi 18.12 (incident)
- **Shkaku:** PR #3 numëronte 20 ekzekutimet e vjetra (39.1M tokena) kundër kufijve javorë/mujorë; `budget_ok` kthente "limit" përgjithmonë.
- **Tani:** nuk ka kufij javorë/mujorë/tokenash. Vetëm ritëm: `max_fires_per_day` 8 (+4 për BREAKING_AI), pauzë 60 min (15 min për BREAKING_AI). Historiku para `budget.count_from` ruhet por nuk numërohet. Kufiri real është abonimi: një fire i refuzuar vendos pritjen (Retry-After / `data/hold_until.txt`). $0 shtesë.
- **BREAKING_AI:** kompania (OpenAI, Meta, Google, Anthropic, Instagram, TikTok, YouTube…) është subjekti i një lansimi, me provë (burim primar, ≥2 domene ose produkt i mësuar), pa terma zhurme/spekulimi. Produktet mësohen nga titujt zyrtarë ("Introducing X", "X is now available"), tabela `products`. Nuk skadon në 12h por në 72h.
- **Grupim:** deri 3 ngjarje në një ekzekutim (`batch`); risk shkon vetëm.
- **Gjendje:** QUEUED, PROCESSING, PUBLISHED, SKIPPED, FAILED, EXPIRED, REVIEW (`python tools/status.py`). PUBLISHED/SKIPPED vijnë nga `data/outcomes.json`, jo nga radha.
- **Njoftime:** BREAKING_AI në pritje ≥2h (titull, burim, arsye) dhe alarm pas 12h pa publikim; shkruhen në `data/alert.txt` dhe workflow-ja i hap/komenton issue `redaksia-alert`.
- **Rivlerësim:** workflow_dispatch me `rescan_hours` rivlerëson ngjarjet e mbajtura me rregullat e reja, pa AI.
