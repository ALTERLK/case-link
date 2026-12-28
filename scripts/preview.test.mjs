import test from "node:test";
import assert from "node:assert/strict";
import {validRepo, selection, ticket, loadPairs, receipt, recent, reviews} from "../docs/pairs.mjs";

const repo = "reader/example";
function row(n, t, s="open") {
  return {number:n, title:t, state:s, created_at:"2026-04-"+String(n).padStart(2,"0")+"T00:00:00Z",
    html_url:"https://github.com/"+repo+"/issues/"+n,body:"discard",user:{name:"discard"}};
}
const rows = [
  row(1,"Export CSV fails at midnight","closed"),
  row(2,"Language settings"),
  row(3,"Calendar timezone"),
  row(4,"Export CSV fails on some days"),
];
const repoInfo = {full_name:repo,private:false};
const json = value => ({ok:true,status:200,json:async()=>value});

test("only public repository coordinates and bounded issue lists",()=>{
  for (const name of ["../foo","a/..","a/b/c","a/b?token=x","a/b#frag","a/%2F","https://example.org","x/a\n","-x/b"])
    assert.equal(validRepo(name),false);
  assert.equal(validRepo("Group-name/repo_2.js"),true);
  assert.deepEqual(selection("#repo=reader/example&pairs=4-1,5-1"),{repo,pairs:[[4,1],[5,1]]});
  for (const extra of ["1-1","1-k","1-0","1-2,1-3","2-4,3-6,4-5,7-6","1-2&repo=a/b","1-3&pairs=2-4"])
    assert.equal(selection("#repo=reader/example&pairs="+extra),null);
});

test("drop bodies, owners, links off the selected repository and PRs",()=>{
  assert.deepEqual(Object.keys(ticket(rows[0],repo)).sort(),["d","n","s","t"]);
  for(const override of [{pull_request:{}},{html_url:"https://github.com/a/a/issues/1"},{state:"other"},{created_at:"?"},{title:2},{number:1.5}])
    assert.equal(ticket({...rows[0], ...override},repo),null);
});

test("use the earlier closed item, skip duplicate page records, never rank the future",()=>{
  const list = rows.map(r=>ticket(r,repo));
  const pairs = recent([...list,list[3]].reverse());
  assert.deepEqual(pairs.map(({q,ref})=>[q.n,ref.n]),[[4,1]]);
  const revised = [...list];
  revised[0]={...list[0],d:list[3].d};
  assert.deepEqual(recent(revised),[]);
  assert.equal(recent([{...list[0],s:"open"},list[1]]).length,0);
});

test("no promotion for a tied title or a single shared term",()=>{
  const list=rows.map(r=>ticket(r,repo));
  assert.equal(recent([list[0],{...list[1],t:list[0].t},list[2],list[3]]).length,0);
  assert.equal(recent([...list.slice(0,3),{...list[3],t:"Export"}]).length,0);
});

test("fetch only GitHub with omitted credentials and no cache",async()=>{
  let seen=0;
  const out=await loadPairs(repo,[],undefined,async(url,opts)=>{
    assert.equal(new URL(url).origin,"https://api.github.com");
    assert.equal(opts.credentials,"omit");
    assert.equal(opts.cache,"no-store");
    assert.equal(opts.referrerPolicy,"no-referrer");
    assert.equal(opts.redirect,"error");
    assert.equal(opts.method,undefined);
    seen++;
    return json(seen===1 ? repoInfo : [...rows,{...row(6,"Export CSV fails"),pull_request:{}}]);
  });
  assert.equal(seen,2);assert.equal(out.count,4);
  assert.equal(out.items[0].ref.n,1);
});

test("selected pairs use original IDs and fail closed on missing or reordered sources",async()=>{
  const fake = async url => json(url.endsWith(repo) ? repoInfo : rows[Number(url.split("/").at(-1))-1]);
  const out=await loadPairs(repo,[[4,1],[3,1]],null,fake);
  assert.equal(out.items.length,2);assert.equal(out.count,3);
  await assert.rejects(loadPairs(repo,[[1,4]],null,fake),/earlier/);
  await assert.rejects(loadPairs(repo,[[8,4]],null,fake),/unavailable/);
  await assert.rejects(loadPairs(repo,[],null,async()=>json({...repoInfo,private:true})),/public/);
  await assert.rejects(loadPairs(repo,[],null,async()=>({ok:false,status:403})),/limited/);
});
test("limited to three 100-record pages",async()=>{
  let calls=0;
  const out=await loadPairs(repo,[],null,async()=>json(calls++ ? Array(100).fill(rows[0]) : repoInfo));
  assert.equal(calls,4);assert.equal(out.count,1);
});

test("answers survive a change of source until that source starts again",()=>{
  const saved=reviews();
  assert.equal(saved.resume("practice"),undefined);
  const practice=saved.start("practice",[{},{},{}]);
  practice.votes[1]="related";practice.at=1;
  saved.start("recent",[{},{}],repo,40).votes[0]="same";
  assert.deepEqual(saved.resume("practice").votes,[null,"related",null]);
  assert.equal(saved.resume("practice").at,1);
  assert.deepEqual(saved.resume("public").votes,["same",null]);
  saved.start("selected",[{}],"reader/other",2);
  assert.equal(saved.resume("public").repo,"reader/other");
  assert.deepEqual(saved.resume("public").votes,[null]);
  assert.equal(saved.resume("practice"),practice);
  saved.clear("practice");
  assert.equal(saved.resume("practice"),undefined);
  assert.equal(saved.resume("public").repo,"reader/other");
});

test("feedback contains whitelisted fields only and denies publication by default",()=>{
  const fields={role:"name@example.org",repo,comment:"person",gap:"version",again:"https://example.org",use:"live",consent:"yes"};
  const message=receipt("practice",["related",null,"unsure"],fields);
  assert.match(message,/offered=3/);
  assert.match(message,/same=0 \| related=1 \| reject=0 \| unsure=1/);
  assert.match(message,/use=practice/);assert.match(message,/allowed=no/);
  assert.doesNotMatch(message,/person|@|example|live/);
  assert.match(receipt("selected",["same"],{...fields,consent:true}),/allowed=yes/);
  assert.throws(()=>receipt("recent",[null],{}));
  assert.throws(()=>receipt("practice",["unknown"],{}));
});

test("preview counts match each frozen evaluation slice", async () => {
  const { readFileSync } = await import("node:fs");
  const { communities, selectionSet } = await import("../docs/preview-data.mjs");
  const html = readFileSync(new URL("../docs/evidence.html", import.meta.url), "utf8");
  const { queue } = JSON.parse(html.split('<script type="application/json" id="evidence">')[1].split("</script>")[0]);
  assert.deepEqual(Object.keys(communities), Object.keys(queue.groups));
  assert.deepEqual(selectionSet, queue.selection);
  for (const [name, {n,budgets}] of Object.entries(queue.groups)) {
    assert.deepEqual(communities[name], {n,budgets});
  }
});
