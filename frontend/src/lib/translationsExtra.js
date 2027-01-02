import { RESOURCE_NAMES } from './resourceConfig';
// Resource and business name translations (per-code i18n)
export const resourceI18n = {
  energy:        { en: 'Energy',      ru: 'Энергия',     es: 'Energía',     zh: '能量',   fr: 'Énergie',     de: 'Energie',    ja: 'エネルギー', ko: '에너지' },
  cu:            { en: 'CU',          ru: 'Вычисления',  es: 'CU',          zh: '算力',   fr: 'CU',          de: 'CU',         ja: 'CU',        ko: 'CU' },
  quartz:        { en: 'Quartz',      ru: 'Кварц',       es: 'Cuarzo',      zh: '石英',   fr: 'Quartz',      de: 'Quarz',      ja: 'クォーツ',   ko: '석영' },
  traffic:       { en: 'Traffic',     ru: 'Трафик',      es: 'Tráfico',     zh: '流量',   fr: 'Trafic',      de: 'Traffic',    ja: 'トラフィック', ko: '트래픽' },
  cooling:       { en: 'Cooling',     ru: 'Охлаждение',  es: 'Refrigeración', zh: '冷却', fr: 'Refroidissement', de: 'Kühlung', ja: '冷却',     ko: '냉각' },
  biomass:       { en: 'Biomass',     ru: 'Биомасса',    es: 'Biomasa',     zh: '生物量', fr: 'Biomasse',    de: 'Biomasse',   ja: 'バイオマス', ko: '바이오매스' },
  scrap:         { en: 'Scrap',       ru: 'Металлолом',  es: 'Chatarra',    zh: '废料',   fr: 'Ferraille',   de: 'Schrott',    ja: 'スクラップ', ko: '스크랩' },
  chips:         { en: 'Chips',       ru: 'Микросхемы',  es: 'Chips',       zh: '芯片',   fr: 'Puces',       de: 'Chips',      ja: 'チップ',    ko: '칩' },
  nft:           { en: 'NFT art',     ru: 'NFT-арт',     es: 'Arte NFT',    zh: 'NFT艺术', fr: 'Art NFT',    de: 'NFT-Kunst',  ja: 'NFTアート', ko: 'NFT 아트' },
  neurocode:     { en: 'Neurocode',   ru: 'Нейрокод',    es: 'Neurocódigo', zh: '神经码', fr: 'Neurocode',   de: 'Neurocode',  ja: 'ニューロコード', ko: '뉴로코드' },
  logistics:     { en: 'Logistics',   ru: 'Логистика',   es: 'Logística',   zh: '物流',   fr: 'Logistique',  de: 'Logistik',   ja: '物流',     ko: '물류' },
  repair_kits:   { en: 'Repair kit',  ru: 'Ремкомплект', es: 'Kit de reparación', zh: '维修套件', fr: 'Kit de réparation', de: 'Reparaturset', ja: '修理キット', ko: '수리 키트' },
  vr_experience: { en: 'VR experience', ru: 'VR-опыт',   es: 'Experiencia VR', zh: 'VR体验', fr: 'Expérience VR', de: 'VR-Erlebnis', ja: 'VR体験', ko: 'VR 경험' },
  crops:         { en: 'Crops',       ru: 'Урожай',      es: 'Cultivos',    zh: '作物',   fr: 'Récoltes',    de: 'Ernte',      ja: '作物',     ko: '작물' },
  materials:     { en: 'Materials',   ru: 'Материалы',   es: 'Materiales',  zh: '材料',   fr: 'Matériaux',   de: 'Materialien', ja: '素材',    ko: '재료' },
  goods:         { en: 'Goods',       ru: 'Товары',      es: 'Bienes',      zh: '商品',   fr: 'Marchandises', de: 'Waren',     ja: '商品',     ko: '상품' },
  neuro_core:    { en: 'Neuro core',  ru: 'Нейро-ядро',  es: 'Núcleo neural', zh: '神经核心', fr: 'Noyau neural', de: 'Neuro-Kern', ja: 'ニューロコア', ko: '뉴로 코어' },
  gold_bill:     { en: 'Gold bill',   ru: 'Золотой вексель', es: 'Letra de oro', zh: '金券', fr: 'Lettre d\'or', de: 'Goldwechsel', ja: 'ゴールドビル', ko: '금 어음' },
  license_token: { en: 'License',     ru: 'Лицензия',    es: 'Licencia',    zh: '执照',   fr: 'Licence',     de: 'Lizenz',     ja: 'ライセンス', ko: '라이선스' },
  luck_chip:     { en: 'Luck chip',   ru: 'Фишка удачи', es: 'Ficha de suerte', zh: '幸运芯片', fr: 'Jeton de chance', de: 'Glückschip', ja: 'ラッキーチップ', ko: '행운 칩' },
  war_protocol:  { en: 'War protocol', ru: 'Боевой протокол', es: 'Protocolo de guerra', zh: '战斗协议', fr: 'Protocole de guerre', de: 'Kampfprotokoll', ja: 'ウォー・プロトコル', ko: '전투 프로토콜' },
  bio_module:    { en: 'Bio module',  ru: 'Био-модуль',  es: 'Bio módulo',  zh: '生物模块', fr: 'Bio-module', de: 'Bio-Modul',  ja: 'バイオモジュール', ko: '바이오 모듈' },
  gateway_code:  { en: 'Gateway code', ru: 'Код шлюза', es: 'Código de pasarela', zh: '网关代码', fr: 'Code de passerelle', de: 'Gateway-Code', ja: 'ゲートウェイコード', ko: '게이트웨이 코드' },
  profit_ton:    { en: 'Cyber Food', ru: 'Кибер-фуд', es: 'Cibercomida', zh: '赛博食品', fr: 'Cyber-aliment', de: 'Cyberfood', ja: 'サイバーフード', ko: '사이버 푸드' },
};

// The real names of the 21 game resources live in resourceConfig.RESOURCE_NAMES (the same names as the backend
// and the market cards) — tResource() uses them, so every page shows one name per resource.
Object.entries(RESOURCE_NAMES).forEach(([k, v]) => { resourceI18n[k] = { ...(resourceI18n[k] || {}), ...v }; });

// Business names by code (mirrors backend BUSINESSES dict)
export const businessI18n = {
  // Tier 1 — backend canonical keys
  helios:         { en: 'Solar Station',  ru: 'Солнечная станция', es: 'Estación solar',  zh: '太阳能站',  fr: 'Station solaire',   de: 'Solarstation',   ja: 'ソーラーステーション', ko: '태양광 발전소' },
  nano_dc:        { en: 'Data Center',    ru: 'Дата-центр',        es: 'Centro de datos', zh: '数据中心',  fr: 'Centre de données', de: 'Rechenzentrum',  ja: 'データセンター',  ko: '데이터 센터' },
  quartz_mine:    { en: 'Quartz Mine',    ru: 'Шахта Кварца',      es: 'Mina de cuarzo',  zh: '石英矿',     fr: 'Mine de quartz',    de: 'Quarzmine',      ja: 'クォーツ鉱山',    ko: '석영 광산' },
  signal_tower:   { en: 'Signal Tower',   ru: 'Вышка Трафика',     es: 'Torre de señal',  zh: '信号塔',     fr: 'Tour de signal',    de: 'Signalturm',     ja: 'シグナルタワー',  ko: '신호 타워' },
  hydro_cooling:  { en: 'Hydro Cooling',  ru: 'Хладокомбинат',     es: 'Hidrorefrigeración', zh: '水冷设施', fr: 'Refroidissement hydro', de: 'Hydro-Kühlanlage', ja: 'ハイドロ冷却',    ko: '수냉 시설' },
  cold_storage:   { en: 'Cold Storage',   ru: 'Холодильник',       es: 'Almacenamiento frío', zh: '冷库', fr: 'Stockage frigorifique', de: 'Kühllager', ja: '冷蔵庫', ko: '냉장 창고' },
  bio_farm:       { en: 'Bio Farm',       ru: 'Био-ферма',         es: 'Bio-granja',      zh: '生物农场',   fr: 'Bio-ferme',         de: 'Bio-Farm',       ja: 'バイオファーム',  ko: '바이오 농장' },
  scrap_yard:     { en: 'Scrap Yard',     ru: 'Свалка',            es: 'Chatarrería',     zh: '废料场',     fr: 'Casse',             de: 'Schrottplatz',   ja: '廃品置き場',     ko: '폐품장' },

  // Legacy aliases (kept for backwards compatibility)
  solar_farm:     { en: 'Solar Farm',     ru: 'Солнечная ферма', es: 'Granja solar',     zh: '太阳能农场', fr: 'Ferme solaire',     de: 'Solar-Farm',     ja: 'ソーラーファーム', ko: '태양광 농장' },
  data_pipeline:  { en: 'Data Pipeline',  ru: 'Дата-трубопровод', es: 'Tubería de datos', zh: '数据管道',   fr: 'Pipeline de données', de: 'Daten-Pipeline', ja: 'データパイプライン', ko: '데이터 파이프라인' },
  data_node:      { en: 'Data Node',      ru: 'Дата-нода',        es: 'Nodo de datos',   zh: '数据节点',   fr: 'Nœud de données',   de: 'Datenknoten',    ja: 'データノード',    ko: '데이터 노드' },
  cooling_tower:  { en: 'Cooling Tower',  ru: 'Башня охлаждения', es: 'Torre de refrigeración', zh: '冷却塔', fr: 'Tour de refroidissement', de: 'Kühlturm', ja: '冷却塔', ko: '냉각탑' },
  scrapyard:      { en: 'Scrapyard',      ru: 'Свалка',           es: 'Chatarrería',     zh: '废料场',     fr: 'Casse',             de: 'Schrottplatz',   ja: '廃品置き場',      ko: '폐품장' },
  // Tier 2
  chips_factory:  { en: 'Chips Factory',  ru: 'Завод Микросхем',  es: 'Fábrica de chips', zh: '芯片厂',     fr: 'Usine de puces',    de: 'Chip-Fabrik',    ja: 'チップ工場',      ko: '칩 공장' },
  chip_factory:   { en: 'Chip Factory',   ru: 'Завод микросхем',  es: 'Fábrica de chips', zh: '芯片厂',     fr: 'Usine de puces',    de: 'Chip-Fabrik',    ja: 'チップ工場',      ko: '칩 공장' },
  nft_studio:     { en: 'NFT Studio',     ru: 'NFT-студия',       es: 'Estudio NFT',     zh: 'NFT 工作室', fr: 'Studio NFT',        de: 'NFT-Studio',     ja: 'NFTスタジオ',     ko: 'NFT 스튜디오' },
  ai_lab:         { en: 'AI Lab',         ru: 'AI-лаборатория',   es: 'Laboratorio IA',  zh: 'AI 实验室',  fr: 'Labo IA',           de: 'KI-Labor',       ja: 'AIラボ',         ko: 'AI 연구소' },
  logistics_hub:  { en: 'Logistics Hub',  ru: 'Логистический хаб', es: 'Hub logístico',  zh: '物流中心',   fr: 'Hub logistique',    de: 'Logistik-Hub',   ja: 'ロジスティクスハブ', ko: '물류 허브' },
  logistics:      { en: 'Logistics',      ru: 'Логистика',         es: 'Logística',      zh: '物流',       fr: 'Logistique',        de: 'Logistik',       ja: '物流',             ko: '물류' },
  cyber_cafe:     { en: 'Cyber Cafe',     ru: 'Кибер-кафе',       es: 'Cibercafé',       zh: '网吧',       fr: 'Cybercafé',         de: 'Cybercafé',      ja: 'サイバーカフェ',   ko: '사이버 카페' },
  repair_shop:    { en: 'Repair Shop',    ru: 'Ремонтная мастерская', es: 'Taller',     zh: '维修店',     fr: 'Atelier',           de: 'Werkstatt',      ja: '修理店',          ko: '수리점' },
  repair_zone:    { en: 'Repair Zone',    ru: 'Ремонтная зона',    es: 'Zona de reparación', zh: '维修区', fr: 'Zone de réparation', de: 'Reparaturzone', ja: '修理ゾーン',     ko: '수리 구역' },
  vr_club:        { en: 'VR Club',        ru: 'VR-клуб',          es: 'Club VR',         zh: 'VR 俱乐部',  fr: 'Club VR',           de: 'VR-Club',        ja: 'VRクラブ',        ko: 'VR 클럽' },
  // Tier 3 (patron)
  validator:      { en: 'Validator',      ru: 'Валидатор',        es: 'Validador',       zh: '验证者',     fr: 'Validateur',        de: 'Validator',      ja: 'バリデーター',    ko: '검증자' },
  gram_bank:      { en: 'Gram Bank',      ru: 'Банк Gram',        es: 'Banco Gram',      zh: 'Gram 银行',  fr: 'Banque Gram',       de: 'Gram-Bank',      ja: 'Gram銀行',       ko: 'Gram 은행' },
  dex:            { en: 'DEX',            ru: 'DEX-биржа',        es: 'DEX',             zh: 'DEX',        fr: 'DEX',               de: 'DEX',            ja: 'DEX',            ko: 'DEX' },
  casino:         { en: 'Casino',         ru: 'Казино',           es: 'Casino',          zh: '赌场',       fr: 'Casino',            de: 'Casino',         ja: 'カジノ',         ko: '카지노' },
  arena:          { en: 'Arena',          ru: 'Арена',            es: 'Arena',           zh: '竞技场',     fr: 'Arène',             de: 'Arena',          ja: 'アリーナ',        ko: '아레나' },
  incubator:      { en: 'Incubator',      ru: 'Инкубатор',        es: 'Incubadora',      zh: '孵化器',     fr: 'Incubateur',        de: 'Inkubator',      ja: 'インキュベーター', ko: '인큐베이터' },
  bridge:         { en: 'Bridge',         ru: 'Мост',             es: 'Puente',          zh: '桥梁',       fr: 'Pont',              de: 'Brücke',         ja: 'ブリッジ',        ko: '브리지' },
};

// Helpers — fallback chain: lang → en → code itself
export const tResource = (code, lang = 'en') =>
  resourceI18n[code]?.[lang] || resourceI18n[code]?.en || code;
export const tBusiness = (code, lang = 'en') =>
  businessI18n[code]?.[lang] || businessI18n[code]?.en || code;

// Tier-3 patron buff translations (id → {name, description} per language)
export const buffI18n = {
  repair_discount: {
    name: { en: 'Repair Permit', ru: 'Ремонтный допуск', es: 'Permiso de reparación', zh: '维修许可', fr: 'Permis de réparation', de: 'Reparaturgenehmigung', ja: '修理許可', ko: '수리 허가', id: 'Izin Perbaikan' },
    description: { en: 'Building repair cost reduced by 25%.', ru: 'Стоимость починки здания снижена на 25%.', es: 'El costo de reparación se reduce un 25%.', zh: '建筑维修费用降低25%。', fr: 'Coût de réparation réduit de 25%.', de: 'Reparaturkosten um 25% reduziert.', ja: '建物の修理コストが25%減少。', ko: '건물 수리 비용 25% 감소.', id: 'Biaya perbaikan bangunan turun 25%.' },
  },
  deep_storage: {
    name: { en: 'Deep Storage', ru: 'Глубокие закрома', es: 'Almacenamiento profundo', zh: '深层仓储', fr: 'Stockage profond', de: 'Tieflager', ja: '深層倉庫', ko: '깊은 창고', id: 'Gudang Dalam' },
    description: { en: '+10% to total warehouse capacity.', ru: '+10% к объёму общего склада.', es: '+10% a la capacidad total del almacén.', zh: '总仓库容量 +10%。', fr: '+10% à la capacité totale du stockage.', de: '+10% Gesamtlagerkapazität.', ja: '総倉庫容量 +10%。', ko: '전체 창고 용량 +10%.', id: '+10% kapasitas gudang total.' },
  },
  stakhanovets: {
    name: { en: 'Stakhanovite', ru: 'Стахановец', es: 'Estajanovista', zh: '劳模', fr: 'Stakhanoviste', de: 'Stachanowez', ja: 'スタハノフ運動家', ko: '스타하노프', id: 'Stakhanovis' },
    description: { en: '+7% output at the same consumption.', ru: '+7% к объёму выпуска при том же потреблении.', es: '+7% de producción con el mismo consumo.', zh: '在相同消耗下产出 +7%。', fr: '+7% de production à consommation égale.', de: '+7% Produktion bei gleichem Verbrauch.', ja: '同じ消費量で出力 +7%。', ko: '동일한 소비로 출력 +7%.', id: '+7% hasil produksi dengan konsumsi yang sama.' },
  },
  lean_production: {
    name: { en: 'Lean Production', ru: 'Бережливое производство', es: 'Producción ajustada', zh: '精益生产', fr: 'Production allégée', de: 'Schlanke Produktion', ja: 'リーン生産', ko: '린 생산', id: 'Produksi Ramping' },
    description: { en: 'Raw material consumption reduced by 5%.', ru: 'Потребление сырья снижено на 5%.', es: 'Consumo de materia prima reducido en 5%.', zh: '原料消耗降低5%。', fr: 'Consommation de matières premières réduite de 5%.', de: 'Rohstoffverbrauch um 5% reduziert.', ja: '原材料の消費量が5%減少。', ko: '원자재 소비량 5% 감소.', id: 'Konsumsi bahan baku turun 5%.' },
  },
  second_chance: {
    name: { en: 'Second Chance', ru: 'Второй шанс', es: 'Segunda oportunidad', zh: '第二次机会', fr: 'Seconde chance', de: 'Zweite Chance', ja: 'セカンドチャンス', ko: '두 번째 기회', id: 'Kesempatan Kedua' },
    description: { en: '2% chance the building completes a cycle without spending raw materials.', ru: '2% шанс, что здание отработает цикл, не потратив сырьё.', es: '2% de probabilidad de completar un ciclo sin gastar materiales.', zh: '2% 几率：建筑完成一次生产周期而不消耗原料。', fr: '2% de chance qu\'un bâtiment effectue un cycle sans matières premières.', de: '2% Chance, dass ein Gebäude einen Zyklus ohne Rohstoffe abschließt.', ja: '2%の確率で建物が原料を消費せずにサイクルを完了。', ko: '2% 확률로 건물이 원자재를 소모하지 않고 한 사이클을 수행.', id: 'Peluang 2% bangunan menyelesaikan siklus tanpa memakai bahan baku.' },
  },
  offshore_zone: {
    name: { en: 'Offshore Zone', ru: 'Оффшорная зона', es: 'Zona offshore', zh: '离岸区', fr: 'Zone offshore', de: 'Offshore-Zone', ja: 'オフショアゾーン', ko: '역외 지역', id: 'Zona Offshore' },
    description: { en: '−1.5% trading commission on sale.', ru: '−1.5% к торговой комиссии при продаже.', es: '−1.5% de comisión comercial en la venta.', zh: '出售时交易佣金 −1.5%。', fr: '−1.5% de commission de trading sur la vente.', de: '−1.5% Handelsprovision beim Verkauf.', ja: '販売時の取引手数料 −1.5%。', ko: '판매 시 거래 수수료 −1.5%.', id: '−1,5% komisi perdagangan saat menjual.' },
  },
  trade_attache: {
    name: { en: 'Trade Attaché', ru: 'Торговый атташе', es: 'Agregado comercial', zh: '商务参赞', fr: 'Attaché commercial', de: 'Handelsattaché', ja: '通商アタッシェ', ko: '무역 공사', id: 'Atase Dagang' },
    description: { en: 'Increases active trading slot limit by +1.', ru: 'Увеличивает лимит активных торговых слотов на +1.', es: 'Aumenta el límite de espacios de comercio activos en +1.', zh: '活动交易栏位上限 +1。', fr: 'Augmente la limite de slots de trading actifs de +1.', de: 'Erhöht das Limit aktiver Handelsslots um +1.', ja: 'アクティブな取引スロット上限を +1。', ko: '활성 거래 슬롯 한도 +1.', id: 'Batas slot perdagangan aktif +1.' },
  },
  sensor_control: {
    name: { en: 'Sensor Control', ru: 'Сенсорный контроль', es: 'Control sensorial', zh: '传感控制', fr: 'Contrôle capteur', de: 'Sensorsteuerung', ja: 'センサー制御', ko: '센서 제어', id: 'Kontrol Sensor' },
    description: { en: '+3% chance for critical production (×2 output).', ru: '+3% к шансу на критическое производство (x2 выпуск).', es: '+3% de probabilidad de producción crítica (×2 producción).', zh: '+3% 几率触发暴击生产（×2 产出）。', fr: '+3% de chance de production critique (×2 sortie).', de: '+3% Chance auf kritische Produktion (×2 Ausstoß).', ja: 'クリティカル生産の確率 +3%（出力×2）。', ko: '치명적 생산 확률 +3% (산출 ×2).', id: '+3% peluang produksi kritis (hasil ×2).' },
  },
  tax_break: {
    name: { en: 'Tax Break', ru: 'Налоговая льгота', es: 'Exención fiscal', zh: '税收减免', fr: 'Allègement fiscal', de: 'Steuervorteil', ja: '税制優遇', ko: '세금 감면', id: 'Keringanan Pajak' },
    description: { en: '−17% withdrawal commission.', ru: '−17% комиссии на вывод средств.', es: '−17% de comisión de retiro.', zh: '提现手续费 −17%。', fr: '−17% de commission de retrait.', de: '−17% Auszahlungsgebühr.', ja: '出金手数料 −17%。', ko: '출금 수수료 −17%.', id: '−17% komisi penarikan.' },
  },
};

export const tBuff = (id, field = 'name', lang = 'en') =>
  buffI18n[id]?.[field]?.[lang] || buffI18n[id]?.[field]?.en || '';

// Alliance/Patron contract types (for "Publish offer" modal & contracts list)
export const contractI18n = {
  tax_haven: {
    name: { en: 'Tax Haven', ru: 'Налоговая Гавань', es: 'Refugio Fiscal', zh: '避税港', fr: 'Paradis fiscal', de: 'Steuerparadies', ja: '租税回避地', ko: '조세 피난처', id: 'Surga Pajak' },
    description: { en: 'Vassal pays 10% of income on resource sales.', ru: 'Вассал платит 10% от дохода при продаже ресурсов', es: 'El vasallo paga 10% de los ingresos al vender recursos.', zh: '附庸出售资源时支付 10% 收益。', fr: 'Le vassal paie 10% de revenus sur les ventes de ressources.', de: 'Vasall zahlt 10% des Einkommens beim Ressourcenverkauf.', ja: '従属者はリソース販売時に収入の10%を支払う。', ko: '봉신은 자원 판매 시 수익의 10%를 지불합니다.', id: 'Bawahan membayar 10% pendapatan dari penjualan sumber daya.' },
    vassal_note: { en: '10% of income on sale', ru: '10% от дохода при продаже', es: '10% de ingresos al vender', zh: '出售时收入的10%', fr: '10% du revenu de la vente', de: '10% des Einkommens beim Verkauf', ja: '販売時の収入の10%', ko: '판매 수익의 10%', id: '10% pendapatan saat menjual' },
    patron_note: { en: 'You receive 10% of the vassal\'s profit', ru: 'Получаете 10% от прибыли вассала', es: 'Recibes 10% del beneficio del vasallo', zh: '获得附庸利润的 10%', fr: 'Vous recevez 10% du bénéfice du vassal', de: 'Du erhältst 10% des Vasallengewinns', ja: '従属者の利益の10%を受け取る', ko: '봉신 수익의 10%를 받습니다', id: 'Kamu menerima 10% laba bawahan' },
  },
  raw_material: {
    name: { en: 'Raw Material Outpost', ru: 'Сырьевой Придаток', es: 'Apéndice de Materias Primas', zh: '原料附属', fr: 'Annexe matières premières', de: 'Rohstoffanhang', ja: '原料附属', ko: '원료 부속', id: 'Pos Bahan Baku' },
    description: { en: 'Vassal sends 15% of produced resources every tick.', ru: 'Вассал отдаёт 15% произведённых ресурсов каждый тик', es: 'El vasallo entrega 15% de los recursos producidos por cada tick.', zh: '附庸每 tick 上交 15% 产出的资源。', fr: 'Le vassal verse 15% des ressources produites à chaque tick.', de: 'Vasall gibt jeden Tick 15% der produzierten Ressourcen ab.', ja: '従属者は毎ティック生産資源の15%を提供する。', ko: '봉신은 매 틱 생산된 자원의 15%를 제공합니다.', id: 'Bawahan menyerahkan 15% sumber daya yang diproduksi setiap tick.' },
    vassal_note: { en: '15% of produced resources', ru: '15% произведённых ресурсов', es: '15% de los recursos producidos', zh: '产出的15%资源', fr: '15% des ressources produites', de: '15% der produzierten Ressourcen', ja: '生産資源の15%', ko: '생산 자원의 15%', id: '15% sumber daya yang diproduksi' },
    patron_note: { en: 'You receive 15% of the vassal\'s resources', ru: 'Получаете 15% ресурсов вассала', es: 'Recibes 15% de los recursos del vasallo', zh: '获得附庸 15% 的资源', fr: 'Vous recevez 15% des ressources du vassal', de: 'Du erhältst 15% der Vasallenressourcen', ja: '従属者のリソースの15%を受け取る', ko: '봉신 자원의 15%를 받습니다', id: 'Kamu menerima 15% sumber daya bawahan' },
  },
  tech_umbrella: {
    name: { en: 'Tech Umbrella', ru: 'Технологический Зонтик', es: 'Paraguas Tecnológico', zh: '科技保护伞', fr: 'Parapluie technologique', de: 'Technologischer Schirm', ja: 'テクノロジー傘', ko: '기술 우산', id: 'Payung Teknologi' },
    description: { en: 'Fixed rent of 100 $CITY/day.', ru: 'Фиксированная рента 100 $CITY/день', es: 'Renta fija de 100 $CITY/día.', zh: '每日固定租金 100 $CITY。', fr: 'Loyer fixe de 100 $CITY/jour.', de: 'Feste Miete von 100 $CITY/Tag.', ja: '固定賃料 100 $CITY/日。', ko: '고정 임대료 100 $CITY/일.', id: 'Sewa tetap 100 $CITY/hari.' },
    vassal_note: { en: '100 $CITY/day', ru: '100 $CITY/день', es: '100 $CITY/día', zh: '100 $CITY/天', fr: '100 $CITY/jour', de: '100 $CITY/Tag', ja: '100 $CITY/日', ko: '100 $CITY/일', id: '100 $CITY/hari' },
    patron_note: { en: 'Fixed rent of 100 $CITY/day', ru: 'Фиксированная рента 100 $CITY/день', es: 'Renta fija de 100 $CITY/día', zh: '每日固定租金 100 $CITY', fr: 'Loyer fixe de 100 $CITY/jour', de: 'Feste Miete von 100 $CITY/Tag', ja: '固定賃料 100 $CITY/日', ko: '고정 임대료 100 $CITY/일', id: 'Sewa tetap 100 $CITY/hari' },
  },
};

export const tContract = (id, field = 'name', lang = 'en') =>
  contractI18n[id]?.[field]?.[lang] || contractI18n[id]?.[field]?.en || '';

// Tier-3 RESOURCE buffs (keyed by resource_id consumed)
// Tier-3 resource buffs: the buff carries the RESOURCE's name (one name per resource everywhere — «Боевой протокол»,
// not a separate buff title) and ONE wording of its effect, the same as backend routes/buffs.RESOURCE_BUFFS.
export const resourceBuffI18n = {
  neuro_core: {
    description: { en: '+8% production for all businesses', ru: '+8% к производству всех бизнесов', es: '+8% producción de todos los negocios', zh: '所有业务产量 +8%', fr: '+8% de production pour toutes les entreprises', de: '+8% Produktion für alle Geschäfte', ja: '全ビジネスの生産量 +8%', ko: '모든 비즈니스 생산량 +8%', id: '+8% produksi semua bisnis' },
  },
  gold_bill: {
    description: { en: '−20% repair cost', ru: '−20% к стоимости ремонта', es: '−20% costo de reparación', zh: '维修成本 −20%', fr: '−20% sur le coût de réparation', de: '−20% Reparaturkosten', ja: '修理コスト −20%', ko: '수리 비용 −20%', id: '−20% biaya perbaikan' },
  },
  license_token: {
    description: { en: '−15% trading commission', ru: '−15% к торговой комиссии', es: '−15% comisión de trading', zh: '交易佣金 −15%', fr: '−15% de commission de trading', de: '−15% Handelsprovision', ja: '取引手数料 −15%', ko: '거래 수수료 −15%', id: '−15% komisi perdagangan' },
  },
  luck_chip: {
    description: { en: '+5% chance for ×2 production', ru: '+5% шанс ×2 производства', es: '+5% probabilidad de producción ×2', zh: '+5% 概率触发 ×2 生产', fr: '+5% de chance de production ×2', de: '+5% Chance auf ×2 Produktion', ja: '生産量×2のチャンス +5%', ko: '×2 생산 확률 +5%', id: '+5% peluang produksi ×2' },
  },
  war_protocol: {
    description: { en: '−25% building wear rate', ru: '−25% к скорости износа зданий', es: '−25% velocidad de desgaste', zh: '建筑磨损速度 −25%', fr: '−25% sur l\'usure des bâtiments', de: '−25% Verschleißrate', ja: '建物の摩耗速度 −25%', ko: '건물 마모 속도 −25%', id: '−25% laju keausan bangunan' },
  },
  bio_module: {
    description: { en: '−10% resource consumption', ru: '−10% к потреблению ресурсов', es: '−10% consumo de recursos', zh: '资源消耗 −10%', fr: '−10% de consommation de ressources', de: '−10% Ressourcenverbrauch', ja: 'リソース消費 −10%', ko: '자원 소비 −10%', id: '−10% konsumsi sumber daya' },
  },
  gateway_code: {
    description: { en: '−25% withdrawal fee', ru: '−25% к комиссии на вывод', es: '−25% comisión de retiro', zh: '提现手续费 −25%', fr: '−25% sur les frais de retrait', de: '−25% Auszahlungsgebühr', ja: '出金手数料 −25%', ko: '출금 수수료 −25%', id: '−25% biaya penarikan' },
  },
};

export const tResourceBuff = (id, field = 'name', lang = 'en') => {
  const base = String(id || '').replace(/_tutorial$/, '');
  if (field === 'name') return RESOURCE_NAMES[base]?.[lang] || RESOURCE_NAMES[base]?.en || '';
  return resourceBuffI18n[base]?.[field]?.[lang] || resourceBuffI18n[base]?.[field]?.en || '';
};

// Transaction operation types (id -> {label} per language)
export const transactionTypeI18n = {
  land_purchase: { en: 'Land purchase', ru: 'Покупка земли', es: 'Compra de terreno', zh: '土地购买', fr: 'Achat de terrain', de: 'Grundstückskauf', ja: '土地購入', ko: '토지 구매' },
  land_sale: { en: 'Land sale', ru: 'Продажа земли', es: 'Venta de terreno', zh: '土地出售', fr: 'Vente de terrain', de: 'Grundstücksverkauf', ja: '土地売却', ko: '토지 판매' },
  business_purchase: { en: 'Business purchase', ru: 'Покупка бизнеса', es: 'Compra de negocio', zh: '业务购买', fr: 'Achat d\'entreprise', de: 'Geschäftskauf', ja: 'ビジネス購入', ko: '비즈니스 구매' },
  business_sale: { en: 'Business sale', ru: 'Продажа бизнеса', es: 'Venta de negocio', zh: '业务出售', fr: 'Vente d\'entreprise', de: 'Geschäftsverkauf', ja: 'ビジネス売却', ko: '비즈니스 판매' },
  business_construction: { en: 'Business construction', ru: 'Постройка бизнеса', es: 'Construcción de negocio', zh: '业务建造', fr: 'Construction d\'entreprise', de: 'Geschäftsbau', ja: 'ビジネス建設', ko: '비즈니스 건설' },
  business_upgrade: { en: 'Business upgrade', ru: 'Улучшение бизнеса', es: 'Mejora de negocio', zh: '业务升级', fr: 'Amélioration d\'entreprise', de: 'Geschäfts-Upgrade', ja: 'ビジネスアップグレード', ko: '비즈니스 업그레이드' },
  business_repair: { en: 'Business repair', ru: 'Ремонт бизнеса', es: 'Reparación de negocio', zh: '业务维修', fr: 'Réparation d\'entreprise', de: 'Geschäftsreparatur', ja: 'ビジネス修理', ko: '비즈니스 수리' },
  resource_buy: { en: 'Resource purchase', ru: 'Покупка ресурсов', es: 'Compra de recursos', zh: '资源购买', fr: 'Achat de ressources', de: 'Ressourcenkauf', ja: 'リソース購入', ko: '자원 구매' },
  resource_purchase: { en: 'Resource purchase', ru: 'Покупка ресурсов', es: 'Compra de recursos', zh: '资源购买', fr: 'Achat de ressources', de: 'Ressourcenkauf', ja: 'リソース購入', ko: '자원 구매' },
  resource_sell: { en: 'Resource sale', ru: 'Продажа ресурсов', es: 'Venta de recursos', zh: '资源出售', fr: 'Vente de ressources', de: 'Ressourcenverkauf', ja: 'リソース売却', ko: '자원 판매' },
  resource_sale: { en: 'Resource sale', ru: 'Продажа ресурсов', es: 'Venta de recursos', zh: '资源出售', fr: 'Vente de ressources', de: 'Ressourcenverkauf', ja: 'リソース売却', ko: '자원 판매' },
  referral_income: { en: 'Referral income', ru: 'Реферальный доход', es: 'Ingresos por referidos', zh: '推荐收入', fr: 'Revenu de parrainage', de: 'Empfehlungseinnahmen', ja: 'リファラル収入', ko: '추천 수익' },
  contract_payment_in: { en: 'Resource sale', ru: 'Продажа ресурсов', es: 'Venta de recursos', zh: '资源出售', fr: 'Vente de ressources', de: 'Ressourcenverkauf', ja: 'リソース売却', ko: '자원 판매' },
  contract_payment_out: { en: 'Resource purchase', ru: 'Покупка ресурсов', es: 'Compra de recursos', zh: '资源购买', fr: 'Achat de ressources', de: 'Ressourcenkauf', ja: 'リソース購入', ko: '자원 구매' },
  deposit: { en: 'Deposit', ru: 'Депозит', es: 'Depósito', zh: '存款', fr: 'Dépôt', de: 'Einzahlung', ja: '入金', ko: '입금' },
  withdrawal: { en: 'Withdrawal', ru: 'Вывод', es: 'Retiro', zh: '提现', fr: 'Retrait', de: 'Auszahlung', ja: '出金', ko: '출금' },
  instant_withdrawal: { en: 'Instant withdrawal', ru: 'Мгновенный вывод', es: 'Retiro instantáneo', zh: '即时提现', fr: 'Retrait instantané', de: 'Sofortauszahlung', ja: '即時出金', ko: '즉시 출금' },
  withdraw: { en: 'Withdrawal', ru: 'Вывод', es: 'Retiro', zh: '提现', fr: 'Retrait', de: 'Auszahlung', ja: '出金', ko: '출금' },
  transfer: { en: 'Transfer', ru: 'Перевод', es: 'Transferencia', zh: '转账', fr: 'Transfert', de: 'Überweisung', ja: '送金', ko: '송금' },
  loan_taken: { en: 'Loan taken', ru: 'Получен кредит', es: 'Préstamo tomado', zh: '贷款获得', fr: 'Prêt obtenu', de: 'Kredit aufgenommen', ja: 'ローン取得', ko: '대출 수령' },
  credit_taken: { en: 'Loan taken', ru: 'Получение кредита', es: 'Préstamo tomado', zh: '贷款获得', fr: 'Prêt obtenu', de: 'Kredit aufgenommen', ja: 'ローン取得', ko: '대출 수령' },
  loan_repayment: { en: 'Loan repayment', ru: 'Погашение кредита', es: 'Pago de préstamo', zh: '贷款还款', fr: 'Remboursement de prêt', de: 'Kreditrückzahlung', ja: 'ローン返済', ko: '대출 상환' },
  credit_payment: { en: 'Loan repayment', ru: 'Погашение кредита', es: 'Pago de préstamo', zh: '贷款还款', fr: 'Remboursement de prêt', de: 'Kreditrückzahlung', ja: 'ローン返済', ko: '대출 상환' },
  income: { en: 'Income', ru: 'Доход', es: 'Ingreso', zh: '收入', fr: 'Revenu', de: 'Einkommen', ja: '収入', ko: '수입' },
  tax: { en: 'Tax', ru: 'Налог', es: 'Impuesto', zh: '税款', fr: 'Taxe', de: 'Steuer', ja: '税', ko: '세금' },
  reward: { en: 'Reward', ru: 'Награда', es: 'Recompensa', zh: '奖励', fr: 'Récompense', de: 'Belohnung', ja: '報酬', ko: '보상' },
  fee: { en: 'Fee', ru: 'Комиссия', es: 'Comisión', zh: '手续费', fr: 'Frais', de: 'Gebühr', ja: '手数料', ko: '수수료' },
  contract_payment: { en: 'Contract payment', ru: 'Оплата по контракту', es: 'Pago de contrato', zh: '合同支付', fr: 'Paiement de contrat', de: 'Vertragszahlung', ja: '契約支払い', ko: '계약 지급' },
  contract_payout: { en: 'Contract payout', ru: 'Выплата по контракту', es: 'Pago del contrato', zh: '合同结算', fr: 'Versement du contrat', de: 'Vertragsauszahlung', ja: '契約支払額', ko: '계약 지급금' },
  bank_credit: { en: 'Bank credit', ru: 'Банковский кредит', es: 'Crédito bancario', zh: '银行信贷', fr: 'Crédit bancaire', de: 'Bankkredit', ja: '銀行融資', ko: '은행 대출' },
  patron_bonus: { en: 'Patron bonus', ru: 'Бонус патрона', es: 'Bono del patrón', zh: '赞助者奖金', fr: 'Bonus du patron', de: 'Patron-Bonus', ja: 'パトロンボーナス', ko: '후원자 보너스' },
  alliance_payout: { en: 'Alliance payout', ru: 'Выплата из казны альянса', es: 'Pago de la alianza', zh: '联盟金库发放', fr: 'Versement de l\'alliance', de: 'Allianz-Auszahlung', ja: '同盟金庫からの支給', ko: '동맹 금고 지급', id: 'Pembayaran aliansi' },
  alliance_create: { en: 'Alliance created', ru: 'Создание альянса', es: 'Creación de alianza', zh: '创建联盟', fr: 'Création d\'alliance', de: 'Allianz gegründet', ja: '同盟の作成', ko: '동맹 생성', id: 'Pembuatan aliansi' },
  alliance_deposit: { en: 'Alliance treasury deposit', ru: 'Взнос в казну альянса', es: 'Aporte al tesoro de la alianza', zh: '存入联盟金库', fr: 'Versement au trésor de l\'alliance', de: 'Einzahlung in die Allianzkasse', ja: '同盟金庫への入金', ko: '동맹 금고 입금', id: 'Setoran ke kas aliansi' },
  alliance_disband: { en: 'Share of a disbanded alliance', ru: 'Доля казны распущенного альянса', es: 'Parte de una alianza disuelta', zh: '解散联盟的金库份额', fr: 'Part d\'une alliance dissoute', de: 'Anteil einer aufgelösten Allianz', ja: '解散した同盟の分配金', ko: '해산된 동맹의 금고 분배', id: 'Bagian kas aliansi yang dibubarkan' },
  unknown: { en: 'Operation', ru: 'Операция', es: 'Operación', zh: '操作', fr: 'Opération', de: 'Operation', ja: '操作', ko: '작업' },
  patron_fee: { en: 'Patron fee', ru: 'Плата покровителю', es: 'Pago al patrocinador', zh: '赞助费', fr: 'Frais du patron', de: 'Patron-Gebühr', ja: 'パトロン料', ko: '후원자 수수료' },
  repair: { en: 'Repair', ru: 'Ремонт', es: 'Reparación', zh: '维修', fr: 'Réparation', de: 'Reparatur', ja: '修理', ko: '수리' },
  lot_edit: { en: 'Lot edited', ru: 'Лот изменён', es: 'Lote modificado', zh: '商品已修改', fr: 'Lot modifié', de: 'Los geändert', ja: '出品を変更', ko: '판매 물품 수정', id: 'Lot diubah' },
  zero_lease_bonus_clawback: { en: 'Free business bonus taken back', ru: 'Списание бонуса бесплатного бизнеса', es: 'Bonificación del negocio gratuito retirada', zh: '免费企业奖励收回', fr: 'Bonus de l\'entreprise gratuite retiré', de: 'Bonus des Gratis-Unternehmens eingezogen', ja: '無料ビジネスのボーナス回収', ko: '무료 사업 보너스 회수', id: 'Bonus bisnis gratis ditarik' },
  business_seized: { en: 'Business seizure', ru: 'Конфискация бизнеса', es: 'Confiscación de negocio', zh: '业务没收', fr: 'Saisie d\'entreprise', de: 'Geschäftsbeschlagnahme', ja: 'ビジネス差押え', ko: '비즈니스 압수' },
  promo_activation: { en: 'Promo activation', ru: 'Активация промокода', es: 'Activación de promoción', zh: '促销激活', fr: 'Activation promo', de: 'Promo-Aktivierung', ja: 'プロモ有効化', ko: '프로모 활성화' },
  business_build: { en: 'Business construction', ru: 'Строительство бизнеса', es: 'Construcción de negocio', zh: '业务建造', fr: 'Construction d\'entreprise', de: 'Geschäftsbau', ja: 'ビジネス建設', ko: '비즈니스 건설' },
  plot_purchase: { en: 'Plot purchase', ru: 'Покупка участка', es: 'Compra de parcela', zh: '地块购买', fr: 'Achat de parcelle', de: 'Grundstückskauf', ja: '区画購入', ko: '부지 구매' },
  land_sale_listing: { en: 'Land listing', ru: 'Выставление земли на продажу', es: 'Publicación de terreno', zh: '土地上架', fr: 'Annonce de terrain', de: 'Grundstück inseriert', ja: '土地出品', ko: '토지 등록' },
  warehouse_purchase: { en: 'Warehouse purchase', ru: 'Покупка склада', es: 'Compra de almacén', zh: '仓库购买', fr: 'Achat d\'entrepôt', de: 'Lagerkauf', ja: '倉庫購入', ko: '창고 구매' },
  warehouse_upgrade: { en: 'Warehouse upgrade', ru: 'Улучшение склада', es: 'Mejora de almacén', zh: '仓库升级', fr: 'Amélioration d\'entrepôt', de: 'Lager-Upgrade', ja: '倉庫アップグレード', ko: '창고 업그레이드' },
  referral_bonus: { en: 'Referral bonus', ru: 'Реферальный бонус', es: 'Bono de referido', zh: '推荐奖金', fr: 'Bonus de parrainage', de: 'Empfehlungsbonus', ja: '紹介ボーナス', ko: '추천 보너스' },
  income_collection: { en: 'Income collection', ru: 'Сбор дохода', es: 'Recolección de ingresos', zh: '收入收取', fr: 'Collecte de revenus', de: 'Einkommenseinzug', ja: '収入回収', ko: '수입 수집' },
  trade: { en: 'Trade', ru: 'Торговля', es: 'Comercio', zh: '交易', fr: 'Commerce', de: 'Handel', ja: '取引', ko: '거래' },
  task_reward: { en: 'Task reward', ru: 'Награда за задание', es: 'Recompensa por tarea', zh: '任务奖励', fr: 'Récompense de tâche', de: 'Aufgabenbelohnung', ja: 'タスク報酬', ko: '작업 보상' },
  arcade_record_buy: { en: 'Game record rated', ru: 'Рекорд в игре засчитан', es: 'Récord del juego contado en el ranking semanal', zh: '游戏纪录计入周排行', fr: 'Record de jeu compté au classement de la semaine', de: 'Spielrekord in der Wochenwertung gewertet', ja: 'ゲーム記録を週間ランキングに記録', ko: '게임 기록을 주간 순위에 반영' },
  booster_swap: { en: 'Booster exchanged for $CITY', ru: 'Обмен усилителя на $CITY', es: 'Potenciador canjeado por $CITY', zh: '增益道具兑换为 $CITY', fr: 'Boost échangé contre des $CITY', de: 'Booster gegen $CITY getauscht', ja: 'ブースターを $CITY に交換', ko: '부스터를 $CITY로 교환' },
  blackout_reward: { en: 'Blackout: district lit', ru: 'Блэкаут: район зажжён', es: 'Apagón: distrito encendido', zh: '停电：区域点亮', fr: 'Black-out : quartier rallumé', de: 'Blackout: Bezirk erleuchtet', ja: '停電：地区点灯', ko: '정전: 구역 점등', id: 'Pemadaman: distrik menyala' },
  blackout_refund: { en: 'Blackout: refund', ru: 'Блэкаут: возврат', es: 'Apagón: reembolso', zh: '停电：退还', fr: 'Black-out : remboursement', de: 'Blackout: Rückerstattung', ja: '停電：返却', ko: '정전: 환불', id: 'Pemadaman: pengembalian' },
  delivery_speedup: { en: 'Delivery speed-up', ru: 'Ускорение доставки', es: 'Aceleración de entrega', zh: '加速送货', fr: 'Accélération de livraison', de: 'Lieferbeschleunigung', ja: '配送の加速', ko: '배송 가속', id: 'Percepat pengiriman' },
  oligarch_deal: { en: 'Deal with an oligarch', ru: 'Сделка с олигархом', es: 'Trato con un oligarca', zh: '与寡头交易', fr: 'Affaire avec un oligarque', de: 'Deal mit einem Oligarchen', ja: 'オリガルヒとの取引', ko: '올리가르히와 거래', id: 'Transaksi dengan oligark' },
};

// Transaction statuses (raw status key -> localized label)
export const transactionStatusI18n = {
  pending: { en: 'Pending', ru: 'В ожидании', es: 'Pendiente', zh: '等待中', fr: 'En attente', de: 'Ausstehend', ja: '保留中', ko: '대기 중' },
  processing: { en: 'Processing', ru: 'Обрабатывается', es: 'Procesando', zh: '处理中', fr: 'En traitement', de: 'In Bearbeitung', ja: '処理中', ko: '처리 중' },
  completed: { en: 'Completed', ru: 'Выполнено', es: 'Completado', zh: '已完成', fr: 'Terminé', de: 'Abgeschlossen', ja: '完了', ko: '완료' },
  approved: { en: 'Approved', ru: 'Одобрено', es: 'Aprobado', zh: '已批准', fr: 'Approuvé', de: 'Genehmigt', ja: '承認', ko: '승인됨' },
  failed: { en: 'Failed', ru: 'Ошибка', es: 'Error', zh: '失败', fr: 'Échoué', de: 'Fehler', ja: '失敗', ko: '실패' },
  rejected: { en: 'Rejected', ru: 'Отклонено', es: 'Rechazado', zh: '已拒绝', fr: 'Rejeté', de: 'Abgelehnt', ja: '却下', ko: '거절됨' },
};

export const tTransactionStatus = (status, lang = 'en') => {
  if (!status) return '';
  return transactionStatusI18n[status]?.[lang] || transactionStatusI18n[status]?.en || status;
};

// transaction types added later (City Pass, quests, rentals) — every language of the project
Object.assign(transactionTypeI18n, {
  founder_payout: { en: 'Founder Pass payout from the administration', ru: 'Выплата Founder Pass от администрации', es: 'Pago de Founder Pass de la administración', zh: '管理方发放的 Founder Pass 收益', fr: 'Versement Founder Pass de l’administration', de: 'Founder-Pass-Auszahlung der Administration', ja: '運営からの Founder Pass 支払い', ko: '운영진의 Founder Pass 지급', id: 'Pembayaran Founder Pass dari administrasi' },
  founder_pass_purchase: { en: 'Founder Pass purchase', ru: 'Покупка Founder Pass', es: 'Compra de Founder Pass', zh: '购买 Founder Pass', fr: 'Achat du Founder Pass', de: 'Founder-Pass-Kauf', ja: 'Founder Pass の購入', ko: 'Founder Pass 구매', id: 'Pembelian Founder Pass' },
  founder_pass_bonus: { en: 'Founder Pass bonus', ru: 'Founder Pass: бонус', es: 'Bono de Founder Pass', zh: 'Founder Pass 奖励', fr: 'Bonus Founder Pass', de: 'Founder-Pass-Bonus', ja: 'Founder Pass ボーナス', ko: 'Founder Pass 보너스', id: 'Bonus Founder Pass' },
  minigame_prize: { en: 'Mini-game prize', ru: 'Приз мини-игры', es: 'Premio del minijuego', zh: '小游戏奖品', fr: 'Prix du mini-jeu', de: 'Minispiel-Preis', ja: 'ミニゲームの賞品', ko: '미니게임 상품', id: 'Hadiah mini-game' },
  container_open: { en: 'Chest opened', ru: 'Открыт сундук', es: 'Cofre abierto', zh: '已打开宝箱', fr: 'Coffre ouvert', de: 'Truhe geöffnet', ja: '宝箱を開けた', ko: '상자 개봉', id: 'Peti dibuka' },
  league_reward: { en: 'League reward', ru: 'Награда лиги', es: 'Recompensa de liga', zh: '联赛奖励', fr: 'Récompense de ligue', de: 'Ligabelohnung', ja: 'リーグ報酬', ko: '리그 보상', id: 'Hadiah liga' },
  quest_reward: { en: 'Quest reward', ru: 'Награда за задание', es: 'Recompensa de misión', zh: '任务奖励', fr: 'Récompense de quête', de: 'Questbelohnung', ja: 'クエスト報酬', ko: '퀘스트 보상', id: 'Hadiah misi' },
  city_pass_premium: { en: 'City Pass: premium', ru: 'City Pass: премиум', es: 'City Pass: premium', zh: 'City Pass：高级版', fr: 'City Pass : premium', de: 'City Pass: Premium', ja: 'City Pass：プレミアム', ko: 'City Pass: 프리미엄', id: 'City Pass: premium' },
  rental_freeze: { en: 'Rent: frozen', ru: 'Аренда: заморозка', es: 'Alquiler: congelado', zh: '租赁：冻结', fr: 'Location : bloqué', de: 'Miete: eingefroren', ja: 'レンタル：凍結', ko: '임대: 동결', id: 'Sewa: dibekukan' },
  rental_unfreeze: { en: 'Rent: unfrozen', ru: 'Аренда: разморозка', es: 'Alquiler: descongelado', zh: '租赁：解冻', fr: 'Location : débloqué', de: 'Miete: freigegeben', ja: 'レンタル：凍結解除', ko: '임대: 동결 해제', id: 'Sewa: dicairkan' },
  rental_payout: { en: 'Rent income', ru: 'Доход от аренды', es: 'Ingreso por alquiler', zh: '租金收入', fr: 'Revenu locatif', de: 'Mieteinnahme', ja: '賃料収入', ko: '임대 수입', id: 'Pendapatan sewa' },
  rental_deposit_to_owner: { en: 'Rent deposit received', ru: 'Залог за аренду', es: 'Depósito de alquiler', zh: '租赁押金', fr: 'Dépôt de location', de: 'Mietkaution', ja: 'レンタル保証金', ko: '임대 보증금', id: 'Deposit sewa' },
  // English for the types that showed a raw key; the other languages come from the server (LibreTranslate, ru → lang)
  bank_fee_income: { en: 'Bank income: withdrawal fee', ru: 'Доход банка: комиссия за вывод' },
  build_business: { en: 'Business construction', ru: 'Строительство бизнеса' },
  demolish_business: { en: 'Business demolished', ru: 'Снос бизнеса' },
  purchase_plot: { en: 'Plot purchase', ru: 'Покупка участка' },
  resale_plot: { en: 'Plot resale', ru: 'Перепродажа участка' },
  comeback_bonus: { en: 'Welcome-back bonus', ru: 'Бонус за возвращение' },
  offer_reward: { en: 'Ad task reward', ru: 'Награда за рекламное задание' },
  task_reward_funds: { en: 'Quest: bonus funds', ru: 'Задание: бонусные средства' },
  referral_activation_bonus: { en: 'Active referral bonus', ru: 'Бонус за активного реферала' },
  supply_payment_out: { en: 'Freight route payment (archive)', ru: 'Оплата грузового маршрута (архив)' },
  supply_payment_in: { en: 'Freight route income (archive)', ru: 'Доход с грузового маршрута (архив)' },
});

export const tTransactionType = (type, lang = 'en') => {
  if (!type) return transactionTypeI18n.unknown[lang] || transactionTypeI18n.unknown.en;
  return transactionTypeI18n[type]?.[lang] || transactionTypeI18n[type]?.en || type;
};

// NOTE: For per-language resource names use `getResourceName(code, lang)` from
// `lib/resourceConfig.js` (canonical) or the `useResourceName()` hook.

// Indonesian (id) for business names and transaction types that only had 8 languages
const _ID_BUSINESS = {
  helios: 'Stasiun Surya', nano_dc: 'Pusat Data', quartz_mine: 'Tambang Kuarsa', signal_tower: 'Menara Sinyal',
  hydro_cooling: 'Pendingin Hidro', cold_storage: 'Gudang Pendingin', bio_farm: 'Bio Farm', scrap_yard: 'Tempat Rongsokan',
  solar_farm: 'Ladang Surya', data_pipeline: 'Jalur Data', data_node: 'Node Data', cooling_tower: 'Menara Pendingin',
  scrapyard: 'Tempat Rongsokan', chips_factory: 'Pabrik Chip', chip_factory: 'Pabrik Chip', nft_studio: 'Studio NFT',
  ai_lab: 'Lab AI', logistics_hub: 'Pusat Logistik', logistics: 'Logistik', cyber_cafe: 'Kafe Siber',
  repair_shop: 'Bengkel Perbaikan', repair_zone: 'Zona Perbaikan', vr_club: 'Klub VR', validator: 'Validator',
  gram_bank: 'Gram Bank', dex: 'DEX', casino: 'Kasino', arena: 'Arena', incubator: 'Inkubator', bridge: 'Jembatan',
};
Object.entries(_ID_BUSINESS).forEach(([k, v]) => { if (businessI18n[k] && !businessI18n[k].id) businessI18n[k].id = v; });
const _ID_TX = {
  land_purchase: 'Pembelian lahan', land_sale: 'Penjualan lahan', business_purchase: 'Pembelian bisnis', business_sale: 'Penjualan bisnis',
  business_construction: 'Pembangunan bisnis', business_upgrade: 'Peningkatan bisnis', business_repair: 'Perbaikan bisnis',
  resource_buy: 'Pembelian sumber daya', resource_purchase: 'Pembelian sumber daya', resource_sell: 'Penjualan sumber daya',
  resource_sale: 'Penjualan sumber daya', referral_income: 'Pendapatan referal', contract_payment_in: 'Penjualan sumber daya',
  contract_payment_out: 'Pembelian sumber daya', deposit: 'Setoran', withdrawal: 'Penarikan', instant_withdrawal: 'Penarikan instan',
  withdraw: 'Penarikan', transfer: 'Transfer', loan_taken: 'Pinjaman diterima', credit_taken: 'Pinjaman diterima',
  loan_repayment: 'Pelunasan pinjaman', credit_payment: 'Pelunasan pinjaman', income: 'Pendapatan', tax: 'Pajak', reward: 'Hadiah',
  fee: 'Biaya', contract_payment: 'Pembayaran kontrak', contract_payout: 'Pembayaran dari kontrak', bank_credit: 'Kredit bank',
  patron_bonus: 'Bonus patron', unknown: 'Operasi', patron_fee: 'Biaya patron', repair: 'Perbaikan', business_seized: 'Penyitaan bisnis',
  promo_activation: 'Aktivasi kode promo', business_build: 'Pembangunan bisnis', plot_purchase: 'Pembelian petak',
  land_sale_listing: 'Lahan dipasang untuk dijual', warehouse_purchase: 'Pembelian gudang', warehouse_upgrade: 'Peningkatan gudang',
  referral_bonus: 'Bonus referal', income_collection: 'Pengumpulan pendapatan', trade: 'Perdagangan', task_reward: 'Hadiah tugas', booster_swap: 'Booster ditukar $CITY', arcade_record_buy: 'Rekor game masuk peringkat mingguan',
};
Object.entries(_ID_TX).forEach(([k, v]) => { if (transactionTypeI18n[k] && !transactionTypeI18n[k].id) transactionTypeI18n[k].id = v; });
