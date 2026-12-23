"""Тексты Telegram-бота на 9 языках для блоков, которые раньше были только ru/en."""
from core.notif_i18n import norm_lang

T = {
    "welcome_linked": {
        "en": "🏙️ <b>GRAM City</b>\n\nWelcome back, <b>{name}!</b>\n\n💰 Balance: <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "ru": "🏙️ <b>GRAM City</b>\n\nДобро пожаловать, <b>{name}!</b>\n\n💰 Баланс: <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "es": "🏙️ <b>GRAM City</b>\n\n¡Bienvenido de nuevo, <b>{name}!</b>\n\n💰 Saldo: <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "zh": "🏙️ <b>GRAM City</b>\n\n欢迎回来，<b>{name}!</b>\n\n💰 余额：<b>{ton} GRAM</b>（{city} $CITY）{ref}",
        "fr": "🏙️ <b>GRAM City</b>\n\nBon retour, <b>{name} !</b>\n\n💰 Solde : <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "de": "🏙️ <b>GRAM City</b>\n\nWillkommen zurück, <b>{name}!</b>\n\n💰 Guthaben: <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "ja": "🏙️ <b>GRAM City</b>\n\nおかえりなさい、<b>{name}!</b>\n\n💰 残高：<b>{ton} GRAM</b>（{city} $CITY）{ref}",
        "ko": "🏙️ <b>GRAM City</b>\n\n다시 오신 것을 환영합니다, <b>{name}!</b>\n\n💰 잔액: <b>{ton} GRAM</b> ({city} $CITY){ref}",
        "id": "🏙️ <b>GRAM City</b>\n\nSelamat datang kembali, <b>{name}!</b>\n\n💰 Saldo: <b>{ton} GRAM</b> ({city} $CITY){ref}",
    },
    "welcome_new": {
        "en": "🌆 <b>GRAM CITY</b>\n\nHi, <b>{name}</b>! I'm your personal in-game assistant.\n\nTo start building your empire, open the game with the button below:\n\n1️⃣ <b>New player</b> — an account is created and linked to Telegram by itself\n2️⃣ <b>Already play in a browser?</b> There: Settings → Telegram → «Link Telegram»\n\nI'll send you income reports and important game alerts right here! 🚀",
        "ru": "🌆 <b>GRAM CITY</b>\n\nПривет, <b>{name}</b>! Я — твой персональный помощник в игре.\n\nЧтобы начать строить свою империю, открой игру кнопкой ниже:\n\n1️⃣ <b>Новый игрок</b> — аккаунт создастся и привяжется к Telegram сам\n2️⃣ <b>Уже играешь в браузере?</b> Там: «Настройки» → «Telegram» → «Привязать Telegram»\n\nЯ буду присылать тебе отчёты о доходах и важные игровые оповещения прямо сюда! 🚀",
        "es": "🌆 <b>GRAM CITY</b>\n\n¡Hola, <b>{name}</b>! Soy tu asistente personal en el juego.\n\nPara empezar a construir tu imperio, abre el juego con el botón de abajo:\n\n1️⃣ <b>Jugador nuevo</b>: la cuenta se crea y se vincula a Telegram sola\n2️⃣ <b>¿Ya juegas en el navegador?</b> Allí: Ajustes → Telegram → «Vincular Telegram»\n\n¡Te enviaré informes de ingresos y alertas importantes del juego aquí mismo! 🚀",
        "zh": "🌆 <b>GRAM CITY</b>\n\n你好，<b>{name}</b>！我是你的游戏私人助手。\n\n要开始建立你的帝国，请点击下方按钮打开游戏：\n\n1️⃣ <b>新玩家</b> — 账号会自动创建并绑定 Telegram\n2️⃣ <b>已在浏览器中游玩？</b>请在那里打开：设置 → Telegram → «绑定 Telegram»\n\n我会在这里向你发送收入报告和重要游戏提醒！🚀",
        "fr": "🌆 <b>GRAM CITY</b>\n\nSalut, <b>{name}</b> ! Je suis ton assistant personnel dans le jeu.\n\nPour commencer à bâtir ton empire, ouvre le jeu avec le bouton ci-dessous :\n\n1️⃣ <b>Nouveau joueur</b> — le compte est créé et lié à Telegram automatiquement\n2️⃣ <b>Tu joues déjà dans un navigateur ?</b> Là-bas : Paramètres → Telegram → «Lier Telegram»\n\nJe t'enverrai ici les rapports de revenus et les alertes importantes ! 🚀",
        "de": "🌆 <b>GRAM CITY</b>\n\nHallo, <b>{name}</b>! Ich bin dein persönlicher Assistent im Spiel.\n\nUm dein Imperium aufzubauen, öffne das Spiel mit der Schaltfläche unten:\n\n1️⃣ <b>Neuer Spieler</b> — das Konto wird automatisch erstellt und mit Telegram verknüpft\n2️⃣ <b>Du spielst schon im Browser?</b> Dort: Einstellungen → Telegram → «Telegram verknüpfen»\n\nIch schicke dir Einnahmenberichte und wichtige Spiel-Hinweise direkt hierher! 🚀",
        "ja": "🌆 <b>GRAM CITY</b>\n\nこんにちは、<b>{name}</b>！私はゲーム内のパーソナルアシスタントです。\n\n帝国の建設を始めるには、下のボタンでゲームを開いてください：\n\n1️⃣ <b>新規プレイヤー</b> — アカウントは自動で作成され、Telegram に連携されます\n2️⃣ <b>すでにブラウザでプレイ中？</b> そちらで：設定 → Telegram → «Telegram を連携»\n\n収入レポートと重要なゲーム通知をここに送ります！🚀",
        "ko": "🌆 <b>GRAM CITY</b>\n\n안녕하세요, <b>{name}</b>! 저는 게임 내 개인 도우미입니다.\n\n제국 건설을 시작하려면 아래 버튼으로 게임을 여세요:\n\n1️⃣ <b>신규 플레이어</b> — 계정이 자동으로 생성되고 Telegram에 연결됩니다\n2️⃣ <b>이미 브라우저에서 플레이 중인가요?</b> 브라우저에서: 설정 → Telegram → «Telegram 연결»\n\n수입 보고서와 중요한 게임 알림을 여기로 보내드립니다! 🚀",
        "id": "🌆 <b>GRAM CITY</b>\n\nHai, <b>{name}</b>! Saya asisten pribadi Anda di dalam game.\n\nUntuk mulai membangun kerajaan Anda, buka game dengan tombol di bawah:\n\n1️⃣ <b>Pemain baru</b> — akun dibuat dan terhubung ke Telegram secara otomatis\n2️⃣ <b>Sudah bermain di browser?</b> Di sana: Pengaturan → Telegram → «Hubungkan Telegram»\n\nSaya akan mengirim laporan pendapatan dan peringatan penting langsung ke sini! 🚀",
    },
    "friend": {"en": "friend", "ru": "друг", "es": "amigo", "zh": "朋友", "fr": "ami", "de": "Freund", "ja": "友達", "ko": "친구", "id": "teman"},
    "btn_settings": {"en": "⚙️ Settings", "ru": "⚙️ Настройки", "es": "⚙️ Ajustes", "zh": "⚙️ 设置", "fr": "⚙️ Paramètres", "de": "⚙️ Einstellungen", "ja": "⚙️ 設定", "ko": "⚙️ 설정", "id": "⚙️ Pengaturan"},
    "btn_help": {"en": "❓ Help", "ru": "❓ Помощь", "es": "❓ Ayuda", "zh": "❓ 帮助", "fr": "❓ Aide", "de": "❓ Hilfe", "ja": "❓ ヘルプ", "ko": "❓ 도움말", "id": "❓ Bantuan"},
    "btn_open_game": {"en": "🎮 Open Game", "ru": "🎮 Открыть игру", "es": "🎮 Abrir juego", "zh": "🎮 打开游戏", "fr": "🎮 Ouvrir le jeu", "de": "🎮 Spiel öffnen", "ja": "🎮 ゲームを開く", "ko": "🎮 게임 열기", "id": "🎮 Buka game"},
    "btn_back": {"en": "◀️ Back", "ru": "◀️ Назад", "es": "◀️ Atrás", "zh": "◀️ 返回", "fr": "◀️ Retour", "de": "◀️ Zurück", "ja": "◀️ 戻る", "ko": "◀️ 뒤로", "id": "◀️ Kembali"},
    "how_to_link": {
        "en": "🔗 <b>How to link Telegram to your GRAM City account:</b>\n\n1️⃣ <b>New player</b> — just open the game with the button below: the account is created and linked by itself\n2️⃣ <b>Your account was created in a browser</b> — open it there: <b>Settings</b> → <b>Telegram</b> → <b>«Link Telegram»</b>. This bot opens — done!\n\nAfter linking you will receive notifications about:\n• 💰 Deposits and withdrawals\n• 🏢 Business income\n• 📢 Important announcements",
        "ru": "🔗 <b>Как привязать Telegram к аккаунту GRAM City:</b>\n\n1️⃣ <b>Новый игрок</b> — просто откройте игру кнопкой ниже: аккаунт создастся и привяжется сам\n2️⃣ <b>Аккаунт создан в браузере</b> — откройте в нём <b>Настройки</b> → <b>Telegram</b> → <b>«Привязать Telegram»</b>. Откроется этот бот — готово!\n\nПосле привязки вы будете получать уведомления о:\n• 💰 Пополнениях и выводах\n• 🏢 Доходах от бизнесов\n• 📢 Важных объявлениях",
        "es": "🔗 <b>Cómo vincular Telegram a tu cuenta de GRAM City:</b>\n\n1️⃣ <b>Jugador nuevo</b>: abre el juego con el botón de abajo; la cuenta se crea y se vincula sola\n2️⃣ <b>Tu cuenta se creó en el navegador</b>: abre allí <b>Ajustes</b> → <b>Telegram</b> → <b>«Vincular Telegram»</b>. Se abrirá este bot — ¡listo!\n\nDespués recibirás notificaciones sobre:\n• 💰 Depósitos y retiros\n• 🏢 Ingresos de negocios\n• 📢 Anuncios importantes",
        "zh": "🔗 <b>如何将 Telegram 绑定到 GRAM City 账号：</b>\n\n1️⃣ <b>新玩家</b> — 点击下方按钮打开游戏：账号会自动创建并绑定\n2️⃣ <b>账号是在浏览器中创建的</b> — 请在那里打开<b>设置</b> → <b>Telegram</b> → <b>«绑定 Telegram»</b>。会打开此机器人 — 完成！\n\n绑定后您将收到以下通知：\n• 💰 充值与提现\n• 🏢 企业收入\n• 📢 重要公告",
        "fr": "🔗 <b>Comment lier Telegram à votre compte GRAM City :</b>\n\n1️⃣ <b>Nouveau joueur</b> — ouvrez le jeu avec le bouton ci-dessous : le compte est créé et lié automatiquement\n2️⃣ <b>Compte créé dans un navigateur</b> — ouvrez-y <b>Paramètres</b> → <b>Telegram</b> → <b>«Lier Telegram»</b>. Ce bot s'ouvre — c'est fait !\n\nAprès la liaison vous recevrez des notifications sur :\n• 💰 Dépôts et retraits\n• 🏢 Revenus des entreprises\n• 📢 Annonces importantes",
        "de": "🔗 <b>So verknüpfst du Telegram mit deinem GRAM-City-Konto:</b>\n\n1️⃣ <b>Neuer Spieler</b> — öffne einfach das Spiel mit der Schaltfläche unten: Das Konto wird automatisch erstellt und verknüpft\n2️⃣ <b>Dein Konto wurde im Browser erstellt</b> — öffne dort <b>Einstellungen</b> → <b>Telegram</b> → <b>«Telegram verknüpfen»</b>. Dieser Bot öffnet sich — fertig!\n\nDanach erhältst du Benachrichtigungen über:\n• 💰 Ein- und Auszahlungen\n• 🏢 Unternehmenseinnahmen\n• 📢 Wichtige Ankündigungen",
        "ja": "🔗 <b>Telegram を GRAM City アカウントに連携する方法：</b>\n\n1️⃣ <b>新規プレイヤー</b> — 下のボタンでゲームを開くだけ：アカウントは自動で作成・連携されます\n2️⃣ <b>ブラウザで作成したアカウント</b> — そちらで<b>設定</b> → <b>Telegram</b> → <b>«Telegram を連携»</b> を開いてください。このボットが開きます — 完了！\n\n連携後、次の通知を受け取れます：\n• 💰 入金と出金\n• 🏢 ビジネス収入\n• 📢 重要なお知らせ",
        "ko": "🔗 <b>Telegram을 GRAM City 계정에 연결하는 방법:</b>\n\n1️⃣ <b>신규 플레이어</b> — 아래 버튼으로 게임을 열기만 하세요: 계정이 자동으로 생성되고 연결됩니다\n2️⃣ <b>브라우저에서 만든 계정</b> — 브라우저에서 <b>설정</b> → <b>Telegram</b> → <b>«Telegram 연결»</b>을 여세요. 이 봇이 열립니다 — 완료!\n\n연결 후 다음 알림을 받습니다:\n• 💰 입금 및 출금\n• 🏢 사업 수입\n• 📢 중요 공지",
        "id": "🔗 <b>Cara menghubungkan Telegram ke akun GRAM City:</b>\n\n1️⃣ <b>Pemain baru</b> — cukup buka game dengan tombol di bawah: akun dibuat dan terhubung otomatis\n2️⃣ <b>Akun Anda dibuat di browser</b> — buka di sana <b>Pengaturan</b> → <b>Telegram</b> → <b>«Hubungkan Telegram»</b>. Bot ini akan terbuka — selesai!\n\nSetelah terhubung Anda akan menerima notifikasi tentang:\n• 💰 Deposit dan penarikan\n• 🏢 Pendapatan bisnis\n• 📢 Pengumuman penting",
    },
    "section_not_found": {"en": "Section not found", "ru": "Раздел не найден", "es": "Sección no encontrada", "zh": "未找到该部分", "fr": "Section introuvable", "de": "Abschnitt nicht gefunden", "ja": "セクションが見つかりません", "ko": "섹션을 찾을 수 없습니다", "id": "Bagian tidak ditemukan"},
    "help_plots": {"en": "Plots & auction", "ru": "Участки и аукцион", "es": "Parcelas y subasta", "zh": "地块与拍卖", "fr": "Parcelles et enchères", "de": "Grundstücke & Auktion", "ja": "区画とオークション", "ko": "부지 및 경매", "id": "Lahan & lelang"},
    "help_businesses": {"en": "My businesses", "ru": "Мои бизнесы", "es": "Mis negocios", "zh": "我的企业", "fr": "Mes entreprises", "de": "Meine Unternehmen", "ja": "マイビジネス", "ko": "내 사업", "id": "Bisnis saya"},
    "help_market": {"en": "Market & prices", "ru": "Рынок и цены", "es": "Mercado y precios", "zh": "市场与价格", "fr": "Marché et prix", "de": "Markt & Preise", "ja": "マーケットと価格", "ko": "마켓 및 가격", "id": "Pasar & harga"},
    "help_alliances": {"en": "Alliances & patrons", "ru": "Альянсы и патроны", "es": "Alianzas y patrones", "zh": "联盟与赞助人", "fr": "Alliances et patrons", "de": "Allianzen & Patrone", "ja": "同盟とパトロン", "ko": "동맹 및 패트론", "id": "Aliansi & patron"},
    "help_buffs": {"en": "Tier-3 buffs", "ru": "Баффы T3", "es": "Mejoras Tier-3", "zh": "三级增益", "fr": "Buffs Tier-3", "de": "Tier-3-Buffs", "ja": "Tier-3 バフ", "ko": "3티어 버프", "id": "Buff Tier-3"},
    "help_wallet": {"en": "Wallet & withdrawals", "ru": "Кошелёк и вывод", "es": "Cartera y retiros", "zh": "钱包与提现", "fr": "Portefeuille et retraits", "de": "Wallet & Auszahlungen", "ja": "ウォレットと出金", "ko": "지갑 및 출금", "id": "Dompet & penarikan"},
    "help_settings": {"en": "Settings & Telegram", "ru": "Настройки и Telegram", "es": "Ajustes y Telegram", "zh": "设置与 Telegram", "fr": "Paramètres et Telegram", "de": "Einstellungen & Telegram", "ja": "設定と Telegram", "ko": "설정 및 Telegram", "id": "Pengaturan & Telegram"},
    "help_admin": {"en": "Admin panel", "ru": "Админ-панель", "es": "Panel de admin", "zh": "管理面板", "fr": "Panneau admin", "de": "Admin-Panel", "ja": "管理パネル", "ko": "관리자 패널", "id": "Panel admin"},
}


def bt(key: str, lang: str, **vars_) -> str:
    d = T.get(key, {})
    s = d.get(norm_lang(lang)) or d.get("en") or key
    if vars_:
        try:
            s = s.format(**vars_)
        except (KeyError, IndexError, ValueError):
            for k, v in vars_.items():
                s = s.replace("{" + k + "}", str(v))
    return s
