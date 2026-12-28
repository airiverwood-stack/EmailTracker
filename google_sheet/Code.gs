// Paste into the sheet's Extensions > Apps Script editor. Setup steps: README.md.
// Set SECRET to the same long random value as SHEET_WEBHOOK_SECRET in the tracker.
const SECRET = 'REPLACE_ME';
const TAB = 'Emails';
const HEADERS = ['ID', 'Direction', 'Customer', 'Category', 'Subject', 'Message', 'Received by', 'Handled by',
  'Date', 'Status', 'Replied at', 'Reply time (minutes)'];

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    const data = JSON.parse(e.postData.contents);
    if (SECRET === 'REPLACE_ME' || data.secret !== SECRET) return reply({ ok: false, error: 'unauthorized' });
    if (JSON.stringify(data.columns) !== JSON.stringify(HEADERS)) return reply({ ok: false, error: 'columns differ' });
    lock.waitLock(30000);
    return reply(Object.assign({ ok: true }, save(data.rows)));
  } catch (err) {
    return reply({ ok: false, error: 'failed' });
  } finally {
    lock.releaseLock();
  }
}

// Adds new emails and updates existing ones by ID. Columns to the right are never touched.
function save(rows) {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = book.getSheetByName(TAB) || book.insertSheet(TAB);
  const width = HEADERS.length;
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, width).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  const count = sheet.getLastRow() - 1;
  const saved = count > 0 ? sheet.getRange(2, 1, count, width).getValues() : [];
  const position = new Map(saved.map((row, i) => [plain(row[0]), i]));
  const added = [];
  let updated = 0;
  rows.forEach(row => {
    const i = position.get(plain(row[0]));
    if (i === undefined) {
      added.push(row.map(safe));
    } else if (row.some((value, c) => plain(value) !== plain(saved[i][c]))) {
      write(sheet, i + 2, [row.map(safe)]);
      updated++;
    }
  });
  if (added.length) write(sheet, sheet.getLastRow() + 1, added);
  return { added: added.length, updated: updated };
}

function write(sheet, start, values) {
  const missing = start + values.length - 1 - sheet.getMaxRows();
  if (missing > 0) sheet.insertRowsAfter(sheet.getMaxRows(), missing);
  // Everything except the reply time is plain text, so Sheets does not reinterpret it.
  sheet.getRange(start, 1, values.length, HEADERS.length - 1).setNumberFormat('@');
  sheet.getRange(start, 1, values.length, HEADERS.length).setValues(values);
}

// Email content is untrusted: never let it become a formula.
function safe(value) {
  return typeof value === 'string' && /^\s*[=+\-@]/.test(value) ? "'" + value : value;
}

function plain(value) {
  return String(value).replace(/^'/, '').replace(/\r\n?/g, '\n');
}

function reply(value) {
  return ContentService.createTextOutput(JSON.stringify(value)).setMimeType(ContentService.MimeType.JSON);
}
