# Microsoft Store listing — Grooveborn

**Category:** Music (it has no subcategories)
**Pricing:** Free (first release) · **Age rating:** questionnaire → no objectionable content
**Capabilities to explain in submission notes:** `runFullTrust` (desktop app built with Python/Qt; the text is below),
`microphone` (used only when the user records audio; nothing leaves the device).
**Personal information:** yes (the microphone). **Website:** the GitHub repository. **Support contact:** its issues page;
phone and address stay empty, because the Store shows them to everybody.
**Sending:** the tag of the version that "What's new" names sends this file and the pictures (`submit.py`, `store.yml`). By
hand: `listing_folder.py` of the `store-release` skill turns this file into a folder for "Import listings".
**Privacy policy URL:** https://grooveborn.cholakhyanerik.workers.dev/privacy/ (English; the page links the
Armenian `/hy/privacy/` and Russian `/ru/privacy/` versions; source `web/public/`, `.claude/rules/web.md`).
**Screenshots (1920×1080, one set per listing language):** `store/screenshots/en/` (en-us), `ru/` (ru-ru),
`hy/` (hy-am), each `01-arrangement`, `02-step-sequencer`, `03-mixer`, `04-instrument-effects`. Rendered by
`snap.py --store` (`run-app` skill) from the demo project; render again after a visible UI change.

### Submission options: why `runFullTrust`

Grooveborn is a classic Win32 desktop application (a digital audio workstation built with Python and Qt) packaged as MSIX.
Its main executable runs with the entry point Windows.FullTrustApplication, so it needs runFullTrust to start at all. It
runs the user interface and the real-time audio engine as a normal desktop process, plays and records sound with low latency
through the Windows audio APIs, reads MIDI keyboards, and loads VST3 and CLAP plug-ins that the user has already installed
(they are scanned in a separate process; the app doesn't include, download or install any). It asks for no administrator
rights, installs no drivers or services, makes no network calls and collects no data.

### Additional testing information

No account, sign-in or internet connection is needed. Quick test: Help > Open Demo Song, then press Space to play.
Recording: Track > Add Audio Track, press R, speak, press Space to stop. The microphone is used only while the user records;
recordings stay on the device. VST3/CLAP plug-ins are optional.

---

## English (en-us)

**Product name:** Grooveborn

**Short description (≤ 100 chars):**
Make music fast: beats, synths, recording, mixing and export in one light studio.

**Description:**
Got a melody in your head? Open Grooveborn and have a beat playing in under a minute.

Grooveborn is a fast, lightweight music studio for Windows. Draw drums in the step sequencer, play the
built-in synthesizer with your MIDI keyboard or computer keyboard, record vocals and guitar, then mix
everything with professional effects and export a finished track.

• Starts quickly and runs smoothly even on modest laptops
• Everything you need in one window — and your VST3 and CLAP plug-ins work too
• Splits a finished song into tracks, such as vocals and instrumental: offline, on your own computer
• Interface in English, Russian and Armenian

**Features (one per line):**
Step sequencer for drums with a built-in drum kit
Two-oscillator synthesizer with filter, envelopes and presets
Sampler: play any sound chromatically
Piano roll with velocity, quantize and transpose
Audio and MIDI recording with metronome, count-in, loop and punch in/out
Mixer with meters, sends, return tracks and a master chain
EQ, compressor, limiter, delay, reverb, distortion, chorus
Automation for volume, pan and every effect parameter
Linked clips and patterns for fast arranging
VST3 and CLAP plug-ins: instruments and effects with their own editors
Tempo automation: ramps and tempo changes across the song
Audio warping: loops follow the tempo (time-stretch or repitch)
Song separation into vocals and instrumental, or vocals, drums, bass and other: offline, on your own computer
Export to WAV, FLAC, OGG, stems and MIDI
DAWproject export to continue in other music apps
Autosave and crash recovery
Interface in English, Russian and Armenian

**Keywords (max 7):** DAW, music production, beat maker, synthesizer, step sequencer, audio recording, mixing

**What's new in 0.3.0:** Better recording. Count-in: the metronome plays 1 or 2 bars before the recording starts (Transport → Count-In). Punch in/out (key P): only the loop region, marked in red, is recorded, and the new take replaces what the track had there; the song plays on before and after it, and one Undo brings the old take back. Recorded audio and notes now lie exactly where you played them. An empty audio track says how to record on it. Fixed: the metronome clicks correctly in 6/8, 7/8 and similar time signatures.

---

## Русский (ru-ru)

**Название:** Grooveborn

**Краткое описание:**
Музыка без лишнего: биты, синтезатор, запись, сведение и экспорт в одной лёгкой студии.

**Описание:**
Мелодия уже в голове? Откройте Grooveborn — и через минуту у вас играет бит.

Grooveborn — быстрая и лёгкая музыкальная студия для Windows. Рисуйте ударные в степ-секвенсоре,
играйте на встроенном синтезаторе с MIDI-клавиатуры или обычной клавиатуры, записывайте вокал и
гитару, сводите с профессиональными эффектами и экспортируйте готовый трек.

• Быстро запускается и работает плавно даже на простых ноутбуках
• Всё необходимое в одном окне — и ваши плагины VST3 и CLAP тоже работают
• Разделяет готовую песню на дорожки, например на вокал и инструментал: без интернета, на вашем компьютере
• Интерфейс на русском, армянском и английском

**Возможности:**
Степ-секвенсор для ударных со встроенным набором звуков
Синтезатор с двумя осцилляторами, фильтром, огибающими и пресетами
Сэмплер: играйте любым звуком по нотам
Пианоролл с велосити, квантованием и транспонированием
Запись аудио и MIDI с метрономом, отсчётом, циклом и врезкой (punch in/out)
Микшер с индикаторами, посылами, возвратными дорожками и мастер-цепочкой
Эквалайзер, компрессор, лимитер, дилэй, реверб, дисторшн, хорус
Автоматизация громкости, панорамы и любых параметров эффектов
Связанные клипы и паттерны для быстрой аранжировки
Плагины VST3 и CLAP: инструменты и эффекты с их собственными окнами
Автоматизация темпа: плавные и резкие смены темпа в песне
Варп аудио: лупы следуют темпу (растяжение или repitch)
Разделение песни на вокал и инструментал или на вокал, ударные, бас и остальное: без интернета, на вашем компьютере
Экспорт в WAV, FLAC, OGG, стемы и MIDI
Экспорт DAWproject для работы в других программах
Автосохранение и восстановление после сбоя
Интерфейс на русском, армянском и английском

**Ключевые слова:** DAW, создание музыки, биты, синтезатор, секвенсор, звукозапись, сведение

**Что нового в 0.3.0:** Записывать стало удобнее. Отсчёт: метроном играет 1 или 2 такта до начала записи (Транспорт → Отсчёт перед записью). Врезка, или punch in/out (клавиша P): записывается только область цикла, отмеченная красным, и новый дубль заменяет то, что было там на дорожке; до и после неё песня продолжает играть, а одна отмена возвращает прежнюю запись. Записанные звук и ноты теперь лежат точно там, где были сыграны. Пустая аудиодорожка подсказывает, как на неё записывать. Исправлено: метроном правильно щёлкает в размерах 6/8, 7/8 и подобных.

---

## Հայերեն (hy-am)

**Անվանում:** Grooveborn

**Կարճ նկարագրություն:**
Երաժշտություն առանց ավելորդի՝ բիթեր, սինթեզատոր, ձայնագրում, միքս և արտահանում մեկ ստուդիայում։

**Նկարագրություն:**
Մեղեդին արդեն գլխո՞ւմ է։ Բացեք Grooveborn-ը, և մեկ րոպեից բիթն արդեն հնչում է։

Grooveborn-ն արագ ու թեթև երաժշտական ստուդիա է Windows-ի համար։ Նկարեք թմբուկները քայլային
սեքվենսերում, նվագեք ներկառուցված սինթեզատորով՝ MIDI կամ սովորական ստեղնաշարով, ձայնագրեք վոկալ
և կիթառ, խառնեք ամեն ինչ պրոֆեսիոնալ էֆեկտներով և արտահանեք պատրաստի թրեքը։

• Արագ է բացվում և սահուն աշխատում նույնիսկ պարզ նոութբուքերի վրա
• Ամեն ինչ մեկ պատուհանում, և տեղադրված VST3 ու CLAP պլագիններն էլ են աշխատում
• Պատրաստի երգը բաժանում է ուղիների, օրինակ՝ վոկալի և նվագակցության՝ առանց ինտերնետի, ձեր համակարգչում
• Ինտերֆեյսը՝ հայերեն, ռուսերեն և անգլերեն

**Հնարավորություններ:**
Քայլային սեքվենսեր թմբուկների համար՝ ներկառուցված ձայներով
Երկու օսցիլյատորով սինթեզատոր՝ ֆիլտրով, կորերով և պրեսեթներով
Սեմպլեր՝ նվագեք ցանկացած ձայնով ըստ նոտաների
Պիանո-ռոլ՝ ուժգնությամբ, քվանտացմամբ և տրանսպոզիցիայով
Աուդիո և MIDI ձայնագրում՝ մետրոնոմով, հետհաշվարկով, ցիկլով և Punch In/Out-ով
Միքսեր՝ ցուցիչներով, ուղարկումներով, վերադարձի ուղիներով և մաստեր շղթայով
Էկվալայզեր, կոմպրեսոր, լիմիտեր, դիլեյ, ռեվերբ, դիստորշն, քորուս
Ձայնի, պանորամայի և էֆեկտների բոլոր պարամետրերի ավտոմատացում
Կապակցված կլիպեր և պատեռններ՝ արագ արանժավորման համար
VST3 և CLAP պլագիններ՝ գործիքներ և էֆեկտներ իրենց պատուհաններով
Տեմպի ավտոմատացում՝ տեմպի սահուն և կտրուկ փոփոխություններ
Աուդիոյի warp՝ լուպերը հետևում են տեմպին (ձգում կամ repitch)
Երգի բաժանում վոկալի և նվագակցության կամ վոկալի, թմբուկների, բասի և մնացածի՝ առանց ինտերնետի, ձեր համակարգչում
Արտահանում WAV, FLAC, OGG, սթեմեր և MIDI ձևաչափերով
DAWproject արտահանում՝ այլ ծրագրերում շարունակելու համար
Ավտոմատ պահպանում և վերականգնում խափանումից հետո
Ինտերֆեյսը՝ հայերեն, ռուսերեն և անգլերեն

**Բանալի բառեր:** DAW, երաժշտության ստեղծում, բիթեր, սինթեզատոր, սեքվենսեր, ձայնագրում, միքս

**Ինչ նոր կա 0.3.0-ում:** Ձայնագրելն ավելի հարմար է դարձել։ Հետհաշվարկ․ մետրոնոմը հնչում է 1 կամ 2 տակտ, նախքան ձայնագրումը կսկսվի (Նվագարկում → Հետհաշվարկ ձայնագրումից առաջ)։ Punch In/Out (P ստեղնը)․ ձայնագրվում է միայն ցիկլի տիրույթը՝ կարմիրով նշված, և նոր ձայնագրությունը փոխարինում է այն, ինչ ուղին ուներ այդ տեղում․ դրանից առաջ և հետո երգը շարունակում է հնչել, իսկ մեկ հետարկումը վերադարձնում է նախկին ձայնագրությունը։ Ձայնագրված աուդիոն և նոտաներն այժմ ճիշտ այնտեղ են, որտեղ նվագվել են։ Դատարկ աուդիո ուղին հուշում է, թե ինչպես ձայնագրել դրա վրա։ Ուղղվել է․ մետրոնոմը ճիշտ է հնչում 6/8, 7/8 և նման չափերում։
