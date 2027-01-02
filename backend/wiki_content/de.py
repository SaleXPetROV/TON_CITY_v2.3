# GRAM City Handbuch — Deutsch.
A = {
    "quick-start": dict(
        t="Schnellstart",
        s="Fünf Schritte vom ersten Besuch bis zum eigenen Unternehmen für immer.",
        b="""GRAM City ist ein Wirtschaftsspiel: Unternehmen produzieren Ressourcen, du verkaufst sie an die Stadt und an Spieler und wächst.
1. Nimm dir kostenlos ein Unternehmen: Karte → «Im Verkauf». Es gehört dir {{lease_days}} Tage.
2. Starte eine Schicht: das Unternehmen arbeitet {{shift_hours}} Stunden und legt Ware ins Lager.
3. Verkaufe die Ware: Handel → «Meine» → «Ressource verkaufen».
4. Repariere das Unternehmen, bevor die Haltbarkeit unter 50 % fällt.
5. Bring das Unternehmen vor Ende der Pacht auf Stufe 1 — dann gehört es dir für immer.
> Unten siehst du die Prüfung deines Kontos: was erledigt ist und was als Nächstes kommt.""",
    ),
    "account": dict(
        t="Anmeldung und Konto",
        s="Wie du dich anmeldest, weitere Wege verknüpfst und den Zugang zurückbekommst.",
        b="""Melde dich an, wie du willst:
- **Telegram** — eine Taste; in Telegram öffnet sich das Spiel sofort.
- **E-Mail und Passwort** — eventuell brauchst du einen Code aus einer E-Mail.
- **Google**, eine **TON-Wallet** oder ein **Passkey**, falls du einen hinzugefügt hast.
- Verknüpfe in den Einstellungen mehrere Wege: E-Mail, Telegram, Wallet. So verlierst du den Zugang nicht und spielst im Browser und in Telegram mit demselben Konto.
- Passwort vergessen? Nutze den Link auf dem Anmeldebildschirm — der Code kommt per E-Mail.
- Name, Avatar und Sprache änderst du in den Einstellungen. Auf dem Sicherheitsbildschirm kannst du dich auf allen Geräten gleichzeitig abmelden.
> Ein zweites Konto auf demselben Gerät bringt keinen Vorteil: Geschäfte zwischen solchen Konten zählen weder für Ligen noch für die Saison.""",
    ),
    "balances": dict(
        t="Währungen und Guthaben",
        s="$CITY, GRAM und drei Konten: Haupt-, Bonus- und eingefrorenes Konto.",
        b="""Im Spiel wird alles in **$CITY** gerechnet: 1 GRAM = {{city_per_gram}} $CITY. GRAM ist die TON-Münze — lade nur mit TON auf.
- **Hauptkonto** — du lädst es auf und zahlst davon aus. Verkäufe von Unternehmen ab Stufe 1 landen hier.
- **Bonus** — Spielbelohnungen und Verkäufe eines Unternehmens der Stufe 0. Wird im Spiel ausgegeben, nicht auszahlbar.
- **Eingefroren** — Geld für deine Geschäfte: Ausschreibungen, Pachten. Es kommt zurück oder geht mit dem Geschäft.
> Jeder Kauf zieht zuerst das Bonuskonto ab, dann das Hauptkonto. So werden Boni genutzt, und was du auszahlen kannst, bleibt dir.""",
        show=["Tippe auf das Guthaben — alle drei Konten und die Tasten zum Aufladen und Abheben öffnen sich."],
    ),
    "earning": dict(
        t="Womit du verdienst",
        s="Verkäufe, Verträge, Pachten und Wachstum.",
        b="""- **Ressourcen verkaufen** auf dem Markt — an Spieler und die Stadt. Das Haupteinkommen.
- **Ausschreibungen** — ein Vertrag über tägliche Lieferung: die Ressource geht von selbst raus, das Geld kommt ohne Angebote.
- **Pacht** — verpachte ein Unternehmen ab Stufe 1 tageweise.
- **Upgrades** — je höher die Stufe, desto mehr Ware pro Schicht.
- **Ketten** — Ressourcen der Stufe 1 versorgen Unternehmen der Stufe 2, die wiederum Stufe 3. Kauf Rohstoffe günstiger, verkaufe teurer.
> Denk an die Steuer: jeder Verkauf zahlt eine Steuer nach Stufe der Ressource — siehe [[taxes|Steuern]].""",
    ),
    "interface": dict(
        t="Die Oberfläche",
        s="Das untere Menü, das Menü ☰ und die «?»-Taste auf den Bildschirmen.",
        b="""Unten gibt es fünf Bereiche:
- **Karte** — Städte und Grundstücke.
- **Lager** — deine Ressourcen und Booster.
- **Unternehmen** — deine Produktion: Schichten, Reparaturen, Upgrades.
- **Handel** — der Markt, deine Angebote, Ausschreibungen.
- **Community** — Ligen, Allianzen, Chat.
Im Menü ☰: Handbuch, Verlauf, Belohnungen, Marktplatz, Einstellungen, Hilfe, Regeln, Roadmap.
> Jeder Bildschirm außer «Unternehmen» hat oben eine «?»-Taste — sie öffnet die Artikel zu genau diesem Bildschirm.""",
        show=["Die fünf Bereiche des Spiels. Am Computer stehen sie links in der Seitenleiste.", "Das Menü ☰: Handbuch, Verlauf, Einstellungen, Hilfe und mehr."],
    ),
    "first-days": dict(
        t='Der Plan für deine ersten 3 Tage',
        s='Was zu tun ist, damit das Gratis-Unternehmen für immer dir gehört.',
        b="""Das Gratis-Unternehmen gehört dir {{lease_days}} Tage. Um es zu behalten:
1. Nimm ein Unternehmen auf der Karte.
2. Starte eine Schicht und hol dir die erste Charge Ware.
3. Verkaufe die Ware.
4. Starte alle {{shift_hours}} Stunden eine Schicht — wir erinnern dich.
5. Repariere, wenn die Haltbarkeit sinkt.
6. Bring das Unternehmen vor Ende der Pacht mit $CITY vom Hauptkonto auf Stufe 1.
> Die Belohnung für den Plan ist eine Ressource der Stufe 3 nach Wahl. Sie kommt ins Lager: nicht verkäuflich; den Effekt aktivierst du selbst, wann du willst (für Upgrades zählt sie nicht).""",
    ),
    "notifications": dict(
        t="Benachrichtigungen und Einstellungen",
        s="Woran erinnert wird, Ruhezeiten, der Telegram-Bot und die Sprache.",
        b="""In den Einstellungen wählst du die Erinnerungen: Schichtende, Verschleiß unter 50 %, Lager vor dem Verderb, Preise, Verkäufe.
- **Ruhezeiten** — nachts keine Benachrichtigungen.
- **Telegram-Bot** — Benachrichtigungen kommen auch in Telegram.
- **«Erste Tage»** — Tipps für Neulinge, höchstens 3 am Tag.
- Hier sind auch die Spielsprache und «Guide wiederholen».""",
        show=["Hier schaltest du Benachrichtigungen nach Thema an und aus."],
    ),
    "maps": dict(
        t="Karten und Städte",
        s="So liest du die Karte: Filter, Zoom, Minikarte, «Im Verkauf».",
        b="""Offen ist jetzt die **GRAM-Insel**; die anderen Städte werden gebaut.
- **Filter** nach Unternehmenstyp; **★** — zu deinen Unternehmen fliegen; **%** — nur zeigen, was zum Verkauf steht.
- **+ / −** — Zoom, **⌂** — zurück zur Mitte.
- **Minikarte** — antippen, und die Kamera fliegt dorthin.
- **«Im Verkauf»** unten — alle Unternehmen, die du jetzt übernehmen oder kaufen kannst.
- **🌙** — Nachtmodus; deine Wahl wird gespeichert.""",
        show=["Wähle eine Stadt — ihre Karte öffnet sich."],
    ),
    "zero-business": dict(
        t="Unternehmen der Stufe 0",
        s="Ein Gratis-Unternehmen von der Stadt für {{lease_days}} Tage — so funktioniert es.",
        b="""Jeder Neuling bekommt von der Stadt ein Unternehmen gratis: Karte → «Im Verkauf» → «Kostenlos übernehmen».
- Es gehört dir **{{lease_days}} Tage**. Um es zu behalten, bring es auf Stufe 1. Der Preis ist der Kartenpreis dieses Unternehmens, nur vom Hauptkonto.
- Es arbeitet wie ein normales Unternehmen der Stufe 1: Es produziert in dein Lager. Die Stadt gibt ein Startpaket Rohstoffe für einen Tag; danach kaufst du sie selbst.
- Um 22:00 Uhr Moskauer Zeit an den ersten beiden Miettagen und am Ende der Miete kommt ein Bericht: Schichten, Produktion, Verkäufe und wie viel davon auf deinem **echten** Guthaben wäre, wenn das Unternehmen dir gehörte.
- Den Warenpreis legst du selbst fest, wie alle Spieler. Die Stadt kauft zu ihrem **Ankaufspreis** – für alle Spieler gleich. Das Geld aus Verkäufen geht aufs Bonuskonto.
- Solange es Stufe 0 hat, kann ein anderer Spieler es zum Kartenpreis ×{{zero_mult}} kaufen. Dann gehört es ihm.
- Ein kostenloses Unternehmen kann keine Lieferverträge anbieten: Seine Waren werden nur auf dem Markt verkauft.
- Ohne Upgrade bis zum Ende geht das Unternehmen an die Stadt zurück und das Grundstück wird frei. Mit der Miete werden deine Angebote vom Markt genommen, Kaufaufträge storniert (das Geld kommt zurück) und die Ressourcen im Lager abgeschrieben. Wir warnen 24, 12 und 2 Stunden vorher.
- Verlierst du das Unternehmen — es geht an die Stadt zurück, wird eingezogen oder von einem anderen Spieler gekauft —, wird der in der Mietzeit durch Verkäufe verdiente und noch nicht ausgegebene Bonus mit eingezogen. Boni aus Quests, Geschenken und Empfehlungen bleiben.
> Ein Gratis-Unternehmen gibt es **nur einmal** pro Konto und nur, wenn du noch nie eines der Stufe 1 hattest.""",
        show=["Tippe auf «Im Verkauf» — die Liste der Gratis-Unternehmen der Stadt öffnet sich."],
    ),
    "plots": dict(
        t="Grundstücke",
        s="Jedes Unternehmen hat seinen Platz auf der Karte.",
        b="""Die Karte ist in Plätze geteilt, jeder mit einem Unternehmen eines festen Typs. Den Typ siehst du auf der Karte und in der Platzkarte.
- Einen freien Platz kannst du übernehmen ({{lease_days}} Tage gratis) oder kaufen.
- Der Preis hängt vom Unternehmenstyp und vom Platz ab: näher am Zentrum ist teurer.
- Die Platzkarte zeigt, was das Unternehmen produziert und verbraucht, und die Produktionskette.""",
    ),
    "buy-business": dict(
        t="Ein Unternehmen kaufen",
        s="Ein Unternehmen der Stufe 1 gehört dir für immer, mit Einnahmen aufs Hauptkonto.",
        b="""Kaufen kannst du auf der Karte (ein freier Platz) oder auf dem Marktplatz (das Unternehmen eines anderen Spielers).
- Ein gekauftes Unternehmen hat sofort Stufe 1 und gehört dir für immer.
- Bezahlung: zuerst Bonuskonto, dann Hauptkonto.
- Solange du ein Unternehmen der Stufe 0 hast, kannst du keine anderen kaufen — erst upgraden.
- Wähle nach der Kette: was du als Rohstoff kaufst und wer deine Ware abnimmt.""",
        show=["Der Marktplatz: Unternehmen von Spielern, deine Anzeigen und Pachten."],
    ),
    "districts": dict(
        t="Bezirke und Plätze im Verkauf",
        s="Warum nicht jeder Platz der Karte gekauft werden kann.",
        b="""Die Stadt öffnet sich Schritt für Schritt. Übernehmen oder kaufen kannst du nur einen Platz in einem offenen Bezirk und nur unter denen, die schon im Verkauf sind.
- Plätze öffnen in Gruppen von {{wave_lots}}. Sobald Spieler {{wave_pct}} % der offenen Plätze belegt haben, öffnet sich die nächste Gruppe von selbst.
- Zuerst öffnen Unternehmen der Stufe 1, danach Stufe 2 und dann Stufe 3. Unternehmenstypen und Bezirke öffnen gleichmäßig.
- Alle offenen Plätze stehen unten auf der Karte in der Liste «Im Verkauf».
- Ein geschlossener Bezirk ist auf der Karte zu sehen, aber dort kann noch nichts gekauft werden.
- Die Zahl der Plätze ist begrenzt. Sind alle belegt, kannst du ein Unternehmen nur noch von einem anderen Spieler kaufen — auf dem Marktplatz.""",
    ),
    "tiers": dict(
        t="Unternehmensstufen",
        s="Stufen 1, 2 und 3: was sie produzieren und wie sie sich unterscheiden.",
        b="""Alle Unternehmen und Ressourcen gehören zu drei Stufen.
- **Stufe 1** — Grundressourcen: Energie, Metall, Quarz, Biomasse u. a. Die Stadt kauft sie auch.
- **Stufe 2** — Produkte aus Ressourcen der Stufe 1: Chips, KI-Modelle u. a. Spieler kaufen sie.
- **Stufe 3** — seltene Ressourcen, die Effekte auslösen.
Je höher die Stufe, desto teurer Ware und Reparatur, und desto mehr Lagerplatz.
[[table:taxes]]""",
    ),
    "shift": dict(
        t="Schicht",
        s="Ein Unternehmen produziert nur während einer Schicht — {{shift_hours}} Stunden.",
        b="""Ohne Schicht steht das Unternehmen still: keine Produktion, kein Verschleiß.
1. Unternehmen → Karte des Unternehmens → «Schicht starten».
2. {{shift_hours}} Stunden lang produziert es und verbraucht jede Minute Rohstoffe.
3. Am Schichtende erinnern wir dich — starte die nächste.
> Damit Schichten von selbst starten, aktiviere den Booster «Schicht-Autostart» (Lager → Booster).""",
        show=["Der Status: arbeitet oder steht still.", "Hier ist die Schicht-Taste."],
    ),
    "raw-materials": dict(
        t="Rohstoffe",
        s="Was ein Unternehmen verbraucht und woher du es bekommst.",
        b="""Während der Schicht verbraucht das Unternehmen Rohstoffe — Ressourcen anderer Unternehmen. Wie viel, steht in der Karte rechts, «pro Tag».
- Kauf Rohstoffe auf dem Markt: Handel → «Kaufen».
- Oder schließ eine Ausschreibung ab — die Rohstoffe kommen jeden Tag von selbst.
- Ohne Rohstoffe produziert das Unternehmen weniger.
> Neulinge bekommen mit dem Unternehmen Rohstoffe für einen Tag.""",
        show=["Wie viel das Unternehmen pro Stunde produziert.", "Wie viel Rohstoff es pro Tag verbraucht."],
    ),
    "durability": dict(
        t="Haltbarkeit und Reparatur",
        s="Die 50-%-Grenze: darunter weniger Ware und doppelt teure Reparatur.",
        b="""Während der Schicht nutzt sich das Gebäude ab.
[[table:durability]]
Du zahlst für jeden fehlenden Prozentpunkt. Punkte unter 50 % kosten das Doppelte: bei 1 $CITY pro % kostet die Reparatur ab 46 % 50 + 4×2 = **58 $CITY**.
[[table:repair]]
> Fällt die Haltbarkeit unter 50 %, bekommst du einen Hinweis — im Spiel und in Telegram.""",
        show=["Die aktuelle Haltbarkeit des Gebäudes.", "Die Reparatur-Taste — du zahlst nur die fehlenden Punkte."],
    ),
    "upgrade": dict(
        t='Upgrade',
        s='Höhere Stufe, mehr Ware und Lager; ab Stufe 1 gehört das Unternehmen dir für immer.',
        b="""- **Stufe 0 → 1** kostet den Kartenpreis des Unternehmens, nur vom Hauptkonto. Danach gehört es dir für immer, und die Einnahmen gehen aufs Hauptkonto.
- Dann Stufen bis 10: mehr Ware pro Schicht und ein größeres Lager, aber auch mehr Rohstoffe.
- Ein Upgrade auf Stufe 2 und höher braucht zusätzlich eine Ressource — jeder Unternehmenstyp eine eigene. Unternehmen der Stufe 1 werden mit Waren der Stufe 2 verbessert, die anderen mit Ressourcen der Stufen 2 und 3:
[[table:upgrade_res]]
- Eine Belohnungsressource der Stufe 3 (aus dem Plan oder City Pass) zählt für ein Upgrade nicht — du brauchst eine eigene; die Belohnung lässt sich nur als Effekt aktivieren.
- Der Preis der nächsten Stufe steht auf der Taste «Upgrade».
- Amortisation unter idealen Bedingungen (Schichten ohne Pause, Haltbarkeit ab 50 %, Rohstoffe und Ware zum Marktpreis): Taste «Amortisiert in ~N T.» auf dem Geschäftsbildschirm; das Upgrade-Fenster zeigt, wann sich das Upgrade selbst lohnt. Eine Schätzung, kein Versprechen.
> Ein gepachtetes Unternehmen kann nicht verbessert werden.""",
        show=['Die Upgrade-Taste und ihr Preis.'],
    ),
    "chains": dict(
        t="Produktionsketten",
        s="Was woraus entsteht.",
        b="""Ressourcen der Stufe 1 sind Rohstoffe für Stufe 2, und die der Stufe 2 für Stufe 3.
- Die Platzkarte auf der Karte hat eine «Produktionskette»: was das Unternehmen verbraucht und wohin seine Ware geht.
- Bau entlang einer Kette: kauf Rohstoffe bei deinen Kettennachbarn und verkaufe an die, die deine Ware brauchen.""",
    ),
    "patron-buffs": dict(
        t='Unternehmens-Effekte und Förderer',
        s='Ein Unternehmen der Stufe 3 kann Förderer werden und seinen Schützlingen einen Effekt geben.',
        b="""Jedes Unternehmen kann einen Förderer wählen — ein Unternehmen der Stufe 3.
- Der Besitzer des Förderers wählt für die Schützlinge einen der Effekte unten.
- Der Förderer bekommt 1 % der Einnahmen seiner Schützlinge.
- Den Förderer kannst du erst nach einer Pause wechseln.
[[table:patrons]]
- Der Effekt eines Unternehmens steht in seiner Karte.
- Effekte der Ressourcen der Stufe 3 sind etwas anderes: sie werden im Lager aktiviert — siehe [[t3-buffs|Effekte der Ressourcen der Stufe 3]].""",
    ),
    "skins": dict(
        t="Skins",
        s="Ein anderes Aussehen des Unternehmens auf der Karte; manche Skins geben einen Buff.",
        b="""Ein Skin ändert das Aussehen des Gebäudes auf der Karte. Der Skin gehört dir: Setze ihn auf jedes deiner Unternehmen, zu dem er passt.
- Skins gibt es für Partneraufgaben und für Preisplätze in einer Saison.
- Manche Skins geben einen Buff. Er wirkt nur auf das Unternehmen, auf dem der Skin steht; ein Rabatt auf die Verkaufssteuer oder die Auszahlungsgebühr wirkt auf das ganze Konto, solange der Skin auf einem deiner Unternehmen steht.
- Ein Skin mit Buff steht immer nur auf einem Unternehmen: Setzt du ihn woanders hin, verlässt er das erste. Ein Skin ohne Buff kann auf beliebig vielen Unternehmen stehen.
- Der Skin-Buff belegt keinen Booster-Platz und addiert sich zu den [[t3-buffs|Ressourcen-Buffs der Stufe 3]].
- Ein gepachtetes Unternehmen kann den Skin nicht wechseln, und ein Skin mit Buff lässt sich bis zum Ende der Pacht nicht davon wegnehmen.""",
    ),
    "business-sale": dict(
        t="Ein Unternehmen verkaufen",
        s="So verkaufst du ein Unternehmen auf dem Marktplatz, und welche Steuer anfällt.",
        b="""Ein Unternehmen ab Stufe 1 kannst du zu deinem Preis auf den Marktplatz stellen.
- Der Verkäufer zahlt eine Steuer nach der Stufe des Unternehmens:
[[table:taxes]]
- Sichert das Unternehmen einen Kredit, zahl zuerst den Kredit zurück.
- Ein verpachtetes Unternehmen kann während der Pacht nicht verkauft werden.
- Das Geld kommt in dem, womit der Käufer zahlt: Hauptgeld aufs Hauptkonto, Bonus aufs Bonuskonto, eine gemischte Zahlung nach Steuer im selben Verhältnis. Genauso beim Kauf eines Unternehmens von einem anderen Spieler auf der Karte.
> Ein Unternehmen der Stufe 0 ist nicht verkäuflich: es gehört dir erst nach dem Upgrade.""",
        show=["Der Marktplatz: der Reiter mit deinen Anzeigen — hier stellst du ein Unternehmen ein."],
    ),
    "rental": dict(
        t="Pacht",
        s="Verpachte dein Unternehmen tageweise oder pachte ein fremdes.",
        b="""Der Besitzer eines Unternehmens ab Stufe 1 kann es verpachten: Preis pro Tag und Dauer bis {{rent_max_days}} Tage.
- Der Pächter friert sofort die Pacht für die ganze Dauer plus eine Kaution ein. Jeden Tag bekommt der Besitzer die Tagespacht abzüglich {{rent_fee}} % Provision.
- Während der Pacht arbeitet das Unternehmen für den Pächter: Ware, Rohstoffe und Reparaturen sind seine.
- Ein gepachtetes Unternehmen kann nicht verkauft, verbessert oder umgeskinnt werden.
- Die Kaution geht an den Pächter zurück, wenn das Unternehmen nicht stark abgenutzt wurde.""",
    ),
    "seizure": dict(
        t="Beschlagnahme",
        s="Wann die Stadt ein Unternehmen einzieht.",
        b="""Ein Unternehmen wird in zwei Fällen beschlagnahmt.
- **Keine Aktivität.** In beliebigen {{act_days}} Tagen musst du {{act_buy}} Stück kaufen oder {{act_sell}} Stück auf dem Markt verkaufen — siehe [[activity-rule|Aktivitätsregel]].
- **Kreditschulden.** Der Kredit ist überfällig und seit {{credit_days}} Tagen gab es keine Zahlung. Jede Zahlung hebt den Verzug auf.
GRAM CITY stellt das beschlagnahmte Unternehmen zum Verkauf. Der Erlös tilgt zuerst die Schuld, der Rest geht an den früheren Besitzer.
> 3 Tage vor einer Beschlagnahme erinnern wir dich im Spiel und in Telegram.""",
    ),
    "resources": dict(
        t="Ressourcen",
        s="Was im Lager liegt und wie sich Ressourcen unterscheiden.",
        b="""Im Lager liegt alles, was deine Unternehmen produziert und du gekauft hast.
[[table:weights]]
- Unter jeder Ressource — was sie jetzt wert ist.
- Ressourcen der Stufe 3 kannst du verkaufen oder als Effekt aktivieren.
- Eine als Belohnung erhaltene Ressource liegt getrennt: sie ist nicht verkäuflich.""",
        show=["Das Lager: Platz und Wert deiner Ressourcen."],
    ),
    "capacity": dict(
        t="Kapazität und Gewichte",
        s="Wie viel ins Lager passt.",
        b="""Der Lagerplatz ist begrenzt. Die Kapazität ist die Summe der Lager all deiner Unternehmen; höhere Stufe, größeres Lager.
[[table:weights]]
- Angebote auf dem Markt belegen ebenfalls Platz.
- Was nicht hineinpasst, verdirbt schneller — siehe [[spoilage|Verderb]].""",
        show=["Belegter und freier Lagerplatz."],
    ),
    "warehouse-value": dict(
        t="Geschätzter Lagerwert",
        s="Was alles, was du hast, wert ist.",
        b="""Über der Ressourcenliste steht der geschätzte Lagerwert: was alle deine Ressourcen zu aktuellen Preisen kosten würden.
- Unter jeder Ressource ihr Wert.
- Es ist eine Schätzung: der echte Preis ist der, zu dem du verkaufst.""",
        show=["Der geschätzte Wert des ganzen Lagers."],
    ),
    "spoilage": dict(
        t="Verderb um {{spoil_time}}",
        s="Jeden Tag verdirbt ein Teil der Ware im Lager.",
        b="""Jeden Tag um **{{spoil_time}} Uhr Moskauer Zeit** verderben **{{spoil_in}} %** der Ware im Lager und **{{spoil_over}} %** von allem über dem Limit. Gezählt wird in ganzen Stück; Ressourcen der Stufe 3 verderben nicht.
- Der Verderb trifft alle Ressourcen gleich.
- Angebote auf dem Markt verderben nicht.
- Der Booster «Lagerschutz» verhindert ihn.
> Nicht horten — verkaufe vor {{spoil_time}} Uhr. Abends schicken wir eine Erinnerung.""",
        show=["Das Lager: was hier liegt, verdirbt um {{spoil_time}} Uhr."],
    ),
    "boosters": dict(
        t='Booster',
        s='Schicht-Autostart, Lagerschutz, alles reparieren, ×2 EP — was sie bringen.',
        b="""Booster aktivierst du unter Lager → Booster. Sie sind nicht verkäuflich.
[[table:boosters]]
- Hier liegen auch geschenkte Ressourcen der Stufe 3 (für Tutorial, Aufgaben, City Pass; sechseckiges Symbol und ein Name wie „Neuro-Kern-Booster“): verkaufen kann man sie nicht, nur als Effekt aktivieren, siehe [[t3-buffs|Effekte der Ressourcen der Stufe 3]]. Eigene Ressourcen der Stufe 3 liegen im Lager.
- Höchstens zwei Booster und Effekte wirken gleichzeitig.
- Bis zu 10 Booster (eigene Stufe-3-Ressourcen aus dem Lager zählen nicht). Ohne Platz nimm statt des neuen 50 $CITY (mit VIP — Founder Pass oder City Pass Premium — 100 $CITY) aufs Bonusguthaben oder mach Platz und hol ihn innerhalb von 7 Tagen — danach wird automatisch getauscht. Booster schalten sich nie selbst ein — nur du aktivierst sie.
> Booster sind Belohnungen des City Pass: einer auf jeder Stufe, auf dem Premium-Pfad mehr.""",
        show=['Der Reiter «Booster»: was du hast und was gerade wirkt.'],
    ),
    "t3-buffs": dict(
        t='Effekte der Ressourcen der Stufe 3',
        s='Was jede Ressource der Stufe 3 bringt und wie du sie aktivierst.',
        b="""Jede Ressource der Stufe 3 lässt sich als Effekt aktivieren — ein zeitweiser Vorteil für alle deine Unternehmen.
[[table:t3buffs]]
1. Geschenkte Ressource: Lager → Booster. Eigene: Lager → Ressourcen → Karte der Ressource.
2. Tippe neben der Ressource auf «Aktivieren» — 1 Stück wird verbraucht.
3. Der Effekt wirkt die angegebene Zeit; die Restzeit steht unter «Gerade aktiv».
- Woher: Unternehmen der Stufe 3 produzieren sie, Spieler verkaufen sie auf dem Markt, der City Pass gibt sie als Belohnung. Eine gibt es gratis für den [[first-days|3-Tage-Plan]].
- Eine Belohnungsressource ist nicht verkäuflich und nicht für ein [[upgrade|Upgrade]] nutzbar — sie lässt sich nur als Effekt aktivieren.
- Derselbe Effekt kann nicht doppelt laufen; höchstens zwei Booster und Effekte gleichzeitig.
- Alle Buffs, Booster und der Schutzherr addieren sich nur bis zu einer Grenze: Ausstoß höchstens ×1,30, Rohstoffverbrauch mindestens ×0,80, Chance auf doppelten Ausstoß höchstens 10 %. Erreicht ein Unternehmen die Grenze, zeigt es seine Karte.
> Eine Ressource aktiviert sich nie von selbst: sie wartet im Lager, bis du «Aktivieren» tippst.""",
        show=['Der Reiter «Booster»: geschenkte Ressourcen der Stufe 3 und die Taste «Aktivieren».'],
    ),
    "buy": dict(
        t='Ressource kaufen',
        s='Das Orderbuch, Limit- und Markt-Order.',
        b="""Handel → „Handel“ — das Orderbuch einer Ressource. Wähle oben die Ressource.
1. Tippe auf „Kaufen“.
2. **Limit**-Order: gib einen Preis ein — sie kauft alles, was zu diesem Preis oder billiger angeboten wird; der Rest wartet im Buch. Das Geld für den Rest ist eingefroren und kommt beim Abbrechen zurück.
3. **Markt**-Order: kauft sofort aus dem Buch, vom niedrigsten Preis aufwärts; was nicht da ist, bleibt nicht stehen.
4. Menge in ganzen Stück; Orderwert = Preis × Menge, beide rechnen sich um.
5. „Max. Kauf“ zählt Geld und Lagerplatz.
- Gehandelt wird zum Preis der Order, die schon im Buch war: Ist dein Limit höher, kommt die Differenz sofort zurück.
- Zahlung: erst das Bonusguthaben, dann das Hauptguthaben. „+“ am Guthaben — aufladen.
- Kaufen kannst du, sobald du ein eigenes Geschäft hast.""",
        show=['Oben die Ressource, rechts das Buch.', 'Links das Orderformular.'],
    ),
    "sell": dict(
        t='Ressource verkaufen',
        s='Verkaufsorder, Preis, Steuer, {{lot_hours}} Stunden.',
        b="""Handel → „Handel“ → „Verkaufen“. Die Ware verlässt sofort das Lager und wartet im Buch auf einen Käufer.
1. Wähle oben die Ressource.
2. **Limit**-Order: dein Preis pro Stück (auf den Cent). Gibt es Käufer zu diesem Preis oder höher, wird ein Teil sofort verkauft — zu ihrem Preis.
3. **Markt**-Order: verkauft sofort an die Käufer im Buch, vom höchsten Preis abwärts; Unverkauftes kommt ins Lager zurück.
4. Gib die Menge ein und tippe auf „Verkaufen“. Steuer und netto stehen über der Taste.
- Wohin das Geld geht: ohne Unternehmen oder mit einem der Stufe 0 aufs Bonuskonto, egal womit der Käufer zahlt. Mit einem Unternehmen ab Stufe 1 in dem, womit der Käufer zahlt: Hauptgeld aufs Hauptkonto, Bonus aufs Bonuskonto, eine gemischte Zahlung nach Steuer im selben Verhältnis.
[[table:taxes]]
> Eine Order ohne Verkauf geht nach {{lot_hours}} Stunden ins Lager zurück. Den Preis legst du selbst fest – auch mit einem Geschäft der Stufe 0.""",
        show=['„Verkaufen“ — aus dem Lager verkaufen.'],
    ),
    "edit-lot": dict(
        t='Meine Orders',
        s='Fortschritt, Abbrechen, Verlauf.',
        b="""Unter dem Buch — alle deine offenen Orders, Kauf und Verkauf.
- Du siehst Preis, ausgeführte Menge und was eingefroren ist (Geld oder Ware).
- **„Abbrechen“** nimmt die Order heraus: der Rest an Geld oder Ware kommt zurück.
- Die Taste rechts von „Orders“ — dein Handelsverlauf.
- Verkaufsorders: eine pro Geschäft (ohne Geschäft eine); Kauforders: bis zu 10.
- Nur eine Order, die im Buch wartet, belegt einen Platz. Sind alle Plätze belegt, aber eine passende Gegenorder ist da, geht der Handel trotzdem sofort durch; was nicht gekauft oder verkauft wurde, bleibt nicht im Buch.""",
        show=['Deine Orders: Fortschritt und „Abbrechen“.'],
    ),
    "city-market": dict(
        t="Die Stadt auf dem Markt",
        s="Was die Stadt kauft und wann.",
        b="""Der Stadtmarkt ist ein Sicherheitsnetz für Neulinge und einen dünnen Markt. Er kauft unter und verkauft über dem Tabellenpreis — mit Spielern verdienst du mehr.
- Die Stadt kauft nur Ressourcen der **Stufe 1**.
- Den ersten Verkauf eines Neulings kauft sie fast sofort.
- Alles, was die Stadt von Spielern kauft, zahlt sie nur aufs Bonuskonto – egal, welche Stufe das Unternehmen des Verkäufers hat. Sie kauft zu ihrem Ankaufspreis (die Order der Stadt im Orderbuch).
- Alles Gekaufte stellt die Stadt wieder auf den Markt.
- Wie viel Vorrat die Stadt hält, hängt von der Nachfrage ab: je mehr Tagesverkäufe und aktive Verkäufer, desto größer der Vorrat, bis zu einer Obergrenze.""",
    ),
    "tenders": dict(
        t="Ausschreibungen",
        s="Ein Vertrag über tägliche Lieferung.",
        b="""Eine Ausschreibung ist eine Bestellung: «ich brauche X Stück einer Ressource pro Tag zu diesem Preis».
1. Handel → «Verträge» → «Börse»: offene Bestellungen der Spieler.
2. Schick ein Angebot. Ohne Antwort schließt es nach 72 Std.
3. Wird es angenommen, geht die Ressource täglich von selbst raus und das Geld kommt ohne Angebote (abzüglich Steuer).
- «Einkäufe» — deine Bestellungen, «Lieferungen» — deine Verträge.
- Lieferung: Zur Lieferzeit verlässt die Ware das Lager des Lieferanten und fährt über die Straßen der Insel zu dir — je nach Weg {{dl_min}} bis {{dl_max}} Min. Den Lkw sehen alle, seinen Weg nur du und der Lieferant.
- Ein Lkw unterwegs kann „Jetzt liefern“: {{dl_speed}} $CITY pro verbleibender Minute (mindestens {{dl_fee}}). Zahlen kann der Käufer oder der Lieferant.
- Einen Blackout gibt es nur, wenn die Verwaltung ihn ausruft (normalerweise ist die Stadt beleuchtet). Im Blackout braucht der Lkw durch einen dunklen Bezirk 1,5-mal so lange — er hält nicht an, er fährt langsamer, und die Ankunft verschiebt sich. Passt die Ladung nicht ins Lager, wartet sie am Tor und wird von selbst entladen, sobald Platz ist.
- Fracht, die am Tor wartet, verdirbt wie Ware über dem Lagerlimit — {{spoil_over}} % pro Tag — und wird nach 14 Tagen am Tor abgeschrieben.
- Bezahlung einer Lieferung: zuerst das Bonusguthaben, dann das Hauptguthaben. Die bei Vertragsschluss gesperrte Kaution für 2 Tage bezahlt keine Lieferungen.
> Fehlt Ware oder Geld, hast du 24 Stunden Zeit; danach platzt der Vertrag mit einer Strafe.""",
        show=["Öffne «Verträge».", "«Börse» — offene Bestellungen der Spieler."],
    ),
    "contracts": dict(
        t="Kooperationsverträge",
        s="Lieferung zwischen Unternehmen — und der Effekt des Förderers.",
        b="""Ein Kooperationsvertrag ist eine tägliche Lieferung einer Ressource von einem Unternehmen an ein anderes, bis zu 90 Tage.
- Der Lieferant legt Ressource, Tagesmenge, Preis und Dauer fest.
- Jede Lieferung zahlt die Verkaufssteuer der Ressourcenstufe (Steuer-Effekte gelten). Ein kostenloses Unternehmen (Stufe 0) kann keine Lieferverträge anbieten. Ein Lieferant ohne verbleibendes Unternehmen wird auf dem Bonusguthaben bezahlt.
- Ist der Lieferant ein Unternehmen der Stufe 3, wirkt sein Effekt auf das empfangende Unternehmen, solange der Vertrag läuft.
- Er kann jederzeit gekündigt werden; Geliefertes bleibt beim Empfänger.
- Ein Vertrag versorgt nur die Unternehmen mit Rohstoffen, deren ganzen Tagesbedarf seine Menge deckt. Im Vertrag lässt sich festlegen, welche Unternehmen er beliefert: Sie werden zuerst versorgt.""",
    ),
    "analytics": dict(
        t="Preisanalyse",
        s="Diagramme, Trends, Volumen.",
        b="""Analyse — Preisdiagramme für jede Ressource.
- Wo der Verkauf lohnt und was günstiger zu kaufen ist.
- Wie viel pro Tag verkauft wird und wie sich der Preis bewegt.
- Öffnet sich mit der Taste «Analyse» auf dem Bildschirm «Unternehmen».""",
        show=["Tippe auf «Analyse» — die Preisdiagramme öffnen sich."],
    ),
    "taxes": dict(
        t="Steuern",
        s="Sätze nach Stufe und wohin die Steuer geht.",
        b="""Jeder Ressourcenverkauf zahlt eine Steuer nach Stufe der Ressource. Die Verwaltung legt die Sätze fest; unten die aktuellen.
[[table:taxes]]
- Den Nettobetrag siehst du vor dem Einstellen.
- Ein Teil der Steuer ({{ref_pct}} % des Geschäfts) geht an den, der den Verkäufer eingeladen hat — der Verkäufer verliert nichts.
- Effekte von Ressourcen der Stufe 3 können die Handelsgebühr senken.""",
    ),
    "deposit": dict(
        t="Aufladen",
        s="So kommen GRAM aufs Hauptkonto.",
        b="""1. Tippe auf das Guthaben → «Aufladen».
2. Verknüpfe direkt in diesem Fenster eine Wallet: Tonkeeper, Telegram Wallet oder eine andere.
3. Gib den Betrag ein (ab {{deposit_min}} GRAM) und bestätige die Überweisung in der Wallet. **GRAM ist die TON-Münze — sende nur TON.**
4. Das Geld kommt von selbst aufs Hauptkonto, meist in wenigen Minuten: 1 GRAM = {{city_per_gram}} $CITY.
- Das Spiel erkennt dich an der Wallet, von der die Überweisung kam. Sende nur von der Wallet, die mit deinem Konto verknüpft ist.
- Vor dem Verknüpfen gesendet? Verknüpfe die Wallet — die Überweisung wird dann von selbst gutgeschrieben.
- Du hast einen Promocode? Gib ihn im selben Fenster auf dem Reiter für Promocodes ein.
> Nach 30 Minuten nichts da? Schreib dem [[support|Support]] und schick den Link zur Überweisung.""",
        show=["Tippe auf das Guthaben — dort ist «Aufladen»."],
    ),
    "withdraw": dict(
        t="Auszahlung",
        s="Was auszahlbar ist und was du dafür brauchst.",
        b="""Auszahlbar ist nur das **Hauptkonto**, das Bonuskonto nicht.
1. Tippe auf das Guthaben → «Abheben».
2. Gib den Betrag ein (ab {{withdraw_min}} GRAM) und bestätige mit einem 2FA-Code oder Passkey.
3. Der Antrag wird geprüft und an deine Wallet geschickt.
- Die Gebühr beträgt {{withdraw_fee}} %. Über die Bank eines Spielers geht es schneller, mit der Gebühr der Bank (bis {{instant_fee_max}} %).""",
        show=["Tippe auf das Guthaben — dort ist «Abheben»."],
    ),
    "security": dict(
        t="Warum 2FA und Passkey",
        s="Ohne sie keine Auszahlung — und das ist der Grund.",
        b="""Die Auszahlungs-Wallet wird in den Einstellungen geändert. Wer in dein Konto gelangt — Telefon, E-Mail oder Telegram —, könnte seine eigene verknüpfen.
- **2FA** — ein Code aus einer Authenticator-App.
- **Passkey** — Fingerabdruck oder Gesicht auf deinem Gerät.
Ohne Code oder Passkey geht keine Auszahlung durch.
- Ein neues Auszahlungs-Wallet oder ein neuer Passkey pausiert Auszahlungen für 24 Std., und du bekommst eine Benachrichtigung. Warst du das nicht? Melde dich sofort beim Support.
> Der Support fragt nie nach Codes, Passwörtern oder der Seed-Phrase.""",
        show=["Schalte 2FA ein — ein Code aus einer App.", "Oder füge einen Passkey hinzu — Fingerabdruck oder Gesicht."],
    ),
    "history": dict(
        t="Verlauf",
        s="Jeder Kauf, Verkauf, jede Steuer und Belohnung.",
        b="""Menü ☰ → Verlauf — alle Vorgänge auf deinem Guthaben.
- Filter nach Typ: Käufe, Verkäufe, Steuern, Belohnungen, Aufladungen, Auszahlungen.
- Jeder Vorgang zeigt Betrag, Konto (Haupt- oder Bonuskonto) und Uhrzeit.""",
        show=["Filter nach Vorgangstyp."],
    ),
    "credit": dict(
        t="Kredit gegen ein Unternehmen",
        s="Geld jetzt, ein Teil der Einnahmen zahlt ihn zurück.",
        b="""Nimm $CITY mit einem Unternehmen als Sicherheit auf — beim Staat oder bei der Bank eines Spielers. Ein Teil deiner Einnahmen in Hauptgeld tilgt ihn von selbst; Bonuseinnahmen (auch Verkäufe an die Stadt) tilgen keinen Kredit.
- Nur gegen ein Unternehmen ab Stufe 1, bis {{credit_max}} % seines Werts.
[[table:credit]]
- {{credit_days}} Tage keine Zahlung (eine Bank legt ihre eigene Frist fest) — der Kredit ist überfällig, der Zins verdoppelt sich.
- Weitere {{credit_days}} Tage Verzug ohne eine Zahlung — das Unternehmen wird beschlagnahmt. Jede Zahlung hebt den Verzug auf.
- Das beschlagnahmte Unternehmen wird verkauft; aus dem Erlös gehen Kredit und doppelter Zins ab: Zins {{credit_rate}} % → Kredit × {{credit_back}}. Der Rest gehört dir.""",
        show=["Die Taste «Kredit aufnehmen»."],
    ),
    "banks": dict(
        t="Banken der Spieler",
        s="GRAM Bank: Kredite und schnelle Auszahlungen von Spielern.",
        b="""Der Besitzer eines GRAM-Bank-Unternehmens ist eine Bank.
- Er verleiht an Spieler zu seinem Zins (höchstens {{bank_rate_max}} %).
- Er wickelt schnelle Auszahlungen mit eigener Gebühr ab (bis {{instant_fee_max}} %).
- Es arbeiten nur Banken mit mindestens 50 % Haltbarkeit.""",
    ),
    "daily-login": dict(
        t="Täglicher Login",
        s="Die Belohnung wächst {{daily_days}} Tage in Folge.",
        b="""Komm jeden Tag — die Belohnung wächst: von {{daily_first}} bis {{daily_last}} $CITY am Tag {{daily_days}}.
- Um sie abzuholen, erfülle ein Tagesziel.
- Außerdem muss dein Empfehlungslink in der Bio deines Telegram-Profils stehen: Der Bot prüft sie beim Abholen. Den Link findest du auf der Karte des täglichen Logins.
- Verpasst du einen Tag, beginnt die Serie neu. Ein Serienschild rettet einen verpassten Tag.
- Belohnungen gehen aufs Bonuskonto.
- {{cb_days}} Tage oder länger weg? Unter «Aufgaben» wartet ein Rückkehrgeschenk: $CITY aufs Bonuskonto und Schutz des Lagers vor Verderb. Nach {{cb_big_days}} Tagen ist das Geschenk größer und enthält ein Serienschild.""",
        show=["Die Karte des täglichen Logins."],
    ),
    "quests": dict(
        t="Aufgaben und Ziele",
        s="Einsteigerweg, Tages- und Wochenziele.",
        b="""- **Einsteigerweg** — 7 Ziele nacheinander: Unternehmen, Schicht, Kauf, Angebot, Verkauf, Reparatur, Upgrade.
- **Tagesziele** — 3 pro Tag, **Wochenziele** — 3 weitere.
- Der Fortschritt zählt sich selbst — tippe nur auf «Abholen».
- Belohnungen aufs Bonuskonto und als City-Pass-EP. Alle Wochenziele bringen einen Serienschild.""",
        show=["Die Ziele des Tages."],
    ),
    "partner-tasks": dict(
        t="Partneraufgaben",
        s="Abos und Aktionen bei Partnern — für $CITY und Skins.",
        b="""Aufgaben → «Partner»: einen Kanal abonnieren, die App eines Partners öffnen u. a.
- Die Belohnung sind $CITY aufs Bonuskonto, manchmal ein Skin.
- Manche Aufgaben brauchen ein verbundenes Telegram.
- Manchmal gibt es unter «Aufgaben» auch Werbeaufgaben: ein Video ansehen oder die Aufgabe eines Werbekunden erledigen. Die Belohnung sind $CITY aufs Bonuskonto; die Zahl pro Tag ist begrenzt.""",
        show=["Der Reiter mit Partneraufgaben."],
    ),
    "city-pass": dict(
        t="City Pass",
        s="Eine Saison mit {{pass_levels}} Stufen: EP und Belohnungen.",
        b="""City Pass ist eine Saison mit {{pass_levels}} Stufen.
- EP gibt es für Tages- und Wochenziele, Schichten, Reparaturen, Verkäufe an Spieler und die Login-Serie.
- **Gratis-Pfad** — eine Belohnung auf jeder Stufe: Booster, Ressourcen der Stufe 3, Schilde.
- **Premium** — zusätzliche Belohnungen auf den Stufen 1, 5, 10…; wird vom Hauptkonto gekauft.
- Premium macht Ihr **Lager ×{{pass_storage}}** für die Saison und die Tage danach, solange Belohnungen abgeholt werden können. Unter den Premium-Belohnungen gibt es auch normale Ressourcen: Sie kommen direkt ins Lager, dafür braucht es freien Platz.
- Hol Belohnungen mit der Taste «Abholen» ab.""",
        show=["Deine Stufe und die Saison-EP."],
    ),
    "referrals": dict(
        t="Empfehlungen",
        s="Lade Freunde ein — bekomm einen Teil der Steuer auf ihre Verkäufe.",
        b="""Die Taste 👥 oben auf «Unternehmen» enthält deinen Link.
- Ein Freund spielt über deinen Link — du bekommst {{ref_pct}} % der Summe seiner Marktverkäufe.
- Das ist ein Teil der Steuer: dein Freund verliert nichts.
- Dort siehst du auch die Eingeladenen und was sie gebracht haben.
- Manchmal läuft ein Empfehlungswettbewerb: eine Belohnung für jeden aktiven Freund und Preise für die besten drei. Bedingungen, Tabelle und Restzeit stehen im Fenster des Wettbewerbs, das sich von selbst öffnet.""",
        show=["Tippe auf 👥 — dein Link und deine Freunde öffnen sich."],
    ),
    "chat": dict(
        t="Chat",
        s="Der allgemeine Chat und der Allianz-Chat.",
        b="""Der allgemeine Chat aller Spieler und der Chat deiner Allianz.
- Verabrede Geschäfte und teile Tipps.
- Jede Nachricht lässt sich per Taste übersetzen.
- Folge keinen fremden Links und teile nie Codes — siehe [[safety|Sicherheit]].""",
        show=["Chat-Kanäle: allgemein und Allianz."],
    ),
    "leagues": dict(
        t="Ligen",
        s="Ein wöchentlicher Wettbewerb unter Gleichen.",
        b="""Jede Woche bist du in einer Gruppe gleich starker Spieler.
- Punkte für Ziele, Schichten, Reparaturen, Verkäufe (an Spieler und die Stadt) und die Login-Serie.
- Die Besten steigen auf: Bronze → Silber → Gold → Platin → Diamant.
- **‹ ›** — andere Ligen, **«Ganze Division»** — alle Spieler, Suche und Freunde.
- Wochenpreise — $CITY aufs Bonuskonto und Serienschilde.
> Verkäufe zwischen verknüpften Konten (ein Gerät) zählen nicht.""",
        show=["Blättere mit den Pfeilen durch die Ligen.", "Der Ranglisten-Schalter."],
    ),
    "alliances": dict(
        t="Allianzen",
        s="Teams von Spielern: Kasse, Chat, Stufen.",
        b="""Eine Allianz ist ein Team: gemeinsame Kasse, Chat und Stufen.
- Beitreten kannst du sofort — offen, auf Anfrage oder per Einladung.
- Eine eigene gründen: City Pass Stufe {{alliance_level}}, ein Unternehmen und {{alliance_cost}} $CITY.
- Allianz-EP sind 10 % der City-Pass-EP der Mitglieder (höchstens {{axp_cap}} pro Tag von einem Spieler); du verlierst nichts. EP erhöhen die Stufe der Allianz.
- „Allianz-EP der Woche“ — wie viele EP die Allianz seit Montag (MSK) gesammelt hat; am Montag beginnt es bei null.
- Stufen: 10 → 100 Plätze (+10 pro Stufe). Boni für jedes Mitglied: Lager +5 % (Stufe 2), Reparatur −5 % (Stufe 3), Produktion +3 % (Stufe 4; +5 % auf Stufe 10), Verkaufssteuer −1 Pkt. (Stufe 5).
- Jede Allianz lässt sich aus der Liste öffnen: Mitglieder, wer wie viele EP beigetragen hat, Boni — und gleich beitreten oder anfragen.
- Verlässt du eine Allianz selbst, produzieren alle deine Unternehmen {{leave_days}} Tage lang {{leave_step}} % weniger. Jeder weitere Austritt in dieser Zeit bringt nochmals {{leave_step}} % und startet die Frist neu. Bei −{{leave_max}} % kannst du bis zum Ende der Frist keiner Allianz beitreten, keine Anfrage senden und keine eigene gründen. Wirst du entfernt oder die Allianz aufgelöst, gibt es keinen Abzug.
- Auszahlungen aus der Kasse gehen aufs Bonuskonto.""",
        show=["Der Reiter «Allianz»."],
    ),
    "leaderboard": dict(
        t="Rangliste",
        s="Die Besten nach Guthaben, Einnahmen, Unternehmen und Handel.",
        b="""Die Rangliste zeigt die besten Spieler. Sortierung:
- nach Guthaben, Einnahmen, Zahl der Unternehmen, Zahl der Grundstücke, Handelsvolumen.
- Dein Platz steht unten in der Liste.""",
    ),
    "profile": dict(
        t="Spielerprofil",
        s="Statistik, Allianz, Founder Pass.",
        b="""Tippe auf deinen Avatar — dein Profil öffnet sich: Statistik, Allianz, City-Pass-Stufe.
- Profile anderer Spieler öffnen sich aus dem Chat und den Ranglisten.""",
        show=["Dein Profil."],
    ),
    "activity-rule": dict(
        t="Aktivitätsregel",
        s="Die Stadt nimmt Unternehmen von denen, die nicht handeln.",
        b="""In beliebigen **{{act_days}} Tagen** musst du **{{act_buy}} Stück kaufen** oder **{{act_sell}} Stück verkaufen** auf dem Markt — eines von beiden reicht.
- Bleiben 3 Tage bis zur Beschlagnahme, erinnern wir dich im Spiel und in Telegram.
- Unten deine Zahlen der letzten {{act_days}} Tage.""",
    ),
    "zero-limits": dict(
        t="Grenzen der Stufe 0",
        s="Was nicht geht, solange das Unternehmen Stufe 0 hat.",
        b="""Solange du ein Unternehmen der Stufe 0 hast:
- kannst du kein anderes Unternehmen kaufen und keinen Kredit aufnehmen;
- gehen Verkaufserlöse aufs Bonuskonto;
- kannst du das Unternehmen weder verkaufen noch verpachten;
- kann ein anderer Spieler es zum Kartenpreis ×{{zero_mult}} kaufen.
Das Upgrade auf Stufe 1 hebt alle Grenzen auf.""",
    ),
    "safety": dict(
        t="Sicherheit und Betrug",
        s="So verlierst du weder Konto noch Geld.",
        b="""- Der Support fragt **nie** nach 2FA-Codes, Passwörtern oder der Seed-Phrase.
- Folge keinen Links aus privaten Nachrichten «von der Verwaltung».
- Schalte 2FA oder einen Passkey ein — ohne sie keine Auszahlung.
- Handle nur über den Markt und Ausschreibungen: «schick mir Geld, ich schick dir die Ressource» ist Betrug.
> Verdächtige Nachricht? Melde sie im Chat oder schreib dem Support.""",
    ),
    "faq": dict(
        t="Häufige Fragen",
        s="Kurze Antworten auf das Wichtigste.",
        b="""# Warum ist meine Ware verschwunden?
Jeden Tag um {{spoil_time}} Uhr Moskauer Zeit verdirbt ein Teil — siehe [[spoilage|Verderb]]. Ein unverkauftes Angebot kommt nach {{lot_hours}} Stunden ins Lager zurück.
# Warum produziert mein Unternehmen nicht?
Keine Schicht, keine Rohstoffe oder Haltbarkeit bei 0 %.
# Warum kann ich Boni nicht auszahlen?
Das Bonuskonto wird nur im Spiel ausgegeben.
# Warum hat die Stadt mein Angebot nicht gekauft?
Die Stadt kauft nur Stufe 1 und nur zu ihrem Preis oder darunter.
# Wo ist mein Gratis-Unternehmen?
Die Pacht von {{lease_days}} Tagen lief ohne Upgrade ab, oder ein anderer Spieler hat es gekauft.
# Warum kam mein Wochenpreis im Spiel nicht an?
Die Preise der Plätze 1–5 kommen am Montag um 00:00 MSK aufs Bonusguthaben. Platz N wird nur bezahlt, wenn die Wertung mindestens 2×N Spieler hat. Gewertet wird dein bestes Spiel mit Versuch — Training zählt nicht. Mehr — [[games|Spiele]].
# Warum gab ein Spiel keine XP?
Nur Spiele mit Belohnung (mit Versuch) geben XP; Training nicht. Spiel-XP pro Tag sind begrenzt — ist die Grenze erreicht, komm morgen wieder.
# Warum meldet das Spiel, dass gerade sehr viele Spieler da sind?
Der Server ist ausgelastet. Nichts wurde ausgeführt oder abgebucht — versuche es in ein paar Sekunden erneut.
# Warum sind nicht alle Plätze der Karte im Verkauf?
Sie öffnen in Gruppen, sobald die offenen belegt sind — siehe [[districts|Bezirke und Plätze im Verkauf]].""",
    ),
    "glossary": dict(
        t="Glossar",
        s="Spielbegriffe in einfacher Sprache.",
        b="""= Allianz | Ein Team von Spielern mit Kasse und Chat
= Angebot | Deine Verkaufsanzeige für eine Ressource auf dem Markt
= Ausschreibung | Eine Bestellung über die tägliche Lieferung einer Ressource
= Beschlagnahme | Die Stadt nimmt ein Unternehmen wegen Inaktivität oder Schulden
= Bonuskonto | Spielbelohnungen: im Spiel ausgegeben, nicht auszahlbar
= Booster | Ein zeitweiser Effekt: Schicht-Autostart, Lagerschutz u. a.
= Effekt | Ein zeitweiser Vorteil: mehr Ware oder weniger Kosten
= Escrow | Für ein Geschäft eingefrorenes Geld
= Förderer | Ein Unternehmen der Stufe 3, dessen Effekt auf Vertragspartner wirkt
= GRAM | Die TON-Münze im Spiel
= Hauptkonto | Geld, das du aufladen und auszahlen kannst
= Schicht | {{shift_hours}} Stunden, in denen ein Unternehmen produziert und verschleißt
= Stufe | Gruppe von Unternehmen und Ressourcen: 1, 2 oder 3
= Ankaufspreis | Der Preis, zu dem die Stadt eine Ressource kauft; für alle gleich
= Übernehmen | Ein Gratis-Unternehmen der Stufe 0 für {{lease_days}} Tage nehmen
= Verderb | Der tägliche Verlust eines Teils der Ware um {{spoil_time}} Uhr Moskauer Zeit
= $CITY | Die Spielwährung: 1 GRAM = {{city_per_gram}} $CITY""",
    ),
    "support": dict(
        t="Support",
        s="Willy GRAM und echte Mitarbeiter.",
        b="""Menü ☰ → Hilfe — der Support-Chat.
- Zuerst antwortet **Willy GRAM** — ein Assistent mit der Antwortdatenbank. Er prüft dein Konto und schickt den Link zum Artikel.
- Bei Bedarf übernimmt ein Mensch.
- Schreib in deiner Sprache — die Antwort kommt in derselben.
- Du hast eine Idee für das Spiel? Menü ☰ → Roadmap → «Idee vorschlagen»: Das Team sieht sie.
> Der Support fragt nie nach Codes oder der Seed-Phrase.""",
        show=["Das Menü ☰ — dort ist «Hilfe»."],
    ),
    "season": dict(
        t="Saison",
        s="Ein Wettbewerb über mehrere Wochen mit Preispool.",
        b="""Während einer Saison erscheint auf «Unternehmen» die Taste «Saison». Dort siehst du die Tabelle, deinen Platz, die Preise und die Restzeit.
- **Punkte** gibt es für Aktionen, die vom **Hauptkonto** bezahlt werden: Ressourcen kaufen, Ressourcen an Spieler verkaufen, reparieren, upgraden, ein Unternehmen von der Stadt kaufen, eine Lieferung beschleunigen, ein Rekord in den Spielen. Was in dieser Saison zählt und wie viele Punkte es bringt, steht in den «Saisonregeln».
- Was vom Bonuskonto bezahlt wird und Verkäufe an die Stadt bringen keine Punkte.
- **Der Preispool** wächst mit den Zahlungen der Spieler in der Saison. Jeder Preisplatz bekommt seinen Anteil aufs Hauptkonto, manche dazu einen Skin.
- Für einen Preis brauchst du eine Mindestzahl an Punkten — sie steht in den Regeln.
- **Freunde.** Ist das in der Saison aktiv, bekommst du auch Punkte für Eingeladene, die die Bedingungen erfüllt haben.
> Geschäfte zwischen Konten auf einem Gerät zählen nicht. Nach dem Ende prüft die Administration die Ergebnisse, dann kommen die Preise.""",
    ),
    "blackout": dict(
        t='Blackout der Insel',
        s='Die Insel wird dunkel – Spieler bringen die Bezirke gemeinsam mit Ressourcen wieder zum Leuchten.',
        b="""Ab und zu wird die Insel GRAM für {{bo_hours}} Stunden dunkel. Jeder der 4 Bezirke hat eine eigene Liste von Ressourcen, die das Netz braucht.
1. Öffne „Blackout“ – über den Streifen oben am Bildschirm oder das Unternehmensmenü. Dein Bezirk ist mit „dein Bezirk“ markiert.
2. Wähle einen Bezirk und tippe auf „Geben“: Die Ressource geht aus deinem Lager ins Netz.
3. Zu wenig im Lager – kauf auf dem Markt oder schließ einen Vertrag mit einem Spieler, der es herstellt.
- Ein Bezirk leuchtet von selbst auf, sobald er alles hat. Alle, die abgegeben haben, bekommen {{bo_reward}} % des Werts als Bonus-$CITY und City-Pass-XP.
- Die {{bo_top}} größten Lieferanten des Bezirks kommen auf den Turm, ihre Gebäude bekommen auf der Karte einen goldenen Rahmen. Der Bezirk erhält {{bo_lit_days}} Tage lang +{{bo_lit}} % Produktion.
- Zeit abgelaufen: Der Bezirk bleibt dunkel, seine Produktion sinkt {{bo_fail_days}} Tage lang um {{bo_fail}} %, und alle, die abgegeben haben, bekommen {{bo_refund}} % des Werts zurück.
> „Insel erleuchtet N %“ zeigt, wie viel von allem, was die Insel braucht, schon abgegeben wurde. Die Produktion hängt nicht von dieser Zahl ab.""",
    ),
    "games": dict(
        t='Spiele',
        s='9 Minispiele: City-Pass-XP und wöchentliche $CITY-Preise.',
        b="""Der Button **„Spiele“** ist auf der Seite „Unternehmen“ unter „Aufgaben“. Darin sind 9 Spiele: Snake, 2048, Shooter, Rennen, Basketball, Wolkenkratzer, Memory, Schnellrechnen und Tic-Tac-Toe.
- **Spiele mit Belohnung.** Jedes Spiel hat {{gm_attempts}} Versuche; alle {{gm_regen}} Std. kommt ein neuer. So ein Spiel gibt City-Pass-XP: je besser das Ergebnis, desto mehr XP. Manchmal musst du nach dem Spiel eine kurze Werbung schauen, um die XP zu holen; gibt es gerade keine, werden die XP ohne sie gutgeschrieben.
- **Training.** Keine Versuche mehr — spiel weiter: ohne XP und ohne Wertung.
- **Wochenwertung.** Jedes Spiel hat seine eigene Wertung — nach deinem **besten** Ergebnis der Woche, nicht der Summe. Die Woche geht von Montag 00:00 bis Sonntag 23:59 MSK.
- **Preise.** Am Montag um 00:00 MSK erhalten die Plätze 1–5 jedes Spiels $CITY aufs Bonusguthaben: {{gm_prizes}}. Platz N wird bezahlt, wenn die Wertung mindestens 2×N Spieler hat (bei 6 Spielern — Plätze 1–3). Von Konten auf einem Gerät bekommt nur eines einen Preis.
- **Rekord aus dem Training.** Wochenrekord im Training geschlagen? Innerhalb von 15 Minuten kannst du ihn für {{gm_record}} $CITY werten lassen (zuerst vom Bonusguthaben). Keine XP.
> Gleichstand: Wer das Ergebnis früher erzielt hat, steht oben. Der Wochenpreis kommt mit einer Benachrichtigung und steht im „Verlauf“.""",
    ),
}
