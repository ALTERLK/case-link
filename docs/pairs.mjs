// Shared by the page and the offline Node tests. No persistence or posting.
const slug = /^(?!\.{1,2}$)[a-z0-9_.-]{1,100}$/i;
export function validRepo(repo) {
  const parts = String(repo).split("/");
  return parts.length === 2 && /^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?$/i.test(parts[0])
    && slug.test(parts[1]) && !/[\s\\]/.test(repo);
}

export function selection(hash) {
  const args = new URLSearchParams(hash.slice(1));
  const repo = args.get("repo") || "";
  const raw = args.get("pairs");
  if (!validRepo(repo) || args.getAll("repo").length !== 1) return null;
  if (raw === null) return {repo, pairs: []};
  if (args.getAll("pairs").length !== 1 ||
      !/^[1-9]\d{0,8}-[1-9]\d{0,8}(,[1-9]\d{0,8}-[1-9]\d{0,8}){0,2}$/.test(raw)) return null;
  const pairs = raw.split(",").map(p => p.split("-").map(Number));
  if (pairs.some(([n, o]) => n === o) || new Set(pairs.map(pair => pair[0])).size !== pairs.length) return null;
  return {repo, pairs};
}

export function ticket(row, repo) {
  if (!validRepo(repo) || !row || row.pull_request || !Number.isSafeInteger(row.number) ||
      row.number < 1 || typeof row.title !== "string" || !row.title.trim() ||
      !["open", "closed"].includes(row.state) || !Number.isFinite(Date.parse(row.created_at)) ||
      String(row.html_url).toLowerCase() !== ("https://github.com/" + repo + "/issues/" + row.number).toLowerCase())
    return null;
  return {n: row.number, t: row.title.slice(0, 512), d: row.created_at, s: row.state};
}

function words(text) {
  return [...new Set(text.toLowerCase().normalize("NFKC").match(/[\p{L}\p{N}][\p{L}\p{N}_-]*/gu) || [])]
    .filter(s => s.length >= 2 && !/^(the|when|from|with|into|for|and|not|are|does|this|that|bug|issue|request|feature|is|of|at|to|on|in|an|it|by|as|be|or|my|new|can)$/.test(s));
}

// Each comparison uses only an earlier prefix to compute document frequencies.
// Rank the suggestions by the separation between the top two cosine scores.
export function recent(input) {
  const rows = [...new Map(input.map(r => [r.n, r])).values()]
    .sort((a,b) => Date.parse(a.d) - Date.parse(b.d) || a.n - b.n);
  const terms = rows.map(r => words(r.t));
  const candidates = [];
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].s !== "open") continue;
    let end = i;
    while (end && Date.parse(rows[end - 1].d) === Date.parse(rows[i].d)) end--;
    if (end < 2) continue;
    const df = new Map();
    for (const doc of terms.slice(0,end)) {
      for (const w of doc) df.set(w, (df.get(w) || 0) + 1);
    }
    const weight = w => Math.log((end+1)/((df.get(w) || 0)+1)) ** 2;
    const norm = doc => Math.sqrt(doc.reduce((a,w) => a + weight(w), 0));
    const query = new Set(terms[i]);
    const qLength = norm(terms[i]);
    if (!qLength) continue;
    const scores = terms.slice(0,end).map((doc,k) => {
      const overlap = doc.filter(w => query.has(w) && weight(w) > 0);
      const dot = overlap.reduce((a,w) => a + weight(w), 0);
      return {score:dot/(qLength*norm(doc)) || 0, k, overlap:overlap.length};
    }).sort((a,b) => b.score - a.score || b.k - a.k);
    const [first,second] = scores;
    // A display heuristic only. Abstain instead of padding the list.
    if (first.score < .24 || first.overlap < 2 || first.score <= second.score) continue;
    candidates.push({q:rows[i], ref:rows[first.k], gap:first.score-second.score});
  }
  return candidates.sort((a,b) => b.gap-a.gap || b.q.n-a.q.n).slice(0,3).map(({q,ref}) => ({q,ref}));
}

async function api(path, signal, request) {
  const reply = await request("https://api.github.com/repos/" + path, {
    credentials:"omit", referrerPolicy:"no-referrer", redirect:"error", cache:"no-store",
    headers:{Accept:"application/vnd.github+json"}, signal
  });
  if ([403,429].includes(reply.status)) throw Error("GitHub limited the request. Try again later or use Practice.");
  if (!reply.ok) throw Error("The public repository or an issue is unavailable. Check the name or use Practice.");
  return reply.json();
}

export async function loadPairs(repo, pairs, signal, request=fetch) {
  if (!validRepo(repo)) throw Error("Use a public repository name in owner/repository format.");
  const info = await api(repo,signal,request);
  if (info.private !== false || info.full_name?.toLowerCase() !== repo.toLowerCase())
    throw Error("Choose a public repository at its current name.");
  if (pairs.length) {
    const records = new Map();
    for (const n of new Set(pairs.flat())) {
      const raw = await api(repo + "/issues/" + n,signal,request);
      const record = ticket(raw,repo);
      if (!record || n !== record.n) throw Error("A selected issue changed or is unavailable. Stop this review.");
      records.set(n,record);
    }
    const chosen = pairs.map(([n,o]) => ({q:records.get(n),ref:records.get(o)}));
    if (chosen.some(({q,ref}) => Date.parse(q.d) <= Date.parse(ref.d))) throw Error("An earlier discussion could not be verified.");
    return {items:chosen, count:records.size};
  }
  const rows = new Map();
  for (let page=1; page<=3; page++) {
    const raw = await api(repo+"/issues?state=all&sort=created&direction=desc&per_page=100&page="+page,signal,request);
    if (!Array.isArray(raw)) throw Error("Unexpected response from GitHub.");
    for (const entry of raw) {
      const row = ticket(entry,repo);
      if (row) rows.set(row.n,row);
    }
    if (raw.length < 100) break;
  }
  return {items:recent([...rows.values()]), count:rows.size};
}

// One review per source. Switching sources returns to its answers. A new start
// replaces only the review from the same source.
export function reviews() {
  const saved = new Map();
  return {
    start(mode, items, repo="", count=0) {
      const review = {mode, items, repo, count, votes:items.map(() => null), at:0};
      saved.set(mode === "practice" ? "practice" : "public", review);
      return review;
    },
    resume:source => saved.get(source),
    clear:source => saved.delete(source)
  };
}

export const answers = ["same","related","reject","unsure"];
const allowed = {
  source:["practice","selected","recent"],
  role:["skip","maintainer","support","contributor","visitor"],
  use:["skip","practice","explore","history","live"],
  gap:["skip","version","scope","cause","history","noise","effort","none"],
  again:["skip","yes","maybe","no"]
};

export function receipt(mode, votes, fields) {
  const safe = (key,x) => allowed[key].includes(x) ? x : "skip";
  if (!allowed.source.includes(mode) || !votes.length || votes.length>3 || !votes.some(v=>answers.includes(v)) ||
      votes.some(v=>v!==null && !answers.includes(v))) throw Error("Review at least one pair.");
  const counts = answers.map(k => k+"="+votes.filter(v=>v===k).length);
  const use = mode==="practice" ? "practice" : fields.use==="practice" ? "skip" : safe("use",fields.use);
  return [
    "Case Link v1 | source="+mode+" | offered="+votes.length,
    counts.join(" | "),
    "role="+safe("role",fields.role)+" | use="+use,
    "gap="+safe("gap",fields.gap)+" | again="+safe("again",fields.again),
    "Anonymous public totals allowed="+(fields.consent===true ? "yes" : "no")
  ].join("\n");
}
