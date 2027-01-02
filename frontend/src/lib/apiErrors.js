/**
 * Centralised helpers for normalising backend API error payloads
 * into safe, human-readable strings.
 *
 * Why this exists:
 *   FastAPI + Pydantic v2 returns 422 validation errors as
 *   `detail: Array<{ type, loc, msg, input, ctx, url }>`. Passing that
 *   array straight into a React child (e.g. `toast.error(data.detail)`)
 *   crashes the app with:
 *     "Objects are not valid as a React child"
 *
 * Always run server error payloads through `formatErrorDetail` before
 * passing them to UI components / toasts.
 */

// Локализованные сообщения для структурированных кодов ошибок бэкенда.
const INSUFFICIENT_FUNDS_I18N = {
  en: 'Insufficient funds: need {need} $CITY, available {have} $CITY (bonus + main balance)',
  ru: 'Недостаточно средств: нужно {need} $CITY, доступно {have} $CITY (бонусный + основной баланс)',
  es: 'Fondos insuficientes: se necesitan {need} $CITY, disponibles {have} $CITY (bono + saldo principal)',
  zh: '余额不足：需要 {need} $CITY，可用 {have} $CITY（奖励 + 主余额）',
  fr: 'Fonds insuffisants : {need} $CITY requis, {have} $CITY disponibles (bonus + solde principal)',
  de: 'Unzureichendes Guthaben: {need} $CITY benötigt, {have} $CITY verfügbar (Bonus + Hauptguthaben)',
  ja: '残高不足：必要 {need} $CITY、利用可能 {have} $CITY（ボーナス + メイン残高）',
  ko: '잔액 부족: 필요 {need} $CITY, 사용 가능 {have} $CITY (보너스 + 기본 잔액)',
  id: 'Saldo tidak cukup: butuh {need} $CITY, tersedia {have} $CITY (bonus + saldo utama)',
};

// Error codes the server sends without a text ({ code }): what the player reads instead.
const CODE_I18N = {
  zero_trial_unavailable: {
    ru: 'Бесплатная аренда недоступна: её дают один раз на аккаунт и только пока у вас нет своего бизнеса. Этот участок можно купить по обычной цене.',
    en: 'The free lease is not available: it is given once per account and only while you have no business of your own. You can buy this plot at the normal price.',
    es: 'El alquiler gratuito no está disponible: se da una vez por cuenta y solo mientras no tengas un negocio propio. Puedes comprar esta parcela al precio normal.',
    zh: '免费租赁不可用：每个账户只能领取一次，且仅在您没有自己的企业时可用。您可以按正常价格购买此地块。',
    fr: "La location gratuite n'est pas disponible : elle est accordée une fois par compte et seulement tant que vous n'avez pas d'entreprise. Vous pouvez acheter ce terrain au prix normal.",
    de: 'Die kostenlose Miete ist nicht verfügbar: Sie gibt es einmal pro Konto und nur, solange du kein eigenes Unternehmen hast. Du kannst dieses Grundstück zum normalen Preis kaufen.',
    ja: '無料レンタルは利用できません：アカウントごとに1回、自分のビジネスを持っていない間だけ利用できます。この区画は通常価格で購入できます。',
    ko: '무료 임대를 이용할 수 없습니다: 계정당 한 번, 본인 사업체가 없을 때만 제공됩니다. 이 부지는 일반 가격으로 구매할 수 있습니다.',
    id: 'Sewa gratis tidak tersedia: diberikan sekali per akun dan hanya selama Anda belum memiliki bisnis sendiri. Anda dapat membeli lahan ini dengan harga normal.',
  },
  paid_purchase_confirmation_required: {
    ru: 'Обновите страницу и подтвердите покупку по обычной цене.',
    en: 'Refresh the page and confirm the purchase at the normal price.',
    es: 'Actualiza la página y confirma la compra al precio normal.',
    zh: '请刷新页面并以正常价格确认购买。',
    fr: "Actualisez la page et confirmez l'achat au prix normal.",
    de: 'Lade die Seite neu und bestätige den Kauf zum normalen Preis.',
    ja: 'ページを更新し、通常価格での購入を確認してください。',
    ko: '페이지를 새로고침하고 일반 가격으로 구매를 확인하세요.',
    id: 'Muat ulang halaman dan konfirmasi pembelian dengan harga normal.',
  },
  plot_already_owned: {
    ru: 'Этот участок уже занят другим игроком.',
    en: 'This plot is already taken by another player.',
    es: 'Esta parcela ya pertenece a otro jugador.',
    zh: '该地块已被其他玩家占用。',
    fr: 'Ce terrain appartient déjà à un autre joueur.',
    de: 'Dieses Grundstück gehört bereits einem anderen Spieler.',
    ja: 'この区画はすでに他のプレイヤーが所有しています。',
    ko: '이 부지는 이미 다른 플레이어가 소유하고 있습니다.',
    id: 'Lahan ini sudah dimiliki pemain lain.',
  },
  overloaded: {
    ru: 'Сейчас очень много игроков. Действие не выполнено, ничего не списано — повторите через несколько секунд.',
    en: 'The city is very busy right now. Nothing was done and nothing was charged — try again in a few seconds.',
    es: 'Hay muchísimos jugadores ahora mismo. No se hizo ni se cobró nada: inténtalo de nuevo en unos segundos.',
    zh: '当前玩家过多。操作未执行，也未扣款——请几秒后重试。',
    fr: "Il y a énormément de joueurs en ce moment. Rien n'a été fait ni débité : réessayez dans quelques secondes.",
    de: 'Gerade sind sehr viele Spieler da. Nichts wurde ausgeführt oder abgebucht – versuche es in ein paar Sekunden erneut.',
    ja: '現在アクセスが集中しています。操作は実行されず、引き落としもありません。数秒後にもう一度お試しください。',
    ko: '지금 플레이어가 매우 많습니다. 작업은 실행되지 않았고 차감도 없습니다. 몇 초 후 다시 시도하세요.',
    id: 'Kota sedang sangat ramai. Tidak ada yang dijalankan atau dipotong — coba lagi beberapa detik lagi.',
  },
  zero_trial_grant_failed: {
    ru: 'Не удалось выдать стартовый набор ресурсов. Попробуйте ещё раз.',
    en: 'Could not hand out the starter kit of resources. Please try again.',
    es: 'No se pudo entregar el kit inicial de recursos. Inténtalo de nuevo.',
    zh: '无法发放初始资源包，请重试。',
    fr: "Impossible de remettre le kit de ressources de départ. Réessayez.",
    de: 'Das Startpaket an Ressourcen konnte nicht ausgegeben werden. Bitte versuche es erneut.',
    ja: 'スターター資源セットを付与できませんでした。もう一度お試しください。',
    ko: '시작 자원 세트를 지급하지 못했습니다. 다시 시도하세요.',
    id: 'Paket sumber daya awal gagal diberikan. Silakan coba lagi.',
  },
  invalid_purchase_mode: {
    ru: 'Не удалось определить способ покупки. Обновите страницу.',
    en: 'Could not tell how to make this purchase. Refresh the page.',
    es: 'No se pudo determinar el modo de compra. Actualiza la página.',
    zh: '无法确定购买方式，请刷新页面。',
    fr: "Impossible de déterminer le mode d'achat. Actualisez la page.",
    de: 'Die Kaufart konnte nicht bestimmt werden. Lade die Seite neu.',
    ja: '購入方法を判別できませんでした。ページを更新してください。',
    ko: '구매 방식을 확인할 수 없습니다. 페이지를 새로고침하세요.',
    id: 'Cara pembelian tidak dapat ditentukan. Muat ulang halaman.',
  },
};
// any other code without a text: never shown as raw JSON
const UNKNOWN_CODE_I18N = {
  ru: 'Не удалось выполнить действие (код: {code}).', en: 'The action could not be completed (code: {code}).',
  es: 'No se pudo completar la acción (código: {code}).', zh: '无法完成操作（代码：{code}）。',
  fr: "L'action n'a pas pu être effectuée (code : {code}).", de: 'Die Aktion konnte nicht ausgeführt werden (Code: {code}).',
  ja: '操作を完了できませんでした（コード：{code}）。', ko: '작업을 완료하지 못했습니다 (코드: {code}).',
  id: 'Tindakan tidak dapat diselesaikan (kode: {code}).',
};

function currentLang() {
  try { return localStorage.getItem('ton_city_lang') || 'en'; } catch { return 'en'; }
}

export function formatErrorDetail(detail) {
  if (detail === null || detail === undefined) return '';
  if (typeof detail === 'string') return detail;

  if (typeof detail === 'object' && !Array.isArray(detail) && detail.code === 'insufficient_funds') {
    const tpl = INSUFFICIENT_FUNDS_I18N[currentLang()] || INSUFFICIENT_FUNDS_I18N.en;
    return tpl.replace('{need}', detail.need_city).replace('{have}', detail.have_city);
  }

  if (Array.isArray(detail)) {
    return detail
      .map((entry) => {
        if (typeof entry === 'string') return entry;
        if (entry && typeof entry === 'object') {
          const field = Array.isArray(entry.loc)
            ? entry.loc.filter((p) => p !== 'body').join('.')
            : '';
          const msg = entry.msg || entry.message || entry.type || JSON.stringify(entry);
          return field ? `${field}: ${msg}` : String(msg);
        }
        return String(entry);
      })
      .join('; ');
  }

  if (typeof detail === 'object') {
    if (detail.msg || detail.message) return detail.msg || detail.message;
    if (typeof detail.code === 'string') {
      const lang = currentLang(), known = CODE_I18N[detail.code];
      if (known) return known[lang] || known.en;
      return (UNKNOWN_CODE_I18N[lang] || UNKNOWN_CODE_I18N.en).replace('{code}', detail.code);
    }
    return JSON.stringify(detail);
  }

  return String(detail);
}

/**
 * Extract a friendly error message from a variety of common shapes:
 *   - axios error: `err.response.data.detail`
 *   - fetch result: `{ detail, message }`
 *   - thrown `Error`: `err.message`
 *   - plain string
 */
export function getApiErrorMessage(err, fallback = '') {
  if (!err) return fallback;
  if (typeof err === 'string') return err;
  if (err?.response?.data?.detail !== undefined) {
    return formatErrorDetail(err.response.data.detail) || fallback;
  }
  if (err?.response?.data?.message) return String(err.response.data.message);
  if (err?.detail !== undefined) return formatErrorDetail(err.detail) || fallback;
  if (err?.message) return String(err.message);
  return fallback;
}
