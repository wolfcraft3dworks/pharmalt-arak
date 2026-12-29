# PharmAlt árak

Összegyűjti, melyik gyógyszer hol, mennyiért kapható a bekapcsolt webpatikákban. A PharmAlt program és
alkalmazás az `arak.json` fájlt olvassa. A legutóbbi futás eredménye: `JELENTES.md`.

- **Azonnali indítás:** Actions lap, „Napi árgyűjtés”, „Run workflow”. Alapból rövid próba (patikánként 100 oldal); a teljes gyűjtéshez 3500-at írj be.
- **Napi futás:** a sikeres próba után az `arak.yml` elején kapcsolható be. A 15 napja nem látott ár kikerül.
- **Patika kikapcsolása** (például ha kérik): `forrasok.json`, a `bekapcsolva` értéke legyen `false`, majd indítsd el a gyűjtést. Az árai eltűnnek.
- A gyűjtő betartja a robots.txt szabályait, két másodpercenként egy oldalt kér, megnevezi magát, és elutasításkor leáll.
- A párosítás a termék OGYI-száma, a vonalkód, vagy a név, a hatáserősség, a forma és a kiszerelés egyezése alapján történik. Bizonytalan egyezésnél nem ír árat.
- A NEAK-árnál hatszor drágább vagy olcsóbb árat hibásnak tekinti, és kihagyja.

Az árak tájékoztató jellegűek, a patika oldalán és a gyógyszertárban lévő ár az irányadó.
