# Wiki de GRAM City — français.
A = {
    "quick-start": dict(
        t="Démarrage rapide",
        s="Cinq étapes, de votre première visite à une entreprise à vous pour toujours.",
        b="""GRAM City est un jeu d’économie : les entreprises produisent des ressources, vous les vendez à la Ville et aux joueurs, et vous grandissez.
1. Prenez une entreprise gratuitement : Carte → « En vente ». Elle est à vous pour {{lease_days}} jours.
2. Lancez un quart : l’entreprise travaille {{shift_hours}} heures et dépose des marchandises à l’entrepôt.
3. Vendez-les : Commerce → « Mes » → « Vendre une ressource ».
4. Réparez l’entreprise avant que la durabilité passe sous 50 %.
5. Avant la fin du bail, passez l’entreprise au niveau 1 : elle reste à vous pour toujours.
> Ci-dessous, la vérification de votre compte : ce qui est fait et la suite.""",
    ),
    "account": dict(
        t="Connexion et compte",
        s="Comment se connecter, lier un autre moyen et récupérer l’accès.",
        b="""Connectez-vous comme vous voulez :
- **Telegram** : un seul bouton ; dans Telegram, le jeu s’ouvre tout de suite.
- **E-mail et mot de passe** : un code reçu par e-mail peut être demandé.
- **Google**, un **portefeuille TON** ou une **Passkey**, si vous en avez ajouté une.
- Liez plusieurs moyens dans les Réglages : e-mail, Telegram, portefeuille. Vous ne perdrez pas l’accès et jouerez avec un seul compte dans le navigateur et dans Telegram.
- Mot de passe oublié ? Utilisez le lien de l’écran de connexion : un code arrive par e-mail.
- Le nom, l’avatar et la langue se changent dans les Réglages. L’écran de sécurité permet de se déconnecter de tous les appareils à la fois.
> Un second compte sur le même appareil n’apporte aucun avantage : les échanges entre ces comptes ne comptent ni pour les ligues ni pour la saison.""",
    ),
    "balances": dict(
        t="Monnaies et soldes",
        s="$CITY, GRAM et trois comptes : principal, bonus et gelé.",
        b="""Tout le jeu se compte en **$CITY** : 1 GRAM = {{city_per_gram}} $CITY. GRAM est la monnaie TON : rechargez uniquement en TON.
- Compte **principal** : vous le rechargez et retirez depuis lui. Les ventes des entreprises de niveau 1 et plus y arrivent.
- **Bonus** : récompenses du jeu et ventes d’une entreprise de niveau 0. Dépensé dans le jeu, non retirable.
- **Gelé** : l’argent réservé à vos accords : appels d’offres, locations. Il revient ou part selon l’accord.
> Chaque achat prend d’abord le compte bonus, puis le principal. Les bonus servent, et ce que vous pouvez retirer vous reste.""",
        show=["Touchez le solde : les trois comptes et les boutons de recharge et de retrait s’ouvrent."],
    ),
    "earning": dict(
        t="Comment gagner",
        s="Ventes, contrats, locations et croissance de l’entreprise.",
        b="""- **Vendre des ressources** sur le marché, aux joueurs et à la Ville. Le revenu principal.
- **Appels d’offres** : un accord de livraison quotidienne ; la ressource part seule, l’argent arrive sans lots.
- **Location** : louez une entreprise de niveau 1 ou plus à la journée.
- **Améliorations** : plus le niveau est haut, plus il y a de marchandises par quart.
- **Chaînes** : les ressources d’échelon 1 alimentent l’échelon 2, qui alimente l’échelon 3. Achetez les intrants moins cher, vendez plus cher.
> Attention à la taxe : chaque vente paie une taxe selon l’échelon de la ressource ; voir [[taxes|Taxes]].""",
    ),
    "interface": dict(
        t="L’interface",
        s="Le menu du bas, le menu ☰ et le bouton « ? » des écrans.",
        b="""En bas, cinq sections :
- **Carte** : villes et parcelles.
- **Entrepôt** : vos ressources et boosts.
- **Entreprises** : votre production : quarts, réparations, améliorations.
- **Commerce** : le marché, vos lots, les appels d’offres.
- **Communauté** : ligues, alliances, chat.
Le menu ☰ contient le Wiki, l’Historique, les Récompenses, le Marketplace, les Réglages, l’Aide, les Règles et la Feuille de route.
> Chaque écran sauf « Entreprises » a un bouton « ? » dans l’en-tête : il ouvre les articles sur cet écran.""",
        show=["Les cinq sections du jeu. Sur ordinateur, elles sont dans la barre latérale gauche.", "Le menu ☰ : Wiki, Historique, Réglages, Aide et plus."],
    ),
    "first-days": dict(
        t='Le plan de vos 3 premiers jours',
        s='Que faire pour que l’entreprise gratuite reste à vous pour toujours.',
        b="""L’entreprise gratuite est à vous pour {{lease_days}} jours. Pour la garder :
1. Prenez une entreprise sur la carte.
2. Lancez un quart et obtenez le premier lot de marchandises.
3. Vendez les marchandises.
4. Lancez un quart toutes les {{shift_hours}} heures ; nous vous le rappellerons.
5. Réparez quand la durabilité baisse.
6. Avant la fin du bail, passez l’entreprise au niveau 1 avec des $CITY du compte principal.
> La récompense du plan est une ressource d’échelon 3 au choix. Elle va à l’entrepôt : invendable ; activez son effet vous-même quand vous voulez (elle ne sert pas aux améliorations).""",
    ),
    "notifications": dict(
        t="Notifications et réglages",
        s="Les rappels, les heures calmes, le bot Telegram et la langue.",
        b="""Dans les Réglages, choisissez vos rappels : fin de quart, usure sous 50 %, entrepôt avant la détérioration, prix, ventes.
- **Heures calmes** : pas de notifications la nuit.
- **Bot Telegram** : les notifications arrivent aussi dans Telegram.
- **« Premiers jours »** : des conseils pour débutants, pas plus de 3 par jour.
- La langue du jeu et « Refaire le guide » sont aussi ici.""",
        show=["Activez ou coupez les notifications par thème ici."],
    ),
    "maps": dict(
        t="Cartes et villes",
        s="Lire la carte : filtres, zoom, mini-carte, « En vente ».",
        b="""L’**Île GRAM** est ouverte ; les autres villes sont en construction.
- **Filtre** par type d’entreprise ; **★** : survoler vos entreprises ; **%** : ne garder que ce qui est en vente.
- **+ / −** : zoom, **⌂** : retour au centre.
- **Mini-carte** : touchez-la et la caméra s’y rend.
- **« En vente »** en bas : toutes les entreprises que vous pouvez occuper ou acheter maintenant.
- **🌙** : mode nuit ; votre choix est mémorisé.""",
        show=["Choisissez une ville : sa carte s’ouvre."],
    ),
    "zero-business": dict(
        t="Entreprise de niveau 0",
        s="Une entreprise gratuite de la Ville pour {{lease_days}} jours : comment ça marche.",
        b="""La Ville offre une entreprise à chaque débutant : Carte → « En vente » → « Occuper gratuitement ».
- Elle est à vous pour **{{lease_days}} jours**. Pour la garder, passez-la au niveau 1. Le prix est celui de cette entreprise sur la carte, depuis le compte principal uniquement.
- Elle fonctionne comme une entreprise normale de niveau 1 : elle produit dans votre entrepôt. La Ville donne un kit de matières pour une journée ; ensuite, vous les achetez vous-même.
- À 22 h (heure de Moscou) les deux premiers jours et à la fin de la location, vous recevez un rapport : postes, production, ventes et ce qui serait allé sur votre solde **réel** si l’entreprise était à vous.
- Vous fixez vous-même le prix des marchandises, comme tous les joueurs. La Ville achète à son **prix de rachat**, le même pour tous. L’argent des ventes va au compte bonus.
- Tant qu’elle est au niveau 0, un autre joueur peut l’acheter au prix de la carte ×{{zero_mult}}. Elle devient alors la sienne.
- Une entreprise gratuite ne peut pas proposer de contrats de fourniture : ses produits se vendent uniquement sur le marché.
- Sans amélioration avant la fin, l’entreprise revient à la Ville et la parcelle est libérée. Avec la location, vos lots sont retirés du marché, vos ordres d’achat annulés (l’argent revient) et les ressources de l’entrepôt radiées. Nous prévenons 24, 12 et 2 heures avant.
- Quand l’entreprise vous quitte — elle revient à la Ville, est saisie ou achetée par un autre joueur —, le bonus gagné par vos ventes pendant la location et pas encore dépensé est retiré avec elle. Les bonus des quêtes, cadeaux et parrainages restent.
> L’entreprise gratuite n’est donnée qu’**une fois** par compte, et seulement si vous n’avez jamais eu d’entreprise de niveau 1.""",
        show=["Touchez « En vente » : la liste des entreprises offertes par la Ville s’ouvre."],
    ),
    "plots": dict(
        t="Parcelles",
        s="Chaque entreprise a sa place sur la carte.",
        b="""La carte est divisée en emplacements, chacun avec une entreprise d’un type donné. Le type se voit sur la carte et dans la fiche de l’emplacement.
- Un emplacement libre peut être occupé (gratuit pour {{lease_days}} jours) ou acheté.
- Le prix dépend du type d’entreprise et de l’emplacement : plus c’est près du centre, plus c’est cher.
- La fiche montre ce que l’entreprise produit et consomme, et la chaîne de production.""",
    ),
    "buy-business": dict(
        t="Acheter une entreprise",
        s="Une entreprise de niveau 1 est à vous pour toujours, avec les revenus sur le compte principal.",
        b="""Achetez sur la carte (un emplacement libre) ou sur le Marketplace (l’entreprise d’un autre joueur).
- L’entreprise achetée est aussitôt de niveau 1 et à vous pour toujours.
- Paiement : d’abord le compte bonus, puis le principal.
- Tant que vous avez une entreprise de niveau 0, vous ne pouvez pas en acheter d’autres : améliorez-la d’abord.
- Choisissez selon la chaîne : ce que vous achèterez comme intrants et qui achètera vos marchandises.""",
        show=["Le Marketplace : entreprises de joueurs à vendre, vos annonces et les locations."],
    ),
    "districts": dict(
        t="Quartiers et emplacements en vente",
        s="Pourquoi on ne peut pas acheter n’importe quel emplacement.",
        b="""La ville s’ouvre peu à peu. Vous ne pouvez occuper ou acheter qu’un emplacement d’un quartier ouvert, parmi ceux déjà mis en vente.
- Les emplacements s’ouvrent par lots de {{wave_lots}}. Dès que les joueurs occupent {{wave_pct}} % des emplacements ouverts, le lot suivant s’ouvre tout seul.
- Les entreprises d’échelon 1 s’ouvrent d’abord ; quand il n’y en a plus, celles d’échelon 2, puis d’échelon 3. Les types d’entreprise et les quartiers s’ouvrent à parts égales.
- Tous les emplacements ouverts sont dans la liste « En vente », en bas de la carte.
- Un quartier fermé se voit sur la carte, mais rien ne s’y achète encore.
- Le nombre d’emplacements est limité. Quand tous sont pris, une entreprise ne s’achète plus qu’à un autre joueur, sur le Marketplace.""",
    ),
    "tiers": dict(
        t="Échelons d’entreprise",
        s="Échelons 1, 2 et 3 : ce qu’ils produisent et leurs différences.",
        b="""Entreprises et ressources se répartissent en trois échelons.
- **Échelon 1** : ressources de base : énergie, métal, quartz, biomasse… La Ville les achète aussi.
- **Échelon 2** : produits faits de ressources d’échelon 1 : puces, modèles d’IA… Les joueurs les achètent.
- **Échelon 3** : ressources rares qui activent des effets.
Plus l’échelon est haut, plus marchandises et réparations coûtent cher, et plus elles prennent de place à l’entrepôt.
[[table:taxes]]""",
    ),
    "shift": dict(
        t="Quart",
        s="Une entreprise ne produit que pendant un quart : {{shift_hours}} heures.",
        b="""Sans quart, l’entreprise est à l’arrêt : ni production ni usure.
1. Entreprises → fiche de l’entreprise → « Démarrer le quart ».
2. Pendant {{shift_hours}} heures elle produit et consomme des intrants chaque minute.
3. À la fin du quart, nous vous prévenons : lancez le suivant.
> Pour que les quarts démarrent seuls, activez le boost « Démarrage auto des quarts » (Entrepôt → Boosts).""",
        show=["L’état de l’entreprise : en marche ou à l’arrêt.", "Le bouton du quart est ici."],
    ),
    "raw-materials": dict(
        t="Intrants",
        s="Ce qu’une entreprise consomme et où le trouver.",
        b="""Pendant le quart, l’entreprise consomme des intrants : les ressources d’autres entreprises. La quantité figure dans la fiche, à droite, « par jour ».
- Achetez-les sur le marché : Commerce → « Acheter ».
- Ou passez un appel d’offres : ils arriveront seuls chaque jour.
- Sans intrants, l’entreprise produit moins.
> Le débutant reçoit une journée d’intrants avec l’entreprise.""",
        show=["Ce que l’entreprise produit par heure.", "Ce qu’elle consomme par jour."],
    ),
    "durability": dict(
        t="Durabilité et réparation",
        s="Le seuil de 50 % : en dessous, moins de marchandises et réparation au double.",
        b="""Pendant le quart, le bâtiment s’use.
[[table:durability]]
Vous payez chaque point manquant. Les points sous 50 % coûtent double : à 1 $CITY le %, réparer depuis 46 % coûte 50 + 4×2 = **58 $CITY**.
[[table:repair]]
> Quand la durabilité passe sous 50 %, vous recevez un avis, dans le jeu et dans Telegram.""",
        show=["La durabilité actuelle du bâtiment.", "Le bouton de réparation : vous ne payez que les points manquants."],
    ),
    "upgrade": dict(
        t='Amélioration',
        s='Plus de niveau, plus de marchandises et d’entrepôt ; au niveau 1, l’entreprise est à vous pour toujours.',
        b="""- **Niveau 0 → 1** coûte le prix de l’entreprise sur la carte, depuis le compte principal uniquement. Ensuite, elle est à vous pour toujours et les revenus vont au compte principal.
- Puis des niveaux jusqu’à 10 : plus de marchandises par quart et un plus grand entrepôt, mais aussi plus d’intrants.
- Passer au niveau 2 et au-delà demande aussi une ressource ; chaque type d’entreprise a la sienne. Les entreprises d’échelon 1 s’améliorent avec des produits d’échelon 2, les autres avec des ressources d’échelons 2 et 3 :
[[table:upgrade_res]]
- Une ressource de récompense d’échelon 3 (du plan ou du City Pass) ne sert pas aux améliorations : il faut la vôtre ; celle de récompense s’active seulement comme effet.
- Le prix du niveau suivant figure sur le bouton « Améliorer ».
- La rentabilité en conditions idéales (postes sans arrêt, durabilité dès 50 %, matières et production au prix du marché) : bouton « Rentabilisé en ~N j » sur l’écran de l’entreprise ; la fenêtre d’amélioration indique en combien de jours l’amélioration se rentabilise. Une estimation, pas une promesse.
> Une entreprise louée ne peut pas être améliorée.""",
        show=['Le bouton d’amélioration et son prix.'],
    ),
    "chains": dict(
        t="Chaînes de production",
        s="Ce qui se fabrique avec quoi.",
        b="""Les ressources d’échelon 1 servent d’intrants à l’échelon 2, et celles de l’échelon 2 à l’échelon 3.
- La fiche d’un emplacement sur la carte a une « Chaîne de production » : ce que l’entreprise consomme et où va sa production.
- Construisez le long d’une chaîne : achetez vos intrants à vos voisins de chaîne et vendez à ceux qui ont besoin de vos marchandises.""",
    ),
    "patron-buffs": dict(
        t='Effets d’entreprise et mécènes',
        s='Une entreprise d’échelon 3 peut devenir mécène et donner un effet à ses protégées.',
        b="""Toute entreprise peut choisir un mécène : une entreprise d’échelon 3.
- Le propriétaire du mécène choisit pour ses protégées un des effets ci-dessous.
- Le mécène reçoit 1 % des revenus de ses protégées.
- Le mécène ne peut être changé qu’après une pause.
[[table:patrons]]
- L’effet d’une entreprise se voit dans sa fiche.
- Les effets des ressources d’échelon 3 sont autre chose : ils s’activent dans l’entrepôt ; voir [[t3-buffs|Effets des ressources d’échelon 3]].""",
    ),
    "skins": dict(
        t="Apparences",
        s="Un autre aspect de l’entreprise sur la carte ; certaines apparences donnent un bonus.",
        b="""Une apparence change l’aspect du bâtiment sur la carte. Elle vous appartient : posez-la sur n’importe laquelle de vos entreprises compatibles.
- On les obtient avec les tâches partenaires et les places primées d’une saison.
- Certaines apparences donnent un bonus. Il n’agit que sur l’entreprise qui porte l’apparence ; une réduction de la taxe de vente ou des frais de retrait agit sur tout le compte tant que l’apparence est posée sur une de vos entreprises.
- Une apparence avec bonus ne se pose que sur une entreprise à la fois : posée ailleurs, elle quitte la première. Une apparence sans bonus se pose sur autant d’entreprises que vous voulez.
- Le bonus d’apparence n’occupe pas d’emplacement de booster et se cumule avec les [[t3-buffs|bonus de ressources de niveau 3]].
- Une entreprise louée ne peut pas changer d’apparence, et une apparence avec bonus ne peut pas en être retirée avant la fin de la location.""",
    ),
    "business-sale": dict(
        t="Vendre une entreprise",
        s="Vendre une entreprise sur le Marketplace et la taxe prélevée.",
        b="""Une entreprise de niveau 1 ou plus peut être mise en vente sur le Marketplace à votre prix.
- Le vendeur paie une taxe selon l’échelon de l’entreprise :
[[table:taxes]]
- Si l’entreprise garantit un prêt, remboursez d’abord le prêt.
- Une entreprise louée ne peut pas être vendue pendant la location.
- L’argent arrive dans la monnaie de l’acheteur : argent principal sur le compte principal, bonus sur le compte bonus, un paiement mixte, après taxe, dans la même proportion. De même pour une entreprise achetée à un autre joueur sur la carte.
> Une entreprise de niveau 0 ne se vend pas : elle n’est pas à vous tant que vous ne l’améliorez pas.""",
        show=["Le Marketplace : l’onglet de vos annonces ; c’est ici qu’on met une entreprise en vente."],
    ),
    "rental": dict(
        t="Location",
        s="Louez votre entreprise à la journée ou celle d’un autre.",
        b="""Le propriétaire d’une entreprise de niveau 1 ou plus peut la louer : un prix par jour et une durée jusqu’à {{rent_max_days}} jours.
- Le locataire gèle aussitôt le loyer de toute la durée plus un dépôt. Chaque jour, le propriétaire reçoit le loyer du jour moins {{rent_fee}} % de commission.
- Pendant la location, l’entreprise travaille pour le locataire : marchandises, intrants et réparations sont à lui.
- Une entreprise louée ne peut être ni vendue, ni améliorée, ni changer d’apparence.
- Le dépôt revient au locataire sauf si l’entreprise est très usée.""",
    ),
    "seizure": dict(
        t="Saisie",
        s="Quand la Ville reprend une entreprise.",
        b="""Une entreprise est saisie dans deux cas.
- **Pas d’activité.** Sur toute période de {{act_days}} jours, il faut acheter {{act_buy}} unités ou en vendre {{act_sell}} sur le marché ; voir [[activity-rule|Règle d’activité]].
- **Dette de prêt.** Le prêt est en retard et aucun paiement depuis {{credit_days}} jours. Tout paiement lève le retard.
GRAM CITY met l’entreprise saisie en vente. La vente rembourse d’abord la dette ; le reste va à l’ancien propriétaire.
> Nous prévenons dans le jeu et dans Telegram 3 jours avant une saisie.""",
    ),
    "resources": dict(
        t="Ressources",
        s="Ce qu’il y a dans l’entrepôt et en quoi les ressources diffèrent.",
        b="""L’entrepôt contient tout ce que vos entreprises ont produit et tout ce que vous avez acheté.
[[table:weights]]
- Sous chaque ressource : sa valeur actuelle.
- Les ressources d’échelon 3 se vendent ou s’activent comme effet.
- Une ressource reçue en récompense est rangée à part : elle ne se vend pas.""",
        show=["L’entrepôt : la place et la valeur de vos ressources."],
    ),
    "capacity": dict(
        t="Capacité et poids",
        s="Ce qui tient dans l’entrepôt.",
        b="""La place est limitée. La capacité est la somme des entrepôts de toutes vos entreprises ; plus de niveau, plus d’entrepôt.
[[table:weights]]
- Les lots sur le marché prennent aussi de la place.
- Ce qui ne tient pas se détériore plus vite ; voir [[spoilage|Détérioration]].""",
        show=["La place occupée et libre de l’entrepôt."],
    ),
    "warehouse-value": dict(
        t="Valeur estimée de l’entrepôt",
        s="Ce que vaut tout ce que vous possédez.",
        b="""Au-dessus de la liste figure la valeur estimée de l’entrepôt : ce que coûteraient toutes vos ressources aux prix actuels.
- Sous chaque ressource, sa valeur.
- C’est une estimation : le vrai prix est celui auquel vous vendez.""",
        show=["La valeur estimée de tout l’entrepôt."],
    ),
    "spoilage": dict(
        t="Détérioration à {{spoil_time}}",
        s="Chaque jour, une partie des marchandises se détériore.",
        b="""Chaque jour à **{{spoil_time}} (heure de Moscou)**, **{{spoil_in}} %** des marchandises de l’entrepôt se détériorent, et **{{spoil_over}} %** de ce qui dépasse la limite. Le calcul se fait en unités entières ; les ressources de niveau 3 ne se détériorent pas.
- Toutes les ressources sont touchées de la même façon.
- Les lots sur le marché ne se détériorent pas.
- Le boost « Protection de l’entrepôt » l’empêche.
> Ne stockez pas : vendez avant {{spoil_time}}. Nous envoyons un rappel le soir.""",
        show=["L’entrepôt : ce qui s’y trouve se détériore à {{spoil_time}}."],
    ),
    "boosters": dict(
        t='Boosts',
        s='Démarrage auto des quarts, protection de l’entrepôt, réparer tout, XP ×2 : ce qu’ils donnent.',
        b="""Les boosts s’activent dans Entrepôt → Boosts. Ils ne se vendent pas.
[[table:boosters]]
- Les ressources d’échelon 3 offertes (tutoriel, quêtes, City Pass ; icône hexagonale et un nom comme « Boost « Noyau Neural » ») sont aussi ici : elles ne se vendent pas, elles s’activent comme effet ; voir [[t3-buffs|Effets des ressources d’échelon 3]]. Vos propres ressources d’échelon 3 sont dans l’entrepôt.
- Pas plus de deux boosts et effets à la fois.
- Jusqu’à 10 boosts (vos propres ressources de niveau 3 de l’entrepôt ne comptent pas). Sans place, prenez 50 $CITY (100 $CITY avec le VIP — Founder Pass ou City Pass Premium) sur le solde bonus au lieu du nouveau, ou libérez une place et prenez-le sous 7 jours — ensuite l’échange se fait tout seul. Les boosts ne s’activent jamais seuls : c’est vous qui les activez.
> Les boosts sont des récompenses du City Pass : un à chaque niveau, davantage sur la voie premium.""",
        show=['L’onglet « Boosts » : ce que vous avez et ce qui est actif.'],
    ),
    "t3-buffs": dict(
        t='Effets des ressources d’échelon 3',
        s='Ce que donne chaque ressource d’échelon 3 et comment l’activer.',
        b="""Chaque ressource d’échelon 3 peut s’activer comme effet : un avantage temporaire pour toutes vos entreprises.
[[table:t3buffs]]
1. Ressource offerte : Entrepôt → Boosts. La vôtre : Entrepôt → Ressources → la fiche de la ressource.
2. Touchez « Activer » à côté de la ressource : 1 unité est consommée.
3. L’effet dure le temps indiqué ; le temps restant est sous « Actifs maintenant ».
- Où les trouver : les entreprises d’échelon 3 les produisent, des joueurs les vendent sur le marché, le City Pass en donne. Une est gratuite pour le [[first-days|plan de 3 jours]].
- Une ressource de récompense ne se vend pas et ne sert pas à une [[upgrade|amélioration]] : elle s’active seulement comme effet.
- Le même effet ne peut pas tourner deux fois ; pas plus de deux boosts et effets à la fois.
- Tous les buffs, boosters et le protecteur ne se cumulent que jusqu’à une limite : production ×1,30 au plus, consommation de matières premières ×0,80 au moins, chance de production double 10 % au plus. Quand une entreprise atteint la limite, sa fiche l’indique.
> Une ressource ne s’active jamais seule : elle attend dans l’entrepôt que vous touchiez « Activer ».""",
        show=['L’onglet « Boosts » : les ressources d’échelon 3 offertes et le bouton « Activer ».'],
    ),
    "buy": dict(
        t='Acheter une ressource',
        s='Le carnet d’ordres, ordre limité et au marché.',
        b="""Commerce → « Commerce » — le carnet d’ordres de la ressource. Choisissez la ressource en haut.
1. Touchez « Acheter ».
2. Ordre **à cours limité** : indiquez un prix — il achète tout ce qui est vendu à ce prix ou moins ; le reste attend dans le carnet. L’argent du reste est gelé et revient à l’annulation.
3. Ordre **au marché** : achète tout de suite dans le carnet, du prix le plus bas vers le haut ; ce qui manque n’est pas conservé.
4. La quantité est en unités entières ; montant = prix × quantité, ils se recalculent.
5. « Achat max » compte votre argent et la place en entrepôt.
- La transaction se fait au prix de l’ordre déjà dans le carnet : si votre limite est plus haute, la différence revient aussitôt.
- Paiement : d’abord le solde bonus, puis le principal. « + » près du solde — recharger.
- Vous pouvez acheter dès que vous possédez une entreprise.""",
        show=['En haut la ressource, à droite le carnet.', 'À gauche le formulaire.'],
    ),
    "sell": dict(
        t='Vendre une ressource',
        s='Ordre de vente, prix, taxe, {{lot_hours}} heures.',
        b="""Commerce → « Commerce » → « Vendre ». Les biens quittent l’entrepôt et attendent un acheteur dans le carnet.
1. Choisissez la ressource en haut.
2. Ordre **à cours limité** : votre prix à l’unité (au centime). S’il y a des acheteurs à ce prix ou plus, une partie se vend aussitôt, à leur prix.
3. Ordre **au marché** : vend tout de suite aux acheteurs du carnet, du prix le plus haut vers le bas ; l’invendu revient à l’entrepôt.
4. Indiquez la quantité et touchez « Vendre ». La taxe et le net sont au-dessus du bouton.
- Où va l’argent : sans entreprise ou avec une entreprise de niveau 0, sur le compte bonus, quel que soit le moyen de paiement de l’acheteur. Avec une entreprise de niveau 1 ou plus, dans la monnaie de l’acheteur : argent principal sur le compte principal, bonus sur le compte bonus, un paiement mixte, après taxe, dans la même proportion.
[[table:taxes]]
> Un ordre invendu après {{lot_hours}} heures revient à l’entrepôt. Vous fixez le prix vous-même, aussi avec une entreprise de niveau 0.""",
        show=['« Vendre » — vente depuis l’entrepôt.'],
    ),
    "edit-lot": dict(
        t='Mes ordres',
        s='Progression, annulation, historique.',
        b="""Sous le carnet, tous vos ordres ouverts, achat et vente.
- Vous voyez le prix, la part exécutée et ce qui est gelé (argent ou biens).
- **« Annuler »** retire l’ordre : le reste de l’argent ou des biens revient.
- Le bouton à droite de « Ordres » — l’historique de vos transactions.
- Ordres de vente : un par entreprise (un sans entreprise) ; d’achat : jusqu’à 10.
- Seul un ordre qui attend dans le carnet occupe une place. Si toutes les places sont prises mais qu’un ordre correspondant existe, l’échange se fait quand même tout de suite ; ce qui n’a pas été acheté ou vendu ne reste pas dans le carnet.""",
        show=['Vos ordres : progression et « Annuler ».'],
    ),
    "city-market": dict(
        t="La Ville sur le marché",
        s="Ce que la Ville achète, et quand.",
        b="""Le Marché de la Ville est un filet de sécurité pour les débutants et un marché peu actif. Il achète sous le prix de référence et vend au-dessus : commercer entre joueurs rapporte plus.
- La Ville n’achète que l’**échelon 1**.
- Elle achète la première vente d’un débutant presque tout de suite.
- Tout ce que la Ville achète aux joueurs est payé uniquement sur le compte bonus, quel que soit le niveau de l’entreprise du vendeur. Elle achète à son prix de rachat (l’ordre de la Ville dans le carnet).
- Tout ce que la Ville achète, elle le remet sur le marché.
- Le stock que garde la Ville dépend de la demande : plus il y a de ventes quotidiennes et de vendeurs actifs, plus le stock est grand, dans la limite d’un plafond global.""",
    ),
    "tenders": dict(
        t="Appels d’offres",
        s="Un accord de livraison quotidienne.",
        b="""Un appel d’offres est une commande : « il me faut X unités d’une ressource par jour à ce prix ».
1. Commerce → « Contrats » → « Bourse » : les commandes ouvertes des joueurs.
2. Envoyez une offre. Sans réponse, elle se ferme après 72 h.
3. Si elle est acceptée, la ressource part seule chaque jour et l’argent arrive sans lots (moins la taxe).
- « Achats » : vos commandes ; « Livraisons » : vos accords.
- Livraison : à l’heure de livraison, la marchandise quitte l’entrepôt du fournisseur et roule vers vous par les rues de l’île — de {{dl_min}} à {{dl_max}} min selon le trajet. Tout le monde voit le camion ; seuls vous et le fournisseur voyez sa route.
- Un camion en route peut être « Livré maintenant » : {{dl_speed}} $CITY par minute restante (au moins {{dl_fee}}). L’acheteur ou le fournisseur peut payer.
- Un black-out n’a lieu que lorsque l’administration l’annonce (d’ordinaire la ville est éclairée). Pendant un black-out, le camion met 1,5 fois plus de temps dans un quartier éteint : il ne s’arrête pas, il roule plus lentement et son heure d’arrivée recule. Si la cargaison ne rentre pas dans l’entrepôt, elle attend au portail et se décharge seule dès qu’il y a de la place.
- La cargaison qui attend à la porte s’abîme comme la marchandise au-delà de la limite de l’entrepôt — {{spoil_over}} % par jour — et est radiée après 14 jours à la porte.
- Paiement d’une livraison : d’abord le solde bonus, puis le principal. La caution de 2 jours bloquée à la signature ne paie jamais les livraisons.
> S’il manque des ressources ou de l’argent, vous avez 24 heures pour corriger ; ensuite l’accord est rompu avec une pénalité.""",
        show=["Ouvrez « Contrats ».", "« Bourse » : les commandes ouvertes des joueurs."],
    ),
    "contracts": dict(
        t="Contrats de coopération",
        s="La livraison entre entreprises et l’effet du mécène.",
        b="""Un contrat de coopération est une livraison quotidienne d’une ressource d’une entreprise à une autre, jusqu’à 90 jours.
- Le fournisseur fixe la ressource, la quantité par jour, le prix et la durée.
- Chaque livraison paie la taxe de vente de l’échelon de la ressource (les effets sur la taxe s’appliquent). Une entreprise gratuite (niveau 0) ne peut pas proposer de contrats de fourniture. Un fournisseur qui n’a plus d’entreprise est payé sur le solde bonus.
- Si le fournisseur est une entreprise d’échelon 3, son effet agit sur l’entreprise destinataire tant que dure le contrat.
- On peut l’annuler à tout moment ; ce qui a été livré reste au destinataire.
- Un contrat n’alimente en matières premières que les entreprises dont il couvre entièrement le besoin quotidien. Vous pouvez indiquer les entreprises qu’il sert : elles sont servies en premier.""",
    ),
    "analytics": dict(
        t="Analyse des prix",
        s="Graphiques, tendances, volumes.",
        b="""Analyse : les graphiques de prix de chaque ressource.
- Où vendre au mieux et quoi acheter moins cher.
- Combien se vend par jour et comment le prix évolue.
- S’ouvre avec le bouton « Analyse » de l’écran « Entreprises ».""",
        show=["Touchez « Analyse » : les graphiques de prix s’ouvrent."],
    ),
    "taxes": dict(
        t="Taxes",
        s="Les taux par échelon et où va la taxe.",
        b="""Chaque vente de ressource paie une taxe selon son échelon. L’administration fixe les taux ; voici les taux actuels.
[[table:taxes]]
- Vous voyez le montant net avant de publier le lot.
- Une part de la taxe ({{ref_pct}} % de l’accord) va à celui qui a invité le vendeur : le vendeur ne perd rien.
- Les effets des ressources d’échelon 3 peuvent baisser la commission de commerce.""",
    ),
    "deposit": dict(
        t="Recharge",
        s="Comment mettre des GRAM sur le compte principal.",
        b="""1. Touchez le solde → « Recharger ».
2. Liez un portefeuille directement dans cette fenêtre : Tonkeeper, Telegram Wallet ou un autre.
3. Indiquez le montant (dès {{deposit_min}} GRAM) et confirmez le transfert dans le portefeuille. **GRAM est la monnaie TON : envoyez uniquement des TON.**
4. L’argent arrive tout seul sur le compte principal, en général en quelques minutes : 1 GRAM = {{city_per_gram}} $CITY.
- Le jeu vous reconnaît au portefeuille d’où vient le transfert. N’envoyez que depuis le portefeuille lié à votre compte.
- Envoyé avant d’avoir lié le portefeuille ? Liez-le : le transfert sera crédité tout seul.
- Vous avez un code promo ? Saisissez-le dans la même fenêtre, dans l’onglet des codes.
> Rien au bout de 30 minutes ? Écrivez au [[support|support]] avec le lien du transfert.""",
        show=["Touchez le solde : « Recharger » s’y trouve."],
    ),
    "withdraw": dict(
        t="Retrait",
        s="Ce qu’on peut retirer et ce qu’il faut.",
        b="""Seul le compte **principal** se retire ; le bonus, non.
1. Touchez le solde → « Retirer ».
2. Indiquez le montant (à partir de {{withdraw_min}} GRAM) et confirmez par un code 2FA ou une Passkey.
3. La demande est vérifiée puis envoyée à votre portefeuille.
- La commission est de {{withdraw_fee}} %. Via la banque d’un joueur, c’est plus rapide, avec la commission propre de la banque (jusqu’à {{instant_fee_max}} %).""",
        show=["Touchez le solde : « Retirer » s’y trouve."],
    ),
    "security": dict(
        t="Pourquoi la 2FA et la Passkey",
        s="Les retraits en ont besoin, et voici pourquoi.",
        b="""Le portefeuille de retrait se change dans les réglages. Quelqu’un qui entre dans votre compte (téléphone, e-mail ou Telegram) pourrait y lier le sien.
- **2FA** : un code d’une application d’authentification.
- **Passkey** : une empreinte ou votre visage sur l’appareil.
Sans le code ou la Passkey, le retrait ne passe pas.
- Un nouveau portefeuille de retrait ou une nouvelle Passkey suspend les retraits 24 h, et vous recevez une notification. Ce n’était pas vous ? Contactez le support tout de suite.
> Le support ne demande jamais de codes, de mots de passe ni de phrase secrète.""",
        show=["Activez la 2FA : un code d’une application.", "Ou ajoutez une Passkey : empreinte ou visage."],
    ),
    "history": dict(
        t="Historique des opérations",
        s="Chaque achat, vente, taxe et récompense.",
        b="""Menu ☰ → Historique : toutes les opérations sur votre solde.
- Filtre par type : achats, ventes, taxes, récompenses, recharges, retraits.
- Chaque opération indique le montant, le compte (principal ou bonus) et l’heure.""",
        show=["Le filtre par type d’opération."],
    ),
    "credit": dict(
        t="Prêt garanti par une entreprise",
        s="De l’argent maintenant ; une part des revenus le rembourse.",
        b="""Empruntez des $CITY contre une entreprise en garantie, à l’État ou à la banque d’un joueur. Une part de vos revenus en argent principal rembourse seule ; les revenus en bonus (y compris les ventes à la Ville) ne remboursent pas le crédit.
- Seulement contre une entreprise de niveau 1 ou plus, jusqu’à {{credit_max}} % de sa valeur.
[[table:credit]]
- Aucun paiement pendant {{credit_days}} jours (une banque fixe son propre délai) : le prêt est en retard et le taux double.
- Encore {{credit_days}} jours de retard sans un seul paiement : l’entreprise est saisie. Tout paiement lève le retard.
- L’entreprise saisie est vendue ; on prélève le prêt et le double des intérêts : taux de {{credit_rate}} % → prêt × {{credit_back}}. Le reste est à vous.""",
        show=["Le bouton « Prendre un crédit »."],
    ),
    "banks": dict(
        t="Banques des joueurs",
        s="GRAM Bank : prêts et retraits rapides proposés par des joueurs.",
        b="""Le propriétaire d’une entreprise GRAM Bank est une banque.
- Il prête aux joueurs à son propre taux (pas plus de {{bank_rate_max}} %).
- Il assure des retraits rapides avec sa propre commission (jusqu’à {{instant_fee_max}} %).
- Seules les banques à 50 % de durabilité ou plus fonctionnent.""",
    ),
    "daily-login": dict(
        t="Connexion quotidienne",
        s="La récompense grandit {{daily_days}} jours de suite.",
        b="""Venez chaque jour : la récompense grandit, de {{daily_first}} à {{daily_last}} $CITY au jour {{daily_days}}.
- Pour la récupérer, remplissez un objectif du jour.
- Votre lien de parrainage doit aussi être dans la bio de votre profil Telegram : le bot la vérifie au moment de récupérer. Le lien est sur la carte de connexion quotidienne.
- Un jour manqué et la série recommence. Un bouclier de série sauve un jour manqué.
- Les récompenses vont au compte bonus.
- Absent {{cb_days}} jours ou plus ? Un cadeau de retour vous attend dans « Tâches » : des $CITY sur le compte bonus et une protection de l’entrepôt contre la détérioration. Après {{cb_big_days}} jours, le cadeau est plus gros et comprend un bouclier de série.""",
        show=["La carte de connexion quotidienne."],
    ),
    "quests": dict(
        t="Tâches et objectifs",
        s="Le parcours du débutant, les objectifs du jour et de la semaine.",
        b="""- **Parcours du débutant** : 7 objectifs d’affilée : entreprise, quart, achat, lot, vente, réparation, amélioration.
- **Objectifs du jour** : 3 chaque jour ; **de la semaine** : 3 de plus.
- La progression se compte seule : il reste à toucher « Récupérer ».
- Récompenses sur le compte bonus et en XP City Pass. Tous les objectifs de la semaine donnent un bouclier de série.""",
        show=["Les objectifs du jour."],
    ),
    "partner-tasks": dict(
        t="Tâches partenaires",
        s="Abonnements et actions chez les partenaires, contre des $CITY et des apparences.",
        b="""Tâches → « Partenaires » : s’abonner à une chaîne, ouvrir l’application d’un partenaire, etc.
- La récompense : des $CITY sur le compte bonus, parfois une apparence.
- Certaines tâches demandent un Telegram connecté.
- L’écran « Tâches » propose parfois aussi des tâches publicitaires : regarder une vidéo ou remplir la tâche d’un annonceur. La récompense : des $CITY sur le compte bonus ; leur nombre par jour est limité.""",
        show=["L’onglet des tâches partenaires."],
    ),
    "city-pass": dict(
        t="City Pass",
        s="Une saison de {{pass_levels}} niveaux : XP et récompenses.",
        b="""Le City Pass est une saison de {{pass_levels}} niveaux.
- L’XP vient des objectifs du jour et de la semaine, des quarts, des réparations, des ventes aux joueurs et de la série de connexions.
- **Voie gratuite** : une récompense à chaque niveau : boosts, ressources d’échelon 3, boucliers.
- **Premium** : des récompenses en plus aux niveaux 1, 5, 10… ; s’achète avec le compte principal.
- Le Premium rend votre **entrepôt ×{{pass_storage}}** pour la saison et les jours suivants où l’on peut encore récupérer les récompenses. Les récompenses Premium peuvent contenir des ressources ordinaires : elles vont directement à l’entrepôt, il faut de la place.
- Récupérez les récompenses avec le bouton « Récupérer ».""",
        show=["Votre niveau et l’XP de la saison."],
    ),
    "referrals": dict(
        t="Parrainage",
        s="Invitez des amis et recevez une part de la taxe sur leurs ventes.",
        b="""Le bouton 👥 en haut de « Entreprises » contient votre lien.
- Un ami joue via votre lien : vous recevez {{ref_pct}} % du montant de ses ventes sur le marché.
- C’est une part de la taxe : votre ami ne perd rien.
- La liste des invités et ce qu’ils ont rapporté s’y trouve aussi.
- Il y a parfois un concours de parrainage : une récompense pour chaque ami actif et des prix pour les trois premiers. Les conditions, le classement et le temps restant sont dans la fenêtre du concours, qui s’ouvre toute seule.""",
        show=["Touchez 👥 : votre lien et vos amis s’ouvrent."],
    ),
    "chat": dict(
        t="Chat",
        s="Le chat général et celui de l’alliance.",
        b="""Le chat général de tous les joueurs et celui de votre alliance.
- Négociez des affaires et partagez des conseils.
- Tout message se traduit d’un bouton.
- Ne suivez pas les liens d’inconnus et ne partagez jamais vos codes ; voir [[safety|Sécurité]].""",
        show=["Les canaux du chat : général et alliance."],
    ),
    "leagues": dict(
        t="Ligues",
        s="Une compétition hebdomadaire entre égaux.",
        b="""Chaque semaine, vous êtes dans un groupe de joueurs de force égale.
- Des points pour les objectifs, quarts, réparations, ventes (aux joueurs et à la Ville) et la série de connexions.
- Les meilleurs montent : Bronze → Argent → Or → Platine → Diamant.
- **‹ ›** : les autres ligues ; **« Toute la division »** : tous les joueurs, la recherche et les amis.
- Récompenses de la semaine : $CITY sur le compte bonus et boucliers de série.
> Les ventes entre comptes liés (un même appareil) ne comptent pas.""",
        show=["Parcourez les ligues avec les flèches.", "Le sélecteur de classements."],
    ),
    "alliances": dict(
        t="Alliances",
        s="Des équipes de joueurs : trésor, chat, niveaux.",
        b="""Une alliance est une équipe : trésor commun, chat et niveaux.
- Vous pouvez rejoindre tout de suite : ouverte, sur demande ou sur invitation.
- Pour en créer une : niveau {{alliance_level}} du City Pass, une entreprise et {{alliance_cost}} $CITY.
- L’XP de l’alliance vaut 10 % de l’XP City Pass de ses membres (au plus {{axp_cap}} par jour et par joueur) ; vous ne perdez rien. L’XP fait monter le niveau de l’alliance.
- « XP de l’alliance de la semaine » — l’XP gagnée par l’alliance depuis lundi (MSK) ; le lundi, le compteur repart de zéro.
- Niveaux : de 10 à 100 places (+10 par niveau). Bonus pour chaque membre : entrepôt +5 % (niv. 2), réparation −5 % (niv. 3), production +3 % (niv. 4 ; +5 % au niv. 10), taxe de vente −1 pt (niv. 5).
- Ouvrez n’importe quelle alliance depuis la liste : membres, XP apportée par chacun, bonus — puis rejoignez-la ou postulez sur place.
- Si vous quittez une alliance de vous-même, toutes vos entreprises produisent {{leave_step}} % de moins pendant {{leave_days}} jours. Chaque nouveau départ pendant ce temps ajoute {{leave_step}} % et relance le délai. À −{{leave_max}} %, impossible de rejoindre une alliance, de postuler ou de créer la vôtre avant la fin. Une exclusion ou une dissolution n’entraîne aucune pénalité.
- Les versements du trésor vont au compte bonus.""",
        show=["L’onglet « Alliance »."],
    ),
    "leaderboard": dict(
        t="Classement",
        s="Les meilleurs par solde, revenus, entreprises et commerce.",
        b="""Le classement montre les meilleurs joueurs. Tri :
- par solde, par revenus, par nombre d’entreprises, par nombre de parcelles, par volume de commerce.
- Votre place s’affiche en bas de la liste.""",
    ),
    "profile": dict(
        t="Profil du joueur",
        s="Statistiques, alliance, Founder Pass.",
        b="""Touchez votre avatar : votre profil s’ouvre avec les statistiques, l’alliance et le niveau City Pass.
- Les profils des autres joueurs s’ouvrent depuis le chat et les classements.""",
        show=["Votre profil."],
    ),
    "activity-rule": dict(
        t="Règle d’activité",
        s="La Ville reprend les entreprises de ceux qui ne commercent pas.",
        b="""Sur toute période de **{{act_days}} jours**, il faut **acheter {{act_buy}} unités** ou **en vendre {{act_sell}}** sur le marché : l’un des deux suffit.
- S’il reste 3 jours avant une saisie, nous prévenons dans le jeu et dans Telegram.
- Ci-dessous, vos chiffres des {{act_days}} derniers jours.""",
    ),
    "zero-limits": dict(
        t="Limites du niveau 0",
        s="Ce qui est impossible tant que l’entreprise est au niveau 0.",
        b="""Tant que vous avez une entreprise de niveau 0 :
- impossible d’acheter une autre entreprise ou de prendre un prêt ;
- l’argent des ventes va au compte bonus ;
- impossible de vendre ou de louer l’entreprise ;
- un autre joueur peut l’acheter au prix de la carte ×{{zero_mult}}.
Passer au niveau 1 lève toutes ces limites.""",
    ),
    "safety": dict(
        t="Sécurité et arnaques",
        s="Comment ne pas perdre son compte ni son argent.",
        b="""- Le support ne demande **jamais** de codes 2FA, de mots de passe ni de phrase secrète.
- Ne suivez pas les liens de messages privés « de l’administration ».
- Activez la 2FA ou une Passkey : les retraits en ont besoin.
- Commercez uniquement via le marché et les appels d’offres : « envoie l’argent, je t’envoie la ressource » est une arnaque.
> Un message suspect ? Signalez-le dans le chat ou écrivez au support.""",
    ),
    "faq": dict(
        t="Questions fréquentes",
        s="Des réponses courtes à l’essentiel.",
        b="""# Pourquoi mes marchandises ont-elles disparu ?
Chaque jour à {{spoil_time}} (heure de Moscou), une partie se détériore ; voir [[spoilage|Détérioration]]. Un lot invendu revient à l’entrepôt après {{lot_hours}} heures.
# Pourquoi mon entreprise ne produit-elle pas ?
Pas de quart, pas d’intrants ou une durabilité à 0 %.
# Pourquoi ne puis-je pas retirer mes bonus ?
Le compte bonus ne se dépense que dans le jeu.
# Pourquoi la Ville n’a-t-elle pas acheté mon lot ?
La Ville n’achète que l’échelon 1, et seulement à son prix ou moins.
# Où est passée mon entreprise gratuite ?
Le bail de {{lease_days}} jours s’est terminé sans amélioration, ou un autre joueur l’a achetée.
# Pourquoi mon prix hebdomadaire du jeu n’est-il pas arrivé ?
Les prix des places 1–5 arrivent le lundi à 00:00 MSK sur le solde bonus. La place N n’est payée que si le classement compte au moins 2×N joueurs. Seule compte votre meilleure partie avec essai ; l’entraînement ne compte pas. Plus — [[games|Jeux]].
# Pourquoi une partie n’a pas donné d’XP ?
Seules les parties avec récompense (avec essai) donnent de l’XP ; l’entraînement non. L’XP des jeux par jour est limité — une fois atteint, revenez demain.
# Pourquoi le jeu dit-il qu’il y a énormément de joueurs ?
Le serveur est occupé. Rien n’a été fait ni débité : réessayez dans quelques secondes.
# Pourquoi tous les emplacements ne sont-ils pas en vente ?
Ils s’ouvrent par lots à mesure que les emplacements ouverts sont pris ; voir [[districts|Quartiers et emplacements en vente]].""",
    ),
    "glossary": dict(
        t="Glossaire",
        s="Les mots du jeu en langage simple.",
        b="""= Alliance | Une équipe de joueurs avec un trésor et un chat
= Appel d’offres | Une commande de livraison quotidienne d’une ressource
= Boost | Un effet temporaire : démarrage auto des quarts, protection de l’entrepôt…
= Compte bonus | Récompenses du jeu : dépensées dans le jeu, non retirables
= Compte principal | L’argent que vous pouvez recharger et retirer
= Détérioration | La perte quotidienne d’une partie des marchandises à {{spoil_time}} (heure de Moscou)
= Échelon | Un groupe d’entreprises et de ressources : 1, 2 ou 3
= Effet | Un avantage temporaire : plus de production ou moins de frais
= Escrow | L’argent gelé pour un accord
= GRAM | La monnaie TON dans le jeu
= Lot | Votre annonce de vente d’une ressource sur le marché
= Mécène | Une entreprise d’échelon 3 dont l’effet agit sur ses partenaires de contrat
= Occuper | Prendre une entreprise gratuite de niveau 0 pour {{lease_days}} jours
= Prix de rachat | Le prix auquel la Ville achète une ressource ; le même pour tous
= Quart | {{shift_hours}} heures pendant lesquelles une entreprise produit et s’use
= Saisie | La Ville reprend une entreprise pour inactivité ou dette
= $CITY | La monnaie du jeu : 1 GRAM = {{city_per_gram}} $CITY""",
    ),
    "support": dict(
        t="Support",
        s="Willy GRAM et des agents humains.",
        b="""Menu ☰ → Aide : le chat de support.
- **Willy GRAM** répond d’abord : un assistant qui s’appuie sur la base de réponses. Il vérifie votre compte et envoie le lien vers l’article.
- Une personne prend le relais si besoin.
- Écrivez dans votre langue : la réponse arrive dans la même.
- Une idée pour le jeu ? Menu ☰ → Feuille de route → « Proposer une idée » : l’équipe la verra.
> Le support ne demande jamais de codes ni de phrase secrète.""",
        show=["Le menu ☰ : « Aide » s’y trouve."],
    ),
    "season": dict(
        t="Saison",
        s="Une compétition de plusieurs semaines avec une cagnotte.",
        b="""Pendant une saison, le bouton « Saison » apparaît dans « Entreprises ». On y voit le classement, votre place, les prix et le temps restant.
- **Les points** viennent d’actions payées avec le compte **principal** : achat de ressources, vente de ressources aux joueurs, réparation, amélioration, achat d’une entreprise à la Ville, accélération d’une livraison, record aux jeux. Ce qui compte cette saison et combien cela rapporte figure dans « Règles de la saison ».
- Ce qui est payé avec le compte bonus et les ventes à la Ville ne rapportent pas de points.
- **La cagnotte** grandit avec les paiements des joueurs pendant la saison. Chaque place primée reçoit sa part sur le compte principal ; certaines donnent aussi une apparence.
- Un prix demande un minimum de points, indiqué dans les règles.
- **Amis.** Si la saison le prévoit, vous recevez aussi des points pour les invités qui ont rempli les conditions.
> Les échanges entre comptes d’un même appareil ne comptent pas. Après la fin, l’administration vérifie les résultats, puis les prix arrivent.""",
    ),
    "blackout": dict(
        t="Black-out de l'île",
        s="L'île s'éteint : les joueurs rallument les quartiers ensemble en donnant des ressources.",
        b="""De temps en temps, l'île GRAM s'éteint pendant {{bo_hours}} heures. Chacun des 4 quartiers a sa propre liste de ressources dont le réseau a besoin.
1. Ouvrez « Black-out » — depuis la bande en haut de l'écran ou le menu de l'entreprise. Votre quartier est marqué « votre quartier ».
2. Choisissez un quartier et appuyez sur « Donner » : la ressource passe de votre entrepôt au réseau.
3. Pas assez de stock — achetez au marché ou signez un contrat avec un joueur qui le produit.
- Un quartier se rallume tout seul dès qu'il a tout reçu. Tous ceux qui ont donné reçoivent {{bo_reward}} % de la valeur en $CITY bonus et de l'XP City Pass.
- Les {{bo_top}} meilleurs fournisseurs du quartier montent sur la tour, et leurs bâtiments ont un cadre doré sur la carte. Le quartier gagne +{{bo_lit}} % de production pendant {{bo_lit_days}} jours.
- Temps écoulé : le quartier reste dans le noir, sa production est à −{{bo_fail}} % pendant {{bo_fail_days}} jours, et ceux qui ont donné récupèrent {{bo_refund}} % de la valeur.
> « Île rallumée N % » indique la part de tout ce dont l'île a besoin qui a déjà été donnée. La production ne dépend pas de ce chiffre.""",
    ),
    "games": dict(
        t='Jeux',
        s='9 mini-jeux : XP du City Pass et prix hebdomadaires en $CITY.',
        b="""Le bouton **« Jeux »** se trouve sur la page « Entreprises », sous « Missions ». Il contient 9 jeux : Serpent, 2048, Tir, Course, Basket, Gratte-ciel, Mémoire, Calcul rapide et Morpion.
- **Parties avec récompense.** Chaque jeu a {{gm_attempts}} essais ; un nouveau revient toutes les {{gm_regen}} h. Une telle partie donne de l’XP du City Pass : meilleur est le résultat, plus il y a d’XP. Parfois, pour récupérer l’XP, il faut regarder une courte pub après la partie ; s’il n’y a pas de pub, l’XP est crédité sans elle.
- **Entraînement.** Plus d’essais — continuez à jouer : sans XP et hors classement.
- **Classement de la semaine.** Chaque jeu a son classement — selon votre **meilleur** résultat de la semaine, pas la somme. La semaine va du lundi 00:00 au dimanche 23:59 MSK.
- **Prix.** Le lundi à 00:00 MSK, les places 1–5 de chaque jeu reçoivent des $CITY sur le solde bonus : {{gm_prizes}}. La place N est payée si le classement du jeu compte au moins 2×N joueurs (avec 6 joueurs — places 1–3). Parmi les comptes d’un même appareil, un seul reçoit un prix.
- **Record d’entraînement.** Vous battez votre record de la semaine à l’entraînement ? Dans les 15 minutes, vous pouvez le faire compter pour {{gm_record}} $CITY (solde bonus d’abord). Sans XP.
> Égalité : le premier à avoir fait le résultat passe devant. Le prix arrive avec une notification et apparaît dans l’« Historique ».""",
    ),
}
