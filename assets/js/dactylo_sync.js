// Sauvegarde et import de la progression de Dactylo au format SQLite.

const LS_DACTYLO_DB = "dactylo_sqlite_db_v1"; // base SQLite persistée (base64)
let dactyloDB = null;                         // instance SQLite en mémoire
let dbFileHandle = null;                      // fichier courant (FS Access)
let SQLModule = null;

// Badge UI
const badge = document.getElementById("progressFileBadge");
const badgeName = document.getElementById("progressFileName");

// Vérifie support File System Access API
const supportsFS = ("showOpenFilePicker" in window) && ("showSaveFilePicker" in window);

function u8ToB64(u8) {
  let s = "";
  for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]);
  return btoa(s);
}

function b64ToU8(b64) {
  const bin = atob(b64);
  const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8;
}

let ready;
function databaseReady() {
  if (!ready) ready = initDactyloDB().catch(error => { ready = null; throw error; });
  return ready;
}

async function initDactyloDB() {
  SQLModule = await initSqlJs({locateFile: file => "../../assets/js/dist/sql-js@1.13.0/" + file});
  const saved = localStorage.getItem(LS_DACTYLO_DB);
  dactyloDB = new SQLModule.Database(saved ? b64ToU8(saved) : undefined);
  setDBName(saved ? "Session restaurée" : "Session (base vide)");
}

function reportFileError(error) {
  if (error?.name !== "AbortError") TecDialog.alert("Progression Dactylo : " + (error?.message || error));
}

// Typing and navigation do not require SQLite. Open it when a progress file is used.
setDBName(LS_DACTYLO_DB in localStorage ? "Session restaurée" : "Session (base vide)");

function setDBName(name) {
  if (!badge) return;
  if (name) {
    badge.classList.remove("d-none");
    badgeName.textContent = name;
  } else {
    badge.classList.add("d-none");
    badgeName.textContent = "—";
  }
}

function progressBytes() {
  const scores = JSON.parse(localStorage.getItem("typing_scores") || "{}");
  const now = new Date().toISOString();
  dactyloDB.run("BEGIN");
  try {
    dactyloDB.run("DROP TABLE IF EXISTS exercise_scores");
    dactyloDB.run("CREATE TABLE exercise_scores(exercise_id TEXT PRIMARY KEY, score REAL, cpm INTEGER, updated_at TEXT)");
    const insert = dactyloDB.prepare("INSERT INTO exercise_scores VALUES (?, ?, ?, ?)");
    try {
      for (const [id, score] of Object.entries(scores)) {
        const rate = typeof score === "number" ? score : score.rate;
        insert.run([id, rate, score.cpm ?? null, now]);
      }
    } finally {
      insert.free();
    }
    dactyloDB.run("COMMIT");
  } catch (error) {
    dactyloDB.run("ROLLBACK");
    throw error;
  }
  return dactyloDB.export();
}

async function importProgressFile(file, handle = null) {
  await databaseReady();
  const bytes = new Uint8Array(await file.arrayBuffer());
  const candidate = new SQLModule.Database(bytes);
  try {
    const columns = candidate.exec("PRAGMA table_info(exercise_scores)")[0]?.values.map(row => row[1]) || [];
    if (!columns.includes("exercise_id") || !columns.includes("score")) {
      throw new Error("Ce fichier ne contient pas de progression Dactylo.");
    }
    const cpm = columns.includes("cpm") ? "cpm" : "NULL";
    const rows = candidate.exec("SELECT exercise_id, score, " + cpm + " FROM exercise_scores")[0]?.values || [];
    const scores = Object.create(null);
    for (const [id, rate, speed] of rows) {
      if (typeof id !== "string" || !Number.isFinite(rate) || rate < 0 ||
          (speed !== null && (!Number.isFinite(speed) || speed < 0))) {
        throw new Error("Ce fichier contient un score invalide.");
      }
      scores[id] = {rate, cpm: speed};
    }
    // Browsers can reject writes when their storage quota is exhausted.
    const oldBytes = localStorage.getItem(LS_DACTYLO_DB);
    localStorage.setItem(LS_DACTYLO_DB, u8ToB64(bytes));
    try {
      localStorage.setItem("typing_scores", JSON.stringify(scores));
    } catch (error) {
      if (oldBytes === null) localStorage.removeItem(LS_DACTYLO_DB);
      else localStorage.setItem(LS_DACTYLO_DB, oldBytes);
      throw error;
    }
  } catch (error) {
    candidate.close();
    throw error;
  }
  dactyloDB.close();
  dactyloDB = candidate;
  dbFileHandle = handle;
  setDBName(file.name);
  resetAll();
}

async function openProgressFS() {
  try {
    const [handle] = await window.showOpenFilePicker({
      types: [{description: "SQLite", accept: {"application/octet-stream": [".sqlite", ".db"]}}]
    });
    await importProgressFile(await handle.getFile(), handle);
  } catch (error) {
    reportFileError(error);
  }
}

function openProgressFallback() {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".sqlite,.db";
  input.addEventListener("change", () => {
    if (input.files[0]) importProgressFile(input.files[0]).catch(reportFileError);
  }, {once: true});
  input.click();
}

function openProgressFile() {
  if (supportsFS) openProgressFS();
  else openProgressFallback();
}

async function writeProgress(saveAs) {
  try {
    if (!supportsFS) return await downloadProgress();
    const handle = (!saveAs && dbFileHandle) || await window.showSaveFilePicker({
      suggestedName: "ma_dactylo.db",
      types: [{description: "SQLite", accept: {"application/octet-stream": [".db"]}}]
    });
    await databaseReady();
    const bytes = progressBytes();
    const writable = await handle.createWritable();
    await writable.write(bytes);
    await writable.close();
    dbFileHandle = handle;
    setDBName(handle.name);
  } catch (error) {
    reportFileError(error);
  }
}

function saveProgress() { return writeProgress(false); }
function saveProgressAs() { return writeProgress(true); }

async function downloadProgress() {
  try {
    await databaseReady();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([progressBytes()], {type: "application/octet-stream"}));
    link.download = "ma_dactylo.db";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } catch (error) {
    reportFileError(error);
  }
}

document.addEventListener("keydown", function (e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();

    const wrap = document.getElementById("fileMenuWrap");
    const disabled = wrap && wrap.classList.contains("disabled");

    if (!disabled) {
      saveProgress();
    }
  }
});
