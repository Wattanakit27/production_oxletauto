/* Stand-in for the Claude runtime: gives the page window.claude.use("db" | "user" | "downloads") backed by the
   Python server in this folder. The page itself (index.html) is unchanged. */
(() => {
  const HEAD = {"Content-Type":"application/json", "X-Oxlet":"1"};
  const fail = (code, message) => Object.assign(new Error(message || code), {code});
  async function api(method, url, body){
    let r;
    try{ r = await fetch(url, {method, headers:HEAD, credentials:"same-origin", body:body === undefined ? undefined : JSON.stringify(body)}); }
    catch(_){ throw fail("unavailable", "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้"); }
    if(r.status === 401){ location.href = "/login"; throw fail("revoked", "ต้องเข้าสู่ระบบใหม่"); }
    /* the page reads "invalid_argument" as "this account may not save", which is what a 403 means here */
    if(r.status === 403) throw fail("invalid_argument", "บัญชีนี้ไม่มีสิทธิ์แก้ไขส่วนนี้");
    if(r.status === 429 || r.status >= 500) throw fail("unavailable", "เซิร์ฟเวอร์ขัดข้อง");
    if(!r.ok) throw fail("bad_request", "คำขอไม่ถูกต้อง");
    return r.json();
  }
  const clone = v => v === undefined ? undefined : JSON.parse(JSON.stringify(v));
  const rid = () => { const a = "abcdefghijklmnopqrstuvwxyz0123456789"; let s = ""; for(let i = 0; i < 20; i++) s += a[Math.floor(Math.random() * a.length)]; return s; };

  /* ---- live data: one copy of each watched collection, refreshed when the server says it changed ---- */
  const cache = new Map(), colL = new Map(), docL = new Map(), loading = new Map();
  let seq = -1, polling = false;
  const snapDoc = (id, d) => ({id, exists:d !== undefined, data:() => clone(d), metadata:{fromCache:false}});
  const call = (fn, v) => { try{ fn(v); }catch(e){ console.error(e); } };
  function emit(col){
    const m = cache.get(col); if(!m) return;
    const docs = [...m.keys()].sort().map(id => snapDoc(id, m.get(id)));
    for(const fn of colL.get(col) || []) call(fn, {docs, metadata:{fromCache:false}});
    for(const [key, fns] of docL){ if(key.split("/")[0] !== col) continue; const id = key.slice(col.length + 1); for(const fn of fns) call(fn, snapDoc(id, m.get(id))); }
  }
  function load(col){
    if(loading.has(col)) return loading.get(col);
    const p = api("GET", "/api/col/" + col).then(j => { cache.set(col, new Map(j.docs.map(d => [d.id, d.data]))); emit(col); })
      .finally(() => loading.delete(col));
    loading.set(col, p); return p;
  }
  const watched = () => new Set([...colL.keys(), ...[...docL.keys()].map(k => k.split("/")[0])]);
  async function poll(){
    try{
      const j = await api("GET", "/api/changes?since=" + seq);
      const cols = j.cols.includes("*") ? [...watched()] : j.cols.filter(c => watched().has(c));
      seq = j.seq;
      for(const c of cols) await load(c).catch(() => {});
    }catch(_){ /* keep trying; the page keeps showing what it has */ }
    setTimeout(poll, document.hidden ? 15000 : 3000);
  }
  function watch(col){
    if(!polling){ polling = true; api("GET", "/api/changes?since=-1").then(j => { seq = j.seq; }).catch(() => {}).finally(() => setTimeout(poll, 3000)); }
    if(cache.has(col)) return Promise.resolve(); return load(col);
  }
  document.addEventListener("visibilitychange", () => { if(!document.hidden && polling) api("GET", "/api/changes?since=" + seq).then(j => { const cs = j.cols.includes("*") ? [...watched()] : j.cols.filter(c => watched().has(c)); seq = j.seq; cs.forEach(c => load(c).catch(() => {})); }).catch(() => {}); });

  function listen(map, key, col, fn, onErr, first){
    if(!map.has(key)) map.set(key, new Set()); map.get(key).add(fn);
    watch(col).then(() => first(), e => { if(onErr) call(onErr, e); });
    return () => { const s = map.get(key); if(s) s.delete(fn); };
  }
  const local = (col, id, data) => { if(!cache.has(col)) return; const m = cache.get(col); if(data === undefined) m.delete(id); else m.set(id, data); emit(col); };
  const ref = (col, id) => ({
    id,
    set: async data => { const j = await api("PUT", "/api/doc/" + col + "/" + encodeURIComponent(id), data); local(col, id, j.data); },
    update: async patch => { const j = await api("PATCH", "/api/doc/" + col + "/" + encodeURIComponent(id), patch); local(col, id, j.data); },
    delete: async () => { await api("DELETE", "/api/doc/" + col + "/" + encodeURIComponent(id)); local(col, id, undefined); },
    get: async () => { const j = await api("GET", "/api/doc/" + col + "/" + encodeURIComponent(id)); return snapDoc(id, j.exists ? j.data : undefined); },
    onSnapshot: (fn, onErr) => listen(docL, col + "/" + id, col, fn, onErr, () => call(fn, snapDoc(id, (cache.get(col) || new Map()).get(id)))),
    acquire: async () => { throw fail("unavailable", "ไม่มีการล็อกในโหมดนี้"); }
  });
  const db = {
    collection: col => ({
      doc: id => ref(col, id || rid()),
      onSnapshot: (fn, onErr) => listen(colL, col, col, fn, onErr, () => { const m = cache.get(col) || new Map(); call(fn, {docs:[...m.keys()].sort().map(id => snapDoc(id, m.get(id))), metadata:{fromCache:false}}); })
    }),
    doc: path => { const i = path.indexOf("/"); return ref(path.slice(0, i), path.slice(i + 1)); }
  };

  /* ---- who is signed in ---- */
  const me = api("GET", "/api/me");
  const user = {
    id: async () => (await me).id,
    me: async () => ({id:(await me).id, name:(await me).name}),
    can: async () => (await me).role !== "viewer",
    canEdit: async () => (await me).role === "admin",
    isOwner: async () => (await me).role === "admin",
    profiles: async ids => { try{ return await api("POST", "/api/profiles", {ids}); }catch(_){ return {}; } }
  };

  /* ---- saving a generated file: an ordinary browser download ---- */
  const downloads = { save: async ({filename, data}) => {
    const blob = data instanceof Blob ? data : new Blob([data]);
    const url = URL.createObjectURL(blob), a = document.createElement("a");
    a.href = url; a.download = filename || "download"; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    return {status:"saved"};
  }};

  window.OXLET_SELFHOST = true;      /* the page shows its own-server backup notes instead of the Google Sheets ones */
  window.claude = {use: async name => ({db, user, downloads})[name] || null};

  /* the signed-in name, for the page's settings drawer (sign-out button lives there) */
  me.then(m => { window.OXLET_USER = m.openMode ? "" : m.name; window.OXLET_PLANSCRIPTS = m.planScripts !== false; }).catch(() => {});
})();
