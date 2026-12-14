# Video plan — Nobel's siblings: 15 science prizes you may not know

Script and shot plan for one vertical video (9:16) that introduces the 16 prizes on the awards page: the Nobel, then
its 15 siblings. Each prize segment also stands alone as a short. No video is generated here; this is the input for
generation.

Sources, so every fact on screen can be checked:

- prize order and score: `award_ranking.toml` (same order as the awards page)
- founded, location, notable winners: `AWARD_FACTS` in `website/build.py` (the build fails if a listed winner did not win)
- years and motivations: `awards.sqlite3`, table `awards`
- logos: `website/logo_originals/` (full resolution, use these for video) and `website/static/logos/` (small web copies)

## Feedback on the idea

1. **One face per prize.** Three faces in a few seconds read as a crowd. One face, one year, one line about what
   they did. The other names on the awards card can go in small type under the face, or be left out.
2. **Mirror the awards page card.** Logo, name, founded, location, blurb, notable winner. The video then looks like
   the site, and a viewer who visits sees the same card again.
3. **Keep the ranked order.** Nobel first, then the site's order by score. One rule for the order, already published.
4. **No repeated faces.** Several people won more than one of these prizes (Doudna, Karikó, Berners-Lee, Hawking,
   Tao). Each face below appears once.
5. **Einstein did not win the Nobel for relativity.** Not special relativity, not general relativity. The 1921
   physics prize was "for his services to Theoretical Physics, and especially for his discovery of the law of the
   photoelectric effect". Put this on screen: it is a better line than relativity, and it gets comments.
6. **The best hook is in our own data.** Since 2000, 107 of 207 Nobel science laureates had already won one of the
   other 15 prizes, on average 9 years earlier. That makes the 15 prizes worth knowing, and it is a number nobody else
   is publishing.
7. **Photos need a license check.** Logos are covered by `website/logo_originals/sources.md`. Portraits are not.
   Take each from Wikimedia Commons and record its license and author before using it.

## Hooks — pick one

Each hook is the first 3 seconds: one spoken line plus one picture.

### Hook A — "They saw it coming"

> "Half of this century's Nobel science winners had already won one of these prizes. On average, nine years earlier."

Picture: Katalin Karikó, with the prizes stacking up beside her face year by year:
Lasker 2021 → Gairdner 2022 → Breakthrough 2022 → Japan Prize 2022 → **Nobel 2023**.

Why: a surprising number, a face, and a reason to keep watching (which prizes?). The number comes from our database.

Current variant: Karl Deisseroth. The Brain Prize picked him in 2013. The Nobel caught up in 2026, thirteen years
later. This is fresh news this year.

### Hook B — "Bigger than the Nobel"

> "The Nobel pays about 1.1 million dollars. This prize pays 3 million, and you've probably never heard of it."

Picture: Nobel medal on the left, Breakthrough Prize logo on the right, the two amounts counting up.

Why: money is the easiest hook to understand. Weakness: our ranking ignores money, so the hook sells something the
rest of the video does not stand on.

### Hook C — "What Nobel left out"

> "Alfred Nobel left out maths. And computing. And the brain. So the world built its own Nobels."

Picture: the three Nobel science categories. Then the gaps fill in: Fields, Abel, Turing, The Brain Prize.

Why: a clean story, and true. The Crafoord Prize was set up to cover sciences outside the Nobel categories.
Weakness: it fits the maths and computing prizes, but not the medicine prizes (Lasker, Gairdner) that sit beside the
Nobel.

## More hooks, by psychological lever

The audience is geeks, not the general public. They stay for a question they can't answer yet, a number that surprises
them, or a fact they can correct a friend with. Each hook below pulls one lever. Pick the lever first, then the line.

| Lever | Hook line (first 3 s) | Payoff | Picture / motion |
|---|---|---|---|
| **Open loop** (recommended) | "One in four winners of one Canadian prize goes on to win a Nobel. Which one? Stay to the end." | Revealed at #7, Gairdner: 97 of 381, 25 %. Lasker is close behind at 24 %. | 15 logos spinning, one blurred out with a "?" |
| **Myth correction** | "Einstein never won a Nobel for relativity." | Nobel segment: the photoelectric effect | Slow push in on Einstein, "RELATIVITY" struck out |
| **Status reversal** | "The Nobel isn't the richest science prize. It's not even close." | Breakthrough, $3M vs Nobel $1.1M | Two counters racing, Nobel stops first |
| **Anomaly** | "Fields Medal winners: zero Nobels. Abel Prize winners: zero. Why?" | No Nobel for maths, so maths built its own | Two counters stuck at 0 while the others climb |
| **Data spectacle** | No words. "2,681 science awards. 125 years. Every dot is a winner." | The full list of 16 | Birthplace dots lighting up on a dark map, 1901 → 2026 |
| **Prediction** | "Half of this century's Nobel science winners had already won one of these. Nine years earlier." | The 15 prizes as an early-warning list | Karikó's prizes stacking up year by year (Hook A) |

Why the open loop is the best fit: it is a question with a number in it, the answer comes mid-video so viewers stay
through the first six segments, and the number is ours. It works best with Gairdner at #7 in ranked order.

Data behind the levers, from `awards.sqlite3`: the share of each prize's winners (distinct `laureate_wikidata_qid`)
who won a Nobel in a later year.

| Prize | Winners | Later Nobel | Share | Average lead |
|---|---|---|---|---|
| Canada Gairdner International Award | 381 | 97 | 25 % | 7.2 years |
| Lasker Award | 354 | 86 | 24 % | 6.2 years |
| Wolf Prize | 338 | 55 | 16 % | 7.3 years |
| Shaw Prize | 121 | 16 | 13 % | 6.4 years |
| Kyoto Prize | 87 | 11 | 13 % | 6.2 years |
| Japan Prize | 116 | 14 | 12 % | 6.6 years |
| Millennium Technology Prize | 20 | 2 | 10 % | 5.0 years |
| Max Planck Medal | 90 | 7 | 8 % | 8.0 years |
| Crafoord Prize | 82 | 6 | 7 % | 8.2 years |
| Breakthrough Prize | 152 | 10 | 7 % | 3.2 years |
| The Brain Prize | 51 | 3 | 6 % | 13.0 years |
| Kavli Prize | 31 | 2 | 6 % | 1.0 years |
| Turing Award | 81 | 1 | 1 % | 6.0 years |
| Fields Medal | 68 | 0 | 0 % | — |
| Abel Prize | 29 | 0 | 0 % | — |

Breakthrough has the shortest lead apart from Kavli, 3.2 years, which makes it a candidate for a sequel short
("the prize that calls the Nobel fastest").

## Motion and sound

Mesmerizing means slow, constant movement that never stops and never cuts hard. Dense data on screen rewards a
pause and a replay, and pauses and replays raise retention.

Motion ideas, any of which can run under the whole video:

1. **Dot map.** 2,644 rows have birth coordinates. Dots light up in award-year order on a dark map, one colour per
   prize, while a year counter ticks. Use it for the hook and the outro, and keep it dimmed behind the segments.
2. **Flow into the Nobel.** The 15 sibling logos sit in a ring around the Nobel medal. Each time a sibling winner
   later wins a Nobel, a thin arc flows from that logo to the centre. Gairdner and Lasker arcs grow thickest. This is
   the open loop hook drawn as a picture.
3. **Timeline rail.** A thin strip across the bottom, 1895 → 2026. Each prize's founding year lights a tick when its
   segment starts. It doubles as a progress bar, which tells the viewer how far through the video they are.
4. **Logo to face.** Each segment opens on the logo turning slowly, which dissolves into the winner's face with a
   slow push in. No hard cuts.
5. **Data texture.** Small monospace text in the corner of each segment: QID, birthplace coordinates, year, e.g.
   `Q937 · Ulm 9.9876,48.4011 · 1921`. Background noise to most viewers, a detail geeks notice.
6. **Counters.** Prize money, winner count, and "later won a Nobel" as rolling digits, never static text.

Sound:

- A low ambient synth pad under the whole video, no beat drop.
- A soft tick for each dot or counter step, mixed low.
- One clean chime when each face lands, at the same pitch every time, so the rhythm becomes predictable.
- A low bass hit on the open loop reveal at #7.
- Many viewers watch muted, so every fact is on screen; narration is optional.

## Open questions

1. Which lever for the hook? Open loop, myth correction, status reversal, anomaly, data spectacle, or prediction.
2. Narration, or text plus music only?
3. Which motion from yesterday's winners video should carry over? This plan does not see that video; name its
   style (dot map, flow, counters) and the same motion language can be reused here.
4. Order: ranked (Nobel first, as planned) or a countdown from #16 that ends on the Nobel. The countdown builds
   tension but moves Gairdner, and the open loop payoff, to the second half.

## Running order

```
 0  HOOK              3 s    one of A / B / C
 1  TITLE             2 s    "Nobel's siblings: 15 science prizes you may not know"
 2  WHY THESE 16      5 s    criteria screen (below)
 3  NOBEL             7 s    segment, Einstein
 4  15 SIBLINGS    15 × 6 s  segments in ranked order
 5  OUTRO             4 s    "All 16 prizes, 2,681 awards — PrizeAtlas"  ·  @prizeatlas
```

Total about 2 min 10 s. YouTube Shorts allows up to 3 minutes. For single shorts, cut one segment and put the hook
and the outro around it.

## Criteria screen — "Why these 16?"

One screen, four lines, read in 5 seconds:

```
┌──────────────────────────────┐
│        WHY THESE 16?         │
│                              │
│  ✓ Science and maths only    │
│  ✓ Open to the whole world   │
│  ✓ Winners changed what we   │
│    know, for decades         │
│  ✗ Money and fame don't      │
│    count                     │
│                              │
│   ranked 0–100 · prizeatlas  │
└──────────────────────────────┘
```

From `docs/specs/datasets-award-ranking-20260725.md`: prestige means proven impact on human knowledge through the
lasting work of recipients; the award must be international, not limited to one organization, country, or
nationality; a narrow field does not lower the score; publicity, ceremony, and prize money do not count.

## Segment layout

Same layout for all 16. The picture stays on screen the whole segment; the text builds in three steps.

```
┌──────────────────────────────┐
│  #4                  [LOGO]  │   rank + logo           — 0.0 s
│                              │
│  ABEL PRIZE                  │   name                  — 0.0 s
│  Founded 2002 · Oslo, Norway │   founded · place       — 0.5 s
│                              │
│  "The Nobel of mathematics.  │   blurb, one line       — 1.0 s
│   About $700,000."           │
│  ┌────────────────────────┐  │
│  │                        │  │
│  │     [ FACE PHOTO ]     │  │   face                  — 2.5 s
│  │                        │  │
│  └────────────────────────┘  │
│  Andrew Wiles · 2016         │   winner · year         — 2.5 s
│  Proved Fermat's Last        │   what they did         — 3.0 s
│  Theorem                     │
└──────────────────────────────┘
```

Narration per segment, one sentence: *"[Prize], since [founded], in [place]. [Face] won it in [year] for
[what they did]."*

## The 16 segments

Rank is the awards page order. Logo is the file in `website/logo_originals/` if present, otherwise
`website/static/logos/`. "Also won the Nobel" is a free extra line for Hook A; leave it off if the screen is crowded.

| # | Prize | Founded · place | Blurb line | Face · year | What they did | Also won the Nobel |
|---|---|---|---|---|---|---|
| 1 | Nobel Prize | 1895 · Stockholm, Sweden | Physics, chemistry, medicine since 1901. About $1.1M, shared. | Albert Einstein · 1921 | The photoelectric effect: light comes in packets. Not relativity. | — |
| 2 | Fields Medal | 1932 · Berlin, Germany | Maths, for under-40s, every four years. About $11,000. | Maryam Mirzakhani · 2014 | Geometry of curved surfaces; first woman to win it | — |
| 3 | Turing Award | 1966 · New York City, US | Computing's highest award. $1M. | Geoffrey Hinton · 2018 | Deep neural networks, the root of today's AI | Physics 2024 |
| 4 | Abel Prize | 2002 · Oslo, Norway | Maths, every year, from the Norwegian state. About $700,000. | Andrew Wiles · 2016 | Proved Fermat's Last Theorem | — |
| 5 | Max Planck Medal | 1929 · Bad Honnef, Germany | Germany's top honour in theoretical physics. No money. | Max Planck · 1929 | Started quantum theory. He and Einstein got the first medals. | Physics 1918 |
| 6 | Lasker Award | 1945 · New York City, US | America's top medical research prize. $250,000. | Jonas Salk · 1956 | The first safe polio vaccine | — |
| 7 | Canada Gairdner International Award | 1957 · Toronto, Canada | Biomedical research, five awards a year. About $75,000 each. | Katalin Karikó · 2022 | Modified mRNA, behind the COVID-19 vaccines | Medicine 2023 |
| 8 | Wolf Prize | 1975 · Jerusalem, Israel | Six fields, from agriculture to physics. $100,000 each. | Stephen Hawking · 1988 | Black holes and the Big Bang, shared with Roger Penrose | (Penrose, Physics 2020) |
| 9 | Kyoto Prize | 1984 · Kyoto, Japan | Technology, science, and arts. About $650,000. | Jane Goodall · 1990 | Decades studying wild chimpanzees | — |
| 10 | Crafoord Prize | 1980 · Lund and Stockholm, Sweden | For the sciences the Nobel skips. About $600,000. | E. O. Wilson · 1990 | How islands shape the number of species | — |
| 11 | The Brain Prize | 2010 · Copenhagen, Denmark | The world's biggest brain science prize. DKK 10 million. | Karl Deisseroth · 2013 | Optogenetics: switching brain cells on and off with light | Medicine 2026 |
| 12 | Shaw Prize | 2002 · Hong Kong | Astronomy, life science, maths. $1.2M each. | Kip Thorne · 2016 | Designed LIGO, which first heard gravitational waves | Physics 2017 |
| 13 | Breakthrough Prize | 2012 · Los Angeles, US | Founded by tech entrepreneurs. $3M, the largest here. | Jennifer Doudna · 2015 | CRISPR gene editing | Chemistry 2020 |
| 14 | Kavli Prize | 2005 · Oslo, Norway | Astrophysics, nanoscience, neuroscience, every two years. $1M each. | Alan Guth · 2014 | Cosmic inflation: the universe's first instant | — |
| 15 | Japan Prize | 1983 · Tokyo, Japan | Two rotating fields a year. About $330,000 each. | Tim Berners-Lee · 2002 | Invented the World Wide Web | — |
| 16 | Millennium Technology Prize | 2004 · Helsinki, Finland | Technology that improves lives, every two years. €1M. | Linus Torvalds · 2012 | Created Linux | — |

Notes on the table:

- Founded is the year the prize was established, as on the awards page, not the year it was first awarded. The
  Nobel was founded by the 1895 will and first awarded in 1901; the Fields Medal was set up in 1932 and first
  awarded in 1936.
- Fields Medal place: the awards page lists Berlin, Germany (IMU) and Toronto, Canada (the Fields trust). The medal is
  presented wherever the Congress meets. On screen, "Berlin, Germany" alone is enough.
- Fields alternative face: Grigori Perelman, 2006, Poincaré conjecture, the man who turned the medal down. A stronger
  story, but few photos of him exist and their licenses are hard to clear.
- Max Planck Medal: Einstein also won it (1929). Use Planck so Einstein appears once, and say so in the "what they did"
  line.
- Hook A faces: if Hook A uses Karikó, she then appears twice (hook and Gairdner). Either switch Gairdner to Jennifer
  Doudna (2016, CRISPR) and Breakthrough to Stephen Hawking (2013 special prize, Hawking radiation), and Wolf to Roger
  Penrose (1988, Nobel 2020), or accept the repeat as a callback.
- Prize amounts are from the blurbs in `award_ranking.toml` and are approximate where marked.

## Motivations, for checking the "what they did" lines

Exact text from `awards.sqlite3`, shortened:

| Face | Prize · year | Motivation |
|---|---|---|
| Albert Einstein | Nobel 1921 | for his services to Theoretical Physics, and especially for his discovery of the law of the photoelectric effect |
| Maryam Mirzakhani | Fields 2014 | for her outstanding contributions to the dynamics and geometry of Riemann surfaces and their moduli spaces |
| Geoffrey Hinton | Turing 2018 | for conceptual and engineering breakthroughs that have made deep neural networks a critical component of computing |
| Andrew Wiles | Abel 2016 | for his stunning proof of Fermat's Last Theorem … opening a new era in number theory |
| Max Planck | Max Planck Medal 1929 | originated quantum theory with the law of black-body radiation |
| Jonas Salk | Lasker 1956 | for developing a safe and effective injectable vaccine against poliomyelitis |
| Katalin Karikó | Gairdner 2022 | nucleoside-modified mRNA and lipid nanoparticle delivery: the foundational technologies for the COVID-19 mRNA vaccines |
| Stephen Hawking | Wolf 1988 | the theory of general relativity … the necessity for cosmological singularities … the physics of black holes |
| Jane Goodall | Kyoto 1990 | long-term study of behavior, sociology, and ecology of chimpanzees in the wild |
| E. O. Wilson | Crafoord 1990 | for the theory of island biogeography and other research on species diversity |
| Karl Deisseroth | Brain Prize 2013 | for their invention and refinement of optogenetics |
| Kip Thorne | Shaw 2016 | for conceiving and designing LIGO, whose direct detection of gravitational waves opens a new window in astronomy |
| Jennifer Doudna | Breakthrough 2015 | for harnessing an ancient mechanism of bacterial immunity into a powerful and general technology for editing genomes |
| Alan Guth | Kavli 2014 | for pioneering the theory of cosmic inflation |
| Tim Berners-Lee | Japan Prize 2002 | for advancement of civilization through invention, implementation and deployment of the World Wide Web |
| Linus Torvalds | Millennium 2012 | for creating the Linux kernel, a new open source operating system for computers |

## Hook A numbers

From `awards.sqlite3`, counting each Nobel science laureate once by `laureate_wikidata_qid`, at their first Nobel:

| Nobel won | Nobel laureates | Won one of the other 15 first | Share | Average lead |
|---|---|---|---|---|
| 2000 onward | 207 | 107 | 52 % | 9.0 years |
| 1946 onward | 524 | 195 | 37 % | — |

1946 is the first year of the Lasker Award in the database. Rerun the query before publishing if the database has
changed.

## Assets to gather

- [ ] 16 logos. Use `website/logo_originals/` for Max Planck, Gairdner, Breakthrough, Abel, The Brain Prize, Lasker;
      the rest only exist as small web copies in `website/static/logos/` and need full-resolution originals.
- [ ] 16 portraits (17 with the Hook A face), from Wikimedia Commons. Record license and author for each.
- [ ] Hook graphic: the chosen face with a prize timeline, or the money counter.
- [ ] Criteria screen.
- [ ] Outro card with @prizeatlas.
