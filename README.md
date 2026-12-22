# scoreseek

Find a musical **score** by metadata — across many sources, behind one call.

```python
import scoreseek

hits = scoreseek.search("Cooley's")  # out of the box: The Session (CC-BY-SA)
ref = hits[0]
path = ref.fetch()  # -> a local .abc file
# hand straight to audiate.render(path) to hear it
```

Every hit is a license-tagged `ScoreRef`, so **public-domain / permissive** results stay cleanly separated from **copyrighted / gray** ones — searches are copyright-safe by default.

## Install

```bash
pip install scoreseek                # zero required dependencies
pip install "scoreseek[render]"      # + audiate, to render hits to audio
```

## Why

Scores live in many places — public-domain corpora (PDMX, IMSLP, OpenScore), downloadable datasets, chord/lyric collections, and your own folders. `scoreseek` puts them behind **one pluggable-source interface** and tags every result with a license, so you can ask for "only what I can legally build on" or opt into copyrighted material explicitly.

## Sources

A *source* answers `search(query) -> [ScoreRef]` and optionally `fetch(ref) -> path`. Register any object with that shape.

**On by default** (zero-config, lightweight, cleanly licensed):

| Source | What | License |
|---|---|---|
| `thesession` | thesession.org traditional tunes (ABC) | CC-BY-SA 4.0 |
| `openscore_lieder` | ~1,356 OpenScore art songs (compressed MusicXML) | CC0 |

**Opt-in** (import from `scoreseek.sources` and `register_source(...)` — heavier, or license-gated):

| Source | What | License | Notes |
|---|---|---|---|
| `IMSLPSource` | IMSLP/Petrucci public-domain classical | Public Domain | live API; mostly PDF, some MIDI; size-capped fetch (see below) |
| `PDMXSource` | 250K Public-Domain MusicXML corpus | PD / CC0 | **local corpus** — one-time download (see below) |
| `ChordonomiconSource` | 680K chord progressions | CC-BY-NC (gray lane) | no title/artist — genre/chord-text search |
| `KaggleChordsSource` | 135K chords+lyrics songs (via `sung`) | scraped / gray | needs Kaggle creds + a ~283 MB download |
| `LocalFolderSource` | a folder of `.mid`/MusicXML/ABC/`kern` files | you set it | offline |
| `WebMidiSource` | free-MIDI websites (bitmidi, midis101, midiworld): pop, film, game music | scraped / gray | HTML scraping, best effort; add sites with `MidiSite` |
| `LakhMidiSource` | Lakh MIDI Dataset `clean_midi` (~17K `Artist/Title.mid`) | scraped / gray | local: the 234 MB tarball (searched unextracted) or the folder |
| `HooktheorySource` | Hooktheory TheoryTab segments (Sheet Sage release): ~24K pop-song sections with scale-degree melody, degree-rooted chords, key/mode, section label, YouTube alignment | CC BY-NC-SA 3.0 (non-commercial) | local: one-time 96 MB download (`hooktheory.download`); a hit is a section |
| `CoCoPopsSource` | CoCoPops: RS200 + McGill Billboard in Humdrum, expert Roman-numeral harmony, melody (`**kern`), form labels, timestamps | CC BY-NC 4.0 (non-commercial) | local: a clone of the repository |
| `POP909Source` | POP909: 909 pop songs as piano MIDI with a separate MELODY track, chord/beat/key labels | transcriptions / gray | local: a clone of the repository |
| `OpenEWLDSource` | OpenEWLD: ~570 public-domain lead sheets (melody + chord symbols) from Wikifonia, MusicXML | public domain | local: a clone of the repository |
| `ChoCoSource` | ChoCo: chord annotations from 18 datasets (JAMS), **no melody** | per hit: CC BY 4.0; non-commercial for `chordify`, `jaah`, `mozart-piano-sonatas`; gray for the user charts (`ireal-pro`, `biab-internet-corpus`, `wikifonia`, `real-book`) and for any partition not yet listed | local: a clone of the repository |
| `NottinghamSource` | Nottingham Music Database (cleaned): ~1,000 folk tunes with chords, ABC | GPL-3.0 (permissive) | local: a clone of the repository |

```python
from scoreseek import register_source, License
from scoreseek.sources import IMSLPSource, LocalFolderSource

register_source(IMSLPSource())  # opt in to IMSLP
register_source(LocalFolderSource("~/scores", license=License.PUBLIC_DOMAIN))

hits = scoreseek.search("nocturne", composer="Chopin", sources=["imslp"])
hits = scoreseek.search("hey jude", allow_copyrighted=True)  # opt into gray/copyrighted

# film / pop MIDI from the web (gray lane: private study)
from scoreseek.sources import WebMidiSource, LakhMidiSource

register_source(WebMidiSource())
register_source(LakhMidiSource("~/Downloads/clean_midi.tar.gz"))
hits = scoreseek.search("star wars", allow_copyrighted=True)
```

### Choosing an IMSLP file (and not downloading 800 MB)

An IMSLP hit is a whole work page: full scores, parts, arrangements and MIDI renditions, some of them hundreds of MB. Hits carry their `formats`, `ref.files()` lists every file with its kind and size, and `fetch` takes a size cap and a choice strategy:

<!-- wads-docs: skip opt-in sources, network or local corpora -->
```python
from scoreseek.picks import smallest

ref = scoreseek.search("Symphony No.5", composer="Beethoven", sources=["imslp"])[0]
ref.formats  # ('pdf', 'zip')
for f in ref.files():  # ScoreFile(filename, kind, size, license, section, ...)
    print(f.kind, f.size, f.section, f.filename)

ref.fetch()  # default: <= 50 MB; a PD/CC0 file first, then MIDI/MusicXML,
# a score over a part, then IMSLP's page order
ref.fetch(fmt="pdf")  # only PDFs (fmt="midi" raises if the page has no MIDI)
ref.fetch(pick=smallest)  # a strategy: (List[ScoreFile]) -> ScoreFile
ref.fetch(pick="PMLP01586-BH1826fsc.pdf")  # a filename from ref.files()
ref.fetch(max_bytes=None)  # no cap
```

When every candidate is over the cap, `fetch` raises `ScoreTooLargeError` naming the smallest ones. If a file IMSLP lists without a size turns out too big while downloading, the next choice is tried. Set source-wide defaults with `IMSLPSource(max_bytes=..., pick=...)`.

`max_bytes` and `pick` work on **every** hit, so one loop serves mixed results:

```python
for ref in scoreseek.search("waltz"):
    path = ref.fetch(max_bytes=5_000_000)  # ScoreTooLargeError if over
```

Sources that download (IMSLP, OpenScore, The Session, WebMidi, Chordonomicon) default to a 50 MB cap; local corpora (folders, PDMX, Lakh, Kaggle) to none. IMSLP caps the download as it streams; other sources check the fetched file. Hits with several files (IMSLP, PDMX's MusicXML + MIDI) support `ref.files()` and `pick=<filename>`; on a one-file source a pick strategy has nothing to choose.

### Canonicalize a messy query (MusicBrainz)

`normalize=True` resolves a fuzzy `"title [+ artist]"` to a canonical work via MusicBrainz *before* searching (adds a ~1 s network round-trip), and stamps the resolved MBID onto each hit:

```python
hits = scoreseek.search("moonlight sonata beethovan", normalize=True)
```

### Spellings: aliases, folding, a score floor

Songs transliterated from Hindi, Sanskrit and the like are spelled many ways. One call covers them:

<!-- wads-docs: skip needs a local corpus -->
```python
scoreseek.search("jagdish", aliases=["jagadish", "जगदीश"], fold=True, min_score=0.5)
```

`aliases` are other names to search (hits merged, best score kept); `fold=True` compares spellings folded together (`jagdish` = `jagadish` = `जगदीश`, `malik` = `maalik`, see `scoreseek.fold`) in the sources that match locally; `min_score` drops weak hits. The Session now scores its hits by how many query words the tune name has and drops those under `min_score=0.6` (its constructor keyword), instead of returning the site's unrelated fuzzy matches.

### PDMX: a local public-domain corpus

PDMX ships only as bulk tarballs, so `PDMXSource` searches a local extraction. Download once (index-only = 225 MB; + MusicXML = ~2.1 GB) from [Zenodo record 15571083](https://zenodo.org/records/15571083) and point the source at it:

<!-- wads-docs: skip opt-in sources, network or local corpora -->
```python
from scoreseek.sources import PDMXSource

register_source(PDMXSource("~/pdmx"))  # dir with PDMX.csv (+ extracted mxl/, mid/)
```

`search()` works with just `PDMX.csv`; `fetch()` needs the extracted `mxl/`/`mid/` trees and otherwise raises with the exact tarball URL to download.

### Repertoire the public corpora barely cover (e.g. bhajans, aartis)

Some repertoires are thin in every public corpus. For 13 well-known Hindustani devotional songs, the sources here found one (*Om Jai Jagadish Hare*, in PDMX), and no openly licensed bhajan or Hindi-film MIDI archive turned up. So bring your own: put your transcriptions, or ones you hold a licence for, in a folder, register it with the licence you know, and search with `fold=True` and `aliases=` so the many spellings of a title meet:

<!-- wads-docs: skip opt-in sources, network or local corpora -->
```python
import scoreseek
from scoreseek import register_source, License
from scoreseek.sources import LocalFolderSource

register_source(
    LocalFolderSource("~/scores/bhajans", name="bhajans", license=License.UNKNOWN)
)
hits = scoreseek.search(
    "raghupati raghav", aliases=["रघुपति राघव"], fold=True, sources=["bhajans"]
)
```

`fold=True` compares spellings folded together (`jagdish` = `jagadish` = `जगदीश`) in every source that matches locally, your folder included. Set `license=` to what you actually know of the files: `UNKNOWN` stays visible by default, while `GRAY` or `COPYRIGHTED` are shown only with `allow_copyrighted=True`.

### Melody with its chords (lead-sheet corpora)

Five sources give a **melody aligned with its harmony**, which is what melody-over-chord analysis (the scale degree of each melody note over its chord, chord tones vs non-chord tones) needs. They return each dataset's native file; [leadchart](https://github.com/thorwhalen/leadchart) reads them all into one lead-sheet model (`leadchart.cast(path)`).

<!-- wads-docs: skip opt-in sources, local corpora -->
```python
from scoreseek import register_source, search
from scoreseek.sources import (
    HooktheorySource,
    CoCoPopsSource,
    POP909Source,
    OpenEWLDSource,
    NottinghamSource,
    ChoCoSource,
)
from scoreseek.sources.hooktheory import download

register_source(HooktheorySource(download("~/data/hooktheory")))  # 96 MB, once
register_source(CoCoPopsSource("~/data/CoCoPops"))  # git clone of the repository
register_source(POP909Source("~/data/POP909-Dataset"))
register_source(OpenEWLDSource("~/data/OpenEWLD"))  # commercial-safe
register_source(NottinghamSource("~/data/nottingham-dataset"))  # commercial-safe
register_source(ChoCoSource("~/data/choco"))  # chords only; NC and gray hits are opt-in

for hit in search("let it be", allow_copyrighted=True, sources=["hooktheory"]):
    print(
        hit.metadata["section"], hit.metadata["mode"], hit.fetch()
    )  # Verse major .../<id>.hooktheory.json
```

A Hooktheory hit is one **section** of a song (Chorus, Verse, Bridge...), with its YouTube id and the beat-to-time alignment in the fetched record, so anything derived from it can be traced back to song, section and time.

### Write your own source

```python
from scoreseek.sources import Source
from scoreseek.base import License


class MySource(Source):
    name = "mine"
    license = License.CC0

    def search(self, query="", *, title="", composer="", limit=10):
        return [self._ref(title="...", id="...", formats=("musicxml",))]

    def fetch(self, ref, *, fmt=None):
        ...
        return "/path/to/score.musicxml"
```

`ScoreRef.fetch` enforces `max_bytes` on the returned file for you (set a class attribute `max_bytes` for a default cap). Take `max_bytes` / `pick` in your own `fetch`, and implement `files(ref)`, when you can do better: cap a download while it streams, or choose among several files.

## License tags

`License` classifies each hit: `PUBLIC_DOMAIN`, `CC0`, `PERMISSIVE` (CC-BY/-SA, MIT, …), `NONCOMMERCIAL` (CC-BY-NC), `COPYRIGHTED`, `GRAY` (scrapes/unspecified), `UNKNOWN`.

`search(..., allow_copyrighted=False)` (the default) is **copyright-safe**: it returns the commercial-safe lanes (`PUBLIC_DOMAIN`/`CC0`/`PERMISSIVE`) plus `UNKNOWN` (unclassified provenance, e.g. your own local folders), and drops the **restricted lanes** — `COPYRIGHTED`, `GRAY`, and `NONCOMMERCIAL` (a known usage restriction). Pass `allow_copyrighted=True` to include them.

## Where it fits

`scoreseek` is the **search** stage of a larger pipeline: **scoreseek** (find a score) → [`audiate`](https://github.com/thorwhalen/audiate) (render to audio) → [`arioso`](https://github.com/thorwhalen/arioso) (AI-enhance).

## License

MIT
