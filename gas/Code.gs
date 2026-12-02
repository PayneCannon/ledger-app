/**
 * 個人本地記帳系統 — Google Apps Script 免費暫存信箱 (Scheme B)
 *
 * 安全設計原則：
 * 1. Webhook 來源驗證：doPost 入口以固定時間比對網址秘密參數 ?hook=WEBHOOK_SECRET，阻擋偽造請求。
 * 2. 雙重身分白名單：嚴格比對 ALLOWED_USER_ID，陌生人傳訊一律靜默丟棄。
 * 3. 本機同步密鑰不走 URL：ping / pull / ack 一律透過 POST JSON body 傳送 token，避免密鑰留在查詢字串紀錄中。
 * 4. 發票照片絕不存 Google Drive：僅暫存 Telegram 提供的 file_id 字串，開機後由本機直接向 Telegram 抓圖離線解碼。
 * 5. 開機拉取即清空：本機確認入帳後立即呼叫 ack 刪除暫存列，雲端不留存任何長期財務資料。
 * 6. 防重送鎖 (update_id Cache)：避免 Telegram Webhook 重試時重複回覆或重複記帳。
 */

const SHEET_NAME = 'Inbox';

function getProps_() {
  const props = PropertiesService.getScriptProperties();
  return {
    botToken: (props.getProperty('BOT_TOKEN') || '').trim(),
    allowedUserId: (props.getProperty('ALLOWED_USER_ID') || '').trim(),
    syncSecret: (props.getProperty('SYNC_SECRET') || '').trim(),
    webhookSecret: (props.getProperty('WEBHOOK_SECRET') || '').trim(),
  };
}

function safeEqual_(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  if (a.length === 0 || b.length === 0) return false;
  const len = Math.max(a.length, b.length);
  let diff = a.length ^ b.length;
  for (let i = 0; i < len; i++) {
    const ca = i < a.length ? a.charCodeAt(i) : 0;
    const cb = i < b.length ? b.charCodeAt(i) : 0;
    diff |= ca ^ cb;
  }
  return diff === 0;
}

function getInboxSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
    sheet.appendRow(['row_id', 'received_at', 'user_id', 'kind', 'text', 'file_id', 'callback_id']);
  }
  return sheet;
}

function jsonOut_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function tgOk_() {
  return HtmlService.createHtmlOutput('OK');
}

function isDuplicateUpdate_(updateId) {
  if (updateId === undefined || updateId === null) return false;
  const cache = CacheService.getScriptCache();
  const key = 'tg_upd_' + String(updateId);
  if (cache.get(key)) {
    return true;
  }
  cache.put(key, '1', 21600); // 6 hours
  return false;
}

function sendTelegram_(botToken, chatId, text) {
  if (!botToken || !chatId) return;
  try {
    UrlFetchApp.fetch('https://api.telegram.org/bot' + botToken + '/sendMessage', {
      method: 'post',
      contentType: 'application/json',
      payload: JSON.stringify({
        chat_id: chatId,
        text: text,
      }),
      muteHttpExceptions: true,
    });
  } catch (err) {
    // ignore transient reply errors so webhook still returns OK
  }
}

function answerCallback_(botToken, callbackId, text) {
  if (!botToken || !callbackId) return;
  try {
    UrlFetchApp.fetch('https://api.telegram.org/bot' + botToken + '/answerCallbackQuery', {
      method: 'post',
      contentType: 'application/json',
      payload: JSON.stringify({
        callback_query_id: callbackId,
        text: text,
      }),
      muteHttpExceptions: true,
    });
  } catch (err) {
    // ignore
  }
}

/**
 * 停用 GET 查詢字串傳送密鑰，所有本機同步操作皆改用 POST JSON body。
 */
function doGet() {
  return jsonOut_({ ok: false, error: 'method_not_allowed_use_post' });
}

/**
 * 雙用途 POST 入口：
 * 1. 本機同步介面（JSON body 傳送 action 與 token，不放查詢字串）：
 *    - { "action": "ping", "token": "SYNC_SECRET" }
 *    - { "action": "pull", "token": "SYNC_SECRET" }
 *    - { "action": "ack",  "token": "SYNC_SECRET", "row_ids": ["..."] }
 * 2. Telegram Webhook 推播（網址需帶 ?hook=WEBHOOK_SECRET）
 */
function doPost(e) {
  try {
    const { botToken, allowedUserId, syncSecret, webhookSecret } = getProps_();
    const params = (e && e.parameter) || {};
    const rawBody = (e && e.postData && e.postData.contents) || '';

    let body = {};
    try {
      body = rawBody ? JSON.parse(rawBody) : {};
    } catch (err) {
      return jsonOut_({ ok: false, error: 'invalid_json' });
    }

    // --- Branch 1: Local PC Sync (ping / pull / ack) via POST JSON body ---
    const syncAction = String(body.action || '').trim();
    if (syncAction === 'ping' || syncAction === 'pull' || syncAction === 'ack') {
      const token = String(body.token || '').trim();
      if (!safeEqual_(token, syncSecret)) {
        return jsonOut_({ ok: false, error: 'unauthorized' });
      }

      if (syncAction === 'ping') {
        const sheet = getInboxSheet_();
        const lastRow = sheet.getLastRow();
        return jsonOut_({ ok: true, pending_count: Math.max(0, lastRow - 1) });
      }

      if (syncAction === 'pull') {
        const sheet = getInboxSheet_();
        const lastRow = sheet.getLastRow();
        if (lastRow <= 1) {
          return jsonOut_({ ok: true, items: [] });
        }
        const values = sheet.getRange(2, 1, lastRow - 1, 7).getValues();
        const items = values
          .filter(function (r) {
            return r[0] !== '';
          })
          .map(function (r) {
            return {
              row_id: String(r[0]),
              received_at: String(r[1]),
              user_id: String(r[2]),
              kind: String(r[3]),
              text: String(r[4] || ''),
              file_id: String(r[5] || ''),
              callback_id: String(r[6] || ''),
            };
          });
        return jsonOut_({ ok: true, items: items });
      }

      if (syncAction === 'ack') {
        const rowIds = new Set((body.row_ids || []).map(String));
        if (rowIds.size === 0) {
          return jsonOut_({ ok: true, deleted: 0 });
        }

        const lock = LockService.getScriptLock();
        lock.waitLock(10000);
        let deleted = 0;
        try {
          const sheet = getInboxSheet_();
          const lastRow = sheet.getLastRow();
          if (lastRow > 1) {
            const ids = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
            for (let i = ids.length - 1; i >= 0; i--) {
              if (rowIds.has(String(ids[i][0]))) {
                sheet.deleteRow(i + 2);
                deleted++;
              }
            }
          }
        } finally {
          lock.releaseLock();
        }
        return jsonOut_({ ok: true, deleted: deleted });
      }
    }

    // --- Branch 2: Telegram Webhook Update ---
    // Verify secret query parameter (?hook=WEBHOOK_SECRET) before accepting any Telegram payload
    const hook = String(params.hook || '').trim();
    if (!safeEqual_(hook, webhookSecret)) {
      return jsonOut_({ ok: false, error: 'unauthorized' });
    }

    const update = body;

    // Prevent duplicate processing if Telegram retries the same update_id
    if (isDuplicateUpdate_(update.update_id)) {
      return tgOk_();
    }

    const msg = update.message || update.edited_message;
    const cb = update.callback_query;

    // Handle inline button callback (e.g. undo:123)
    if (cb) {
      const fromId = String(cb.from && cb.from.id ? cb.from.id : '');
      if (!safeEqual_(fromId, allowedUserId)) {
        return tgOk_();
      }
      const lock = LockService.getScriptLock();
      lock.waitLock(10000);
      try {
        const sheet = getInboxSheet_();
        const rowId = Utilities.getUuid();
        sheet.appendRow([rowId, new Date().toISOString(), fromId, 'callback', cb.data || '', '', cb.id || '']);
      } finally {
        lock.releaseLock();
      }
      answerCallback_(botToken, cb.id, '⏳ 已排入同步處理！');
      return tgOk_();
    }

    if (!msg || !msg.from) {
      return tgOk_();
    }

    const fromId = String(msg.from.id);
    const chatId = msg.chat.id;
    const rawText = (msg.text || '').trim();

    // Helper command to discover User ID before locking whitelist
    if (rawText === '/myid') {
      if (!allowedUserId || safeEqual_(fromId, allowedUserId)) {
        sendTelegram_(botToken, chatId, '你的 Telegram User ID 是：\n' + fromId);
      }
      return tgOk_();
    }

    // Strict whitelist enforcement
    if (!safeEqual_(fromId, allowedUserId)) {
      return tgOk_();
    }

    if (rawText === '/start' || rawText === '/help') {
      const helpText = [
        '📒 個人本地記帳 Bot 指令速查：',
        '• 一般消費：午餐 150 / 全聯 520 信用卡',
        '• 收入入帳：收入 薪資 3200 銀行',
        '• 領錢轉帳：領錢 5000 銀行 / 轉帳 17088 銀行 信用卡',
        '• 簡單代墊：墊學校 文具 420 現金',
        '• 拆帳代墊：聚餐 1200 信用卡 自己300 墊小明450 小華450',
        '• 現金盤點：/cash 1350',
        '• 電子發票：直接拍紙本發票雙 QR Code 傳給我（可加註解如「信用卡」或「墊學校」）',
      ].join('\n');
      sendTelegram_(botToken, chatId, helpText);
      return tgOk_();
    }

    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      const sheet = getInboxSheet_();
      const rowId = Utilities.getUuid();
      const nowIso = new Date().toISOString();

      if (msg.photo && msg.photo.length > 0) {
        // Pick highest-resolution photo file_id ONLY (never upload image to Google Drive)
        const bestPhoto = msg.photo[msg.photo.length - 1];
        const caption = (msg.caption || '').trim();
        sheet.appendRow([rowId, nowIso, fromId, 'photo', caption, bestPhoto.file_id, '']);
        sendTelegram_(
          botToken,
          chatId,
          '🧾 已暫存發票照片（僅記識別碼，未存雲端硬碟）。\n電腦開機同步後將本機離線解碼入帳並清空暫存！'
        );
      } else if (rawText) {
        sheet.appendRow([rowId, nowIso, fromId, 'text', rawText, '', '']);
        sendTelegram_(
          botToken,
          chatId,
          '📥 已暫存：「' + rawText + '」\n電腦開機同步後將自動入帳並立即清空雲端暫存。'
        );
      }
    } finally {
      lock.releaseLock();
    }

    return tgOk_();
  } catch (err) {
    Logger.log('doPost error: ' + err);
    return tgOk_();
  }
}

/**
 * 在 Apps Script 編輯器內手動執行一次即可將 Telegram Webhook 綁定到本 Web App，
 * 自動附加 ?hook=WEBHOOK_SECRET 來源驗證參數，並加上 drop_pending_updates=true 清除卡住的重試佇列。
 * 執行前請先將下方的 webAppUrl 換成你「部署完成後取得的 /exec 網址」。
 */
function registerWebhook() {
  const webAppUrl = '請貼上你的_GAS_網頁應用程式_/exec_網址';
  const { botToken, webhookSecret } = getProps_();
  if (!botToken) throw new Error('請先在專案設定→指令碼屬性設定 BOT_TOKEN');
  if (!webhookSecret) throw new Error('請先在專案設定→指令碼屬性設定 WEBHOOK_SECRET（建議 32 字元以上隨機字串）');
  if (webAppUrl.indexOf('https://script.google.com/') !== 0) {
    throw new Error('請先將 webAppUrl 替換為你的 GAS 部署網址');
  }
  const sep = webAppUrl.indexOf('?') === -1 ? '?' : '&';
  const fullWebhookUrl = webAppUrl + sep + 'hook=' + encodeURIComponent(webhookSecret);
  const resp = UrlFetchApp.fetch(
    'https://api.telegram.org/bot' +
      botToken +
      '/setWebhook?url=' +
      encodeURIComponent(fullWebhookUrl) +
      '&drop_pending_updates=true'
  );
  Logger.log(resp.getContentText());
}
