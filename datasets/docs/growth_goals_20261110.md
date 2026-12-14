# PrizeAtlas growth goals

Status: draft 20261110. A business document, not an implementation spec. Each task below gets its own spec when it is picked up.

## The goal

**More viewers.** Every item here is judged by one question: does it bring people to PrizeAtlas, or bring them back?

Out of scope: security, legal, licensing, and data work no visitor sees.

## The plan in one paragraph

Make short videos for YouTube that each ask one question people want answered, answer it in under a minute, and point to an article on the site that holds more. Post the same video on X, where the link to the article works. Start with ten, count what happens, and make more only of what worked.

```text
   YouTube Short                         X post
   question -> answer                    same video + working link
   "more at PrizeAtlas" in the           to the article
   description and pinned comment
            \                               /
             \  search the name,           /  click
              \ or profile link           /
               v                         v
          +-------------------------------------+
          |  Article: same question as title,   |
          |  same answer first, then the more   |
          +-------------------------------------+
                           |
                           v
          country, person, prize, institution pages
                           |
                           v
          subscribe on YouTube / follow on X  ->  next week's question
```

## The pitch

> PrizeAtlas is the scoreboard for science: which countries produce the winners, which countries they win for, and what they found.

The site today reads as a reference shelf. A contest gives people a reason to watch, argue, and share; the reference pages become the depth behind it.

### The lead question: "Are we beating them?"

This is the strongest question we have. It gives the viewer a personal stake and needs almost no explanation: two countries, one number each, a winner.

- **It names its own audience.** A title with two countries in it is found by people from both.
- **It scales.** One template, a different pair of countries each time: neighbours, old rivals, the two largest economies in a region.
- **It carries a built-in argument.** "We" can mean born here or working here, and the two often give different answers. That dispute is the comment section.
- **It is backed by what is known about Olympic audiences.** In a study of 2018 Winter Olympics viewers, being a fan of one's national team predicted how much people watched more strongly than being a fan of sport or of the Olympics (Brown, Billings, Devlin and Brown-Devlin, "Rings of Fandom", Journal of Broadcasting & Electronic Media, 2020). Only a summary of that paper was readable when this was written; the full text has not been checked.

Other questions stay in the mix, because a channel of nothing but rivalry wears thin and leaves out viewers whose country is not in the pair. Whether rivalry really does pull more than plain curiosity is the first thing the trial is built to find out, so half the trial is this question asked about different pairs.

## Why this can work

The database already holds the stories.

| Fact (from `awards.sqlite3`, 20261110) | Why people care |
| --- | --- |
| 2026: United States 14 awards by birth, 31 by affiliation | "Who really won?" is an argument, and arguments get shared |
| 2026: Japan 8, Germany 7, France 7, China 5 by birth | A yearly table has a race in it |
| 876 of 2,671 individual awards went to someone working outside their birth country | Brain drain, told with real names |
| Top flows: UK→US 67, Canada→US 41, Germany→US 39, China→US 31, Russia→US 30 | Each one is a video |
| Ten countries hold 94% of all award-time affiliations (2,512 of 2,679) | The concentration is itself a story |
| All time: United States 717 laureates, United Kingdom 218, Germany 155 | Static and predictable. Never lead with this |

## The unit of work: one short, one article

Every item is a pair, made together.

| | The short | The article |
| --- | --- | --- |
| Opens with | A specific question the viewer cannot answer | The same question, word for word, as its title |
| Delivers | The complete answer. No teasing | The same answer first, so the visitor knows they are in the right place |
| Then | Names one further thing the site holds | That further thing: the people behind the number, the discovery in plain words, the reader's own country |
| Ends with | "PrizeAtlas" spoken and on screen | Links onward to the country, person, and prize pages |

Two rules follow.

- **The video must satisfy without the site.** A viewer who has the answer and feels cheated of nothing is the one who shares and subscribes.
- **The article must give more than the video did.** If it only repeats the ranking, there was no reason to come.

### Getting from the video to the article

YouTube does not make links in Shorts descriptions or comments clickable. The route is therefore the name, not the link.

- **Description and pinned comment** carry one line: the article's title and "PrizeAtlas". A viewer who searches either finds it.
- **The article title matches the short's question exactly**, so the search lands on the right page.
- **The channel's profile link** goes to the blog index, newest first.
- **On X the link works.** Each post carries the video and a direct link to the article. X is where clicks are expected; YouTube is where the audience is.
- **Judge YouTube by views, shares, subscribers, and searches for the name**, not by referral clicks, which will read near zero even when the plan is working.

### Why they come back

> Every week, one question about who wins in science, answered in under a minute.

Subscribing on YouTube or following on X is how a viewer holds us to it. One pair a week is a pace the data can sustain for years; on prize announcement days an extra pair covers what changed and who changed it.

## Top 10 tasks

| # | Task | What it is | Why it brings viewers |
| --- | --- | --- | --- |
| 1 | Count the viewers | A weekly sheet: site visits and landing pages from the server's logs, plus views, shares, and subscribers from YouTube and X | Nothing after this can be judged without it. Starting now also gives the baseline |
| 2 | Open the channels | A YouTube channel and an X account under one name, each profile linking to the blog | Where the audience will be |
| 3 | Article format | A blog post shape for the pair: question as title, answer first, then the further reward, then links onward | Gives every short somewhere to send people that is worth the trip |
| 4 | The trial: ten pairs | Ten shorts with their ten articles: five competition pairs on different countries, five curiosity pairs from the other formats in the appendix | Finds out which questions and formats pull before effort is spent on volume |
| 5 | Find-out-more line | The standard description, pinned comment, and closing frame used on every short | The only bridge from YouTube to the site |
| 6 | Post each pair on X | The video, the question, and the link to the article. Extra posts on announcement days | The channel where the click works |
| 7 | Yearly country scoreboard | One page per year: countries ranked, with Born, Awarded, and Per-million columns | The page articles about rankings link to, and the reason to return each year |
| 8 | Talent-flow page | Born-in → won-for table, and per-country "who left, who came" | The most arguable page on the site; several formats depend on it |
| 9 | Share cards | Each article and country page gets a share image carrying its question or score | A link on X shows the hook before anyone clicks |
| 10 | Same-day results | On each announcement day the laureates are on the site, and a pair goes out that day | Interest in a prize peaks within hours |

Tasks 7 and 8 are not needed before the trial. Articles can state their own numbers; the pages are built when the trial shows which stories deserve them.

## The trial

Numeric targets need a baseline. Deciding what we intend to learn does not.

**The batch.** Ten pairs, on YouTube and X only. Nothing beyond the batch is produced until it has been read.

**The main thing to learn: does competition or curiosity pull more viewers?** The batch is split evenly so the two can be compared.

| Arm | What defines it | Example |
| --- | --- | --- |
| Competition (five pairs) | Two named countries and a winner | "France or Germany: who has won more science prizes since 2000?" |
| Curiosity (five pairs) | A question with no sides to take | "What did this year's physics winner actually find?" |

To keep the comparison fair, everything else is held the same: length, style, voice, day and hour of posting, and the two arms alternate week by week. Ten pairs will show a large difference between the arms and will not show a small one. If the arms come out close, the answer is to run both, not to pick the one that happened to lead.

**Recorded for every pair**, one row each:

| Step | Question | Where the number comes from |
| --- | --- | --- |
| Arm, question, and motive | Competition or curiosity? What did it ask, and why would anyone care? | Written before the pair is made |
| Reached | How many saw it? | YouTube and X view counts |
| Shared | How many passed it on? | Shares and reposts |
| Visited | How many came to the article? | Server logs, by landing page and referrer |
| Explored | How many opened a second page? | Server logs |
| Followed | Did subscribers and followers grow? | Channel counts before and after |
| Effort | Hours spent making and posting it | Written down when finished |

**The comparison is views, shares, and visits per hour of effort**, pair against pair within the batch. Announcement days are recorded but not compared with each other: prizes differ too much in fame for one to be a fair test of another.

**The decision rule**, per format:

| Evidence | Decision |
| --- | --- |
| Above the batch median on views and shares per hour | **Expand.** Make it a template; rerun per year and per country |
| Watched, but few visits | **Revise once.** The further reward or the find-out-more line is failing |
| Visited, but nobody explored | **Revise the article**, not the short |
| Below median after one revision | **Stop.** Put the hours into what expanded |
| Views grow while subscribers stay flat | **Revise the weekly promise** before making more |

**Success after the trial:** at least one format marked Expand, a baseline for weekly visits and subscribers, and targets set from it. If nothing reaches Expand, that is the finding, and the pitch is what gets revisited.

## Supporting work

Each ranks below the ten above. Several were higher in earlier drafts and wait on the trial.

- **Scoreboard on the homepage.** The current year's table first, replacing seven equal lists.
- **Borrowed audiences.** Send a finished pair to people who already hold readers: university press offices, national science writers, newsletters, city publications. Worth trying once a pair has proved itself.
- **Instagram and TikTok.** The same shorts, once a format has reached Expand on YouTube.
- **Spanish, French, and Japanese.** The site is already translated; the shorts are not. After the trial.
- **Tagline.** "Recognition for work with lasting impact" says nothing about a contest.
- **Award calendar as "next result".** It is already the fixture list.
- **Country-pairs label** (`docs/website-country-pairs-20261109.md`). Hold until the talent-flow page exists, then make the label a link into it.
- **Flags.** They help a reader find a country; they add no interest of their own.

## Decisions needed

1. **Scoreboard counting rule.** Count awards or laureates? Born, Awarded, or both? Recommended: awards, both side by side, because the gap between them is the story.
2. **Prize weighting.** Plain counts, or weighted by prestige score? Recommended: plain counts in videos and on the scoreboard; weighted points stay in the explorer.
3. **How the videos are made.** Recommended: make the trial ten whichever way is quickest, then script only the formats that reach Expand.
4. **Who writes the articles.** Each needs the discovery in plain words. The database holds only the official citation, so this is new writing and the main running cost.
5. **Visit counting.** The about page says nothing about a visit is recorded. Counting from server logs keeps that true in spirit, but the sentence needs a second look before task 1 ships.
6. **Size of the trial.** Ten pairs is a proposal. Fewer reads sooner; more separates the formats more clearly.

## First stories

Two candidates for the trial, with what the database supports (counts are awards, by where the winner was working when they won; `awards.sqlite3`, 20261110).

### United States v China: who builds, who discovers?

The angle: China looks ahead in putting technology to work; the United States looks ahead in the underlying science.

| What we can show | Number |
| --- | --- |
| Awards to people working in the US, since 2000 | 758 |
| Awards to people working in China, since 2000 | 9 |
| Same, 2020s only | US 202, China 4 |
| China-born winners since 2000 | 30 awards: 17 working in the US, 8 in China |
| US awards that went to someone born elsewhere, all time | 509 of 1,508 |

- **The science half is ours and is stark.** The gap is far wider than most viewers would guess, which is the surprise.
- **The "builds" half is not in the database.** It needs one outside figure the article can cite, or it stays as the viewer's assumption that the video then tests.
- **The twist for the article:** more than half the China-born winners since 2000 did the work in the US, and a third of America's awards went to people born somewhere else. "Who is ahead" depends on who counts as "we".
- **A caution to state on screen:** prizes reward work done decades earlier, so this table shows the past more than the present.

### Why do Russia's and China's scientists win their prizes somewhere else?

| What we can show | Number |
| --- | --- |
| Russia-born winners, all time | 74 awards: 30 in the US, 16 in Russia, 8 in France, 5 in Germany, 4 in the UK, 4 in Israel |
| Russia-born winners since 2000 | 44 awards: 24 in the US, 6 in France, 4 in Russia, 3 in Israel |
| China-born winners, all time | 50 awards: 31 in the US, 8 in China |
| Awards to people working in Russia | 7 in the 2000s, 1 in the 2010s, none so far in the 2020s |

- **The US part holds.** Since 2000, six Russia-born winners were working in the US for every one working in Russia.
- **The Israel part does not.** Four Russia-born winners were working in Israel and no China-born winner was. France is the second destination for Russia-born winners. The question should name the US, or say "abroad".
- **The data shows where, not why.** The article can lay out reasons (funding, laboratories, emigration after 1991, language of publication), clearly as explanation and not as something the table proves. "Need to" is a claim; "do" is what we can show.
- **Fairness framing, not loss.** Told as "who trained them and who gets the credit", this is the kind of story that gets shared. Told as national decline, it is the sad kind that does not.

## Appendix A: choosing a story

Countdown, race, and comparison describe how information moves. They do not say why anyone would care. People become curious when they notice a specific thing they do not know and want to (Loewenstein, 1994). So each pair starts from a question and a motive, and the format is chosen afterwards.

| Motive | Example question | What the viewer must receive |
| --- | --- | --- |
| Rivalry | Are we beating them? Japan or Germany: who leads, and does it change by field? | A clear winner, and detail worth arguing over |
| Awe | What did this year's winner actually find? | One discovery, explained so anyone feels its size |
| Fairness | Born in one country, counted for another: who gets the prize? | Both counts side by side, with the people named |
| Surprise | Which small country rises furthest once population is counted? | The result, the comparison, and why |
| Belonging | Which prizewinners were born near you? | Places they recognise and named people |
| Challenge | Can you put these five countries in the right order? | A guess, the reveal, and the reason for the surprises |
| Usefulness | When is the next science prize announced? | A date or a list they can use or pass on |

A pair with no question and no motive is not made, however easy the data makes it. A birthday is a reason to publish today, not a reason to watch.

## Appendix B: what gets shared

Berger and Milkman ("What Makes Online Content Viral?", Journal of Marketing Research, 2012) studied which of about 7,000 New York Times articles reached the most-emailed list. Change in the odds of being widely shared for a one-standard-deviation rise in each quality:

| Quality | Change in sharing | What it means here |
| --- | --- | --- |
| Anger | +34% | The fairness stories: who gets credit for a winner |
| Awe | +30% | Our home ground. The paper's own example of awe is a new scientific discovery |
| Practical value | +30% | Dates, lists, and classroom material travel as well as emotion does |
| Interest | +25% | The specific question |
| Anxiety | +21% | "Is your country falling behind?" Only when the numbers say so |
| Surprise | +14% | Helps, but a surprising table alone is not enough |
| Positivity | +13% | Celebrate more than lament |
| Sadness | −16% | Obituaries and decline told as loss get shared less |

Emotions that stir people up get shared, pleasant or not; emotions that deflate them do not. So: lead with the discovery, frame brain drain as a question of fairness and never as loss, and avoid sad openings.

Limits: one newspaper's readers in 2008, sharing by email, backed by small laboratory experiments. It is a starting hypothesis for short video, and the trial is where it gets checked.

## Appendix C: formats

The questions are examples; none of their answers has been checked against the data yet.

| Format | Opening question | Motive | Answer in the short | More in the article |
| --- | --- | --- | --- | --- |
| Head to head | Are we beating them? France or Germany, since 2000 | Rivalry | The count on each side, born and working, and a winner | The laureates on each side, the split by field, and each country's next rival |
| The discovery | What did this year's winner actually find? | Awe | One discovery, explained plainly | The person, their other awards, who else won in that field |
| Countdown | Which country won the most science prizes in 2026? | Rivalry | The top 10, revealed 10 to 1 | Every country's rank; the names behind each count |
| Guess the order | Can you put these five countries in the right order? | Challenge | A pause to guess, the reveal, and why | The full table; the same puzzle for another year or field |
| Born in / won for | Where do America's prizewinners come from? | Fairness | The top birth countries, with counts | Who they are; who left and who arrived for each country |
| Per-million upset | Which small country rises furthest once population is counted? | Surprise | The top of the per-million table, and why | Every country's standing; the same ranking for cities |
| Bar-chart race | Who led the world in science before the United States? | Surprise | Who led each decade, 1901 to 2026 | Each country's own line, with every winner named |
| Under 40 | Who won before turning 40, and what had they done? | Awe | One or two people and their achievement | The full list |
| Near you | Which prizewinners were born near you? | Belonging | One country's rank and count this year | The laureates by city, and where they worked |
| Next result | When is the next prize announced? | Usefulness | The date, the prize, and last year's winner | The full calendar |
