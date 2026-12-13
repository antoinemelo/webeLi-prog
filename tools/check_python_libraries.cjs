// Exercise the same local resources and UI paths as a pupil using TECd.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const editor = require('./editor-browser.cjs');
const tecDialogs = require('./tec-dialog-browser.cjs');

(async () => {
  const args = process.env.PYTHON_LAB_HTTP_LAN === '1'
    ? ['--host-resolver-rules=MAP atelier.test 127.0.0.1', '--no-proxy-server'] : [];
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE, args});
  try {
    const context = await browser.newContext({locale:'fr-CH'});
    const invitation = process.env.TECD_SESSION_FILE
      ? require('node:fs').readFileSync(process.env.TECD_SESSION_FILE, 'utf8').trim() : null;
    const base = invitation ? new URL('/labs/python/', invitation).href
      : process.env.PYTHON_LAB_URL || 'http://127.0.0.1:8000/labs/python/';
    await context.route('**/*', route => new URL(route.request().url()).origin === new URL(base).origin
      ? route.continue() : route.abort());
    const sql = await context.newPage();
    const python = await context.newPage();
    await tecDialogs(sql, dialog => dialog.accept('clients.db'));
    for (const page of [sql, python]) page.on('pageerror', e => console.error(e));
    if (invitation) await python.goto(invitation);
    await Promise.all([python.goto(base), sql.goto(new URL('../sql/', base).href)]);
    async function run(code) {
      await editor(python).fill(code);
      await python.locator('#run').click();
      await python.waitForFunction(() => !document.querySelector('#run').disabled);
      const output = await python.locator('#output').innerText();
      assert.equal(await python.locator('.py-diagnostic').count(), 0, output);
      return output.trim();
    }
    async function query(code) {
      await editor(sql).fill(code);
      await sql.locator('#run').click();
      await sql.waitForFunction(() => !document.querySelector('#run').disabled);
      return (await sql.locator('#output').innerText()).trim();
    }
    assert.match(await run('from more_itertools import chunked\nfrom tabulate import tabulate\nprint(tabulate(list(chunked([1, 2, 3, 4], 2)), headers=["A", "B"]))'), /3\s+4/);
    console.log('OK: tabulate and more-itertools run together with local resources.');
    await run(`import matplotlib.pyplot as plt
import matplotlib.lines as mlines
plt.figure()
for x, y in [([1, 2], [1, 2]), ([2, 3], [2, 1]), ([3, 1], [1, 1])]:
    plt.gca().add_line(mlines.Line2D(x, y))
plt.xlim(0, 4)
plt.ylim(0, 3)
plt.show()`);
    const chart = () => python.locator('#pythonPlots canvas').evaluate(canvas => {
      const c = Chart.getChart(canvas);
      return {series:c.data.datasets.map(d => d.data), x:c.scales.x.max, y:c.scales.y.max,
        title:c.options.plugins.title.text, label:c.scales.y.options.title.text};
    });
    let plot = await chart();
    assert.deepEqual(plot.series[2], [{x:3,y:1}, {x:1,y:1}]);
    assert.equal(plot.x, 4);
    assert.equal(plot.y, 3);
    await run(`from random import randint
import matplotlib.pyplot as plt
essai = [randint(1, 6) for _ in range(100)]
values, counts = zip(*[(i, essai.count(i)) for i in range(1, 7)])
plt.title("100 essais")
plt.ylabel("Nombre")
plt.xlabel("Valeur du dé")
plt.bar(values, counts)
plt.xlim(0, 7)
plt.ylim(0, max(counts) * 1.1)
plt.show()`);
    plot = await chart();
    assert.equal(plot.series.length, 1);
    assert.equal(plot.series[0].reduce((n,p) => n+p.y, 0), 100);
    assert.equal(plot.title, '100 essais');
    assert.equal(plot.label, 'Nombre');
    console.log('OK: the three triangle segments and six dice bars, axis limits and labels.');
    await query("CREATE TABLE clients(nom TEXT UNIQUE); INSERT INTO clients VALUES ('Ada');");
    await sql.locator('#sharedDB').evaluate(button => button.click());
    await sql.waitForFunction(() => document.querySelector('#dbName').textContent === 'clients.db');
    assert.equal(await run(`import sqlite3
db = sqlite3.connect('clients.db')
print(db.execute("SELECT nom FROM clients").fetchone()[0])
try:
    db.execute("INSERT INTO clients VALUES (?)")
except sqlite3.ProgrammingError:
    pass
else:
    raise AssertionError("Missing parameter accepted")
db.executemany("INSERT INTO clients VALUES (?)", [('Léa',), ('Noé',)])
db.commit()
db.execute("INSERT INTO clients VALUES ('Oublié')")
db.close()`), 'Ada');
    assert.match(await query('SELECT group_concat(nom) FROM clients'), /Ada,Léa,Noé/);
    await query("INSERT INTO clients VALUES ('Zoé')");
    await python.reload();
    await sql.reload();
    assert.equal(await run(`import sqlite3
db = sqlite3.connect("clients.db")
print(db.execute("SELECT count(*) FROM clients").fetchone()[0])
mem = sqlite3.connect(":memory:")
print(mem.execute("SELECT count(*) FROM sqlite_master WHERE name='clients'").fetchone()[0])`), '4\n0');
    assert.equal(await sql.locator('#dbName').innerText(), 'clients.db');
    assert.equal(await run(`import sqlite3
a = sqlite3.connect("clients.db")
b = sqlite3.connect("clients.db")
a.execute("INSERT INTO clients VALUES ('local')")
b.execute("INSERT INTO clients VALUES (:nom)", {"nom": "gagnant"})
b.commit()
try:
    a.commit()
except sqlite3.OperationalError:
    print("conflit")
print(b.execute("SELECT count(*) FROM clients").fetchone()[0])
print(b.execute("SELECT ? AS data", (bytes([1, 2]),)).fetchone()[0] == bytes([1, 2]))`), 'conflit\n5\nTrue');
    assert.match(await query('SELECT nom FROM clients ORDER BY rowid DESC LIMIT 1'), /gagnant/);
    const archive = python.waitForEvent('download');
    await python.locator('#exportPythonProject').evaluate(button => button.click());
    const stream = await (await archive).createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    const header = await python.evaluate(async data => {
      const zip = await JSZip.loadAsync(Uint8Array.from(data));
      const file = await zip.file('clients.db').async('uint8array');
      return new TextDecoder().decode(file.subarray(0, 15));
    }, Array.from(Buffer.concat(chunks)));
    assert.equal(header, 'SQLite format 3');
    console.log('OK: concurrent commits, bound values, binary data, and ZIP with the shared SQLite file.');
    console.log('OK: shared file, SQL → Python → SQL, commit, rollback on close, reload, and private memory.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
