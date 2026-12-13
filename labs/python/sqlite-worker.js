// SQL runs in the interruptible Python Worker. Only committed file images cross to the page.
const sqliteConnections = new Map();
let sqliteId = 0;
let sqliteEngine;

function sqliteFile(kind, payload) {
  const result = JSON.parse(self.workshopRequest(kind, JSON.stringify(payload)));
  if (result.error) throw new Error(result.error.message);
  return result.value;
}

function openSQLiteFile(connection, record) {
  const bytes = record ? WorkshopSQLite.decode(record.data) : undefined;
  connection.db = new sqliteEngine.Database(bytes);
  connection.revision = record?.revision ?? null;
  if (connection.name !== ':memory:') {
    connection.snapshots = WorkshopSQLite.snapshots(sqliteEngine, connection.db);
    connection.version = connection.snapshots.version();
  }
}

function closeSQLiteFile(connection) {
  connection.snapshots?.close();
  connection.db.close();
}

function closeSQLiteConnections() {
  for (const connection of sqliteConnections.values()) closeSQLiteFile(connection);
  sqliteConnections.clear();
}

function publishSQLiteFile(connection) {
  const version = connection.snapshots.version();
  if (version === connection.version && connection.revision !== null) return;
  connection.revision = sqliteFile('sqlite_save', {
    name:connection.name, revision:connection.revision, data:WorkshopSQLite.encode(connection.snapshots.read())
  });
  connection.version = version;
}

function sqliteTransactionOpen(db) {
  try { db.run('BEGIN'); }
  catch (error) {
    if (/within a transaction/i.test(error.message)) return true;
    throw error;
  }
  db.run('ROLLBACK');
  return false;
}

// sql.js fills omitted parameters with NULL. Check Python's binding contract
// before stepping the statement, so a typo cannot silently change stored data.
function bindingsFor(sql, params) {
  const tokens = /--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|'(?:''|[^'])*'|"(?:""|[^"])*"|\x60(?:\x60\x60|[^\x60])*\x60|\[[^\]]*\]|[\p{L}_][\p{L}\p{N}_$]*|\?\d*|[:@$][\p{L}\p{N}_$]+(?:::[\p{L}\p{N}_$]+)*(?:\([^)]*\))?/gu;
  const names = new Map();
  let count = 0;
  let anonymous = false;
  for (const [token] of sql.matchAll(tokens)) {
    if (token === '?') { count++; anonymous = true; }
    else if (token.startsWith('?')) {
      count = Math.max(count, Number(token.slice(1)));
      names.set(token, token.slice(1));
    } else if (/^[:@$]/.test(token) && !names.has(token)) {
      count++;
      names.set(token, token.slice(1));
    }
  }
  const valueOf = value => value && typeof value === 'object' && 'blob' in value
    ? Uint8Array.from(value.blob) : value;
  if (Array.isArray(params)) {
    if (params.length !== count) throw new Error('Incorrect number of bindings: expected ' + count + ', received ' + params.length);
    return params.map(valueOf);
  }
  if (anonymous) throw new Error('Anonymous bindings require a sequence');
  const values = Object.create(null);
  for (const [token, name] of names) {
    if (!Object.hasOwn(params, name)) throw new Error('Missing binding for ' + token);
    values[token] = valueOf(params[name]);
  }
  return values;
}

function executeSQLite(connection, sql, params) {
  const db = connection.db;
  // Check the entire command before changing the database, including trigger bodies.
  const statement = db.prepare(sql);
  try {
    const trailing = sql.slice(statement.getSQL().length).replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, '').trim();
    if (trailing) throw new Error('You can only execute one statement at a time');
    const keyword = statement.getNormalizedSQL().match(/^[A-Z]+/i)?.[0].toUpperCase();
    const dml = ['INSERT','UPDATE','DELETE','REPLACE'].includes(keyword);
    const bindings = bindingsFor(statement.getSQL(), params);
    if (dml && !connection.transaction) db.run('BEGIN');
    statement.bind(bindings);
    const columns = statement.getColumnNames();
    const rows = [];
    while (statement.step()) {
      rows.push(statement.get().map(value => value instanceof Uint8Array ? {blob:Array.from(value)} : value));
    }
    const [lastrowid, total] = db.exec('SELECT last_insert_rowid(), total_changes()')[0].values[0];
    return {columns, rows, lastrowid, total, rowcount:dml ? db.getRowsModified() : -1};
  } finally {
    statement.free();
    connection.transaction = sqliteTransactionOpen(db);
  }
}

function sqliteDispatch({action, name, id, sql, params}) {
  if (action === 'open') {
    const connection = {name, transaction:false};
    const record = name === ':memory:' ? null : sqliteFile('sqlite_read', {name});
    openSQLiteFile(connection, record);
    try {
      if (name !== ':memory:' && !record) publishSQLiteFile(connection);
    } catch (error) { closeSQLiteFile(connection); throw error; }
    const handle = ++sqliteId;
    sqliteConnections.set(handle, connection);
    return handle;
  }
  const connection = sqliteConnections.get(id);
  if (!connection) throw new Error('Cannot operate on a closed database');
  if (action === 'close') {
    closeSQLiteFile(connection);
    sqliteConnections.delete(id);
    return;
  }
  if (connection.snapshots && !connection.transaction) {
    const current = sqliteFile('sqlite_read', {name:connection.name, revision:connection.revision});
    if (current && !current.unchanged) {
      closeSQLiteFile(connection);
      openSQLiteFile(connection, current);
    }
  }
  if ((action === 'commit' || action === 'rollback') && !connection.transaction) return;
  if (action === 'commit' || action === 'rollback') sql = action.toUpperCase();
  const result = executeSQLite(connection, sql, params ?? []);
  if (connection.snapshots && !connection.transaction) {
    try { publishSQLiteFile(connection); }
    catch (error) {
      closeSQLiteFile(connection);
      sqliteConnections.delete(id);
      throw error;
    }
  }
  return result;
}

self.workshopSQLite = raw => {
  try { return JSON.stringify({value:sqliteDispatch(JSON.parse(raw)) ?? null}); }
  catch (error) { return JSON.stringify({error:String(error.message || error)}); }
};
