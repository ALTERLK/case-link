import { communities, selectionSet } from "./preview-data.mjs";
import { loadPairs, selection, receipt, reviews, answers } from "./pairs.mjs";
const $ = (id) => document.getElementById(id);
const practice = [
  {
    q: {
      t: "CSV export drops the last day of the selected range",
      note: "Sales report · April 1–30 exports only through April 29.",
    },
    ref: {
      t: "Monthly report excludes records on the end date",
      note: "Export worker · The end date was interpreted as midnight.",
    },
  },
  {
    q: {
      t: "Password reset emails arrive with an expired link",
      note: "The timestamp is wrong on delivery, even for new accounts.",
    },
    ref: {
      t: "Password reset links expire after a second request",
      note: "A new request deliberately invalidates the earlier link.",
    },
  },
  {
    q: {
      t: "Weekly summary repeats payments after a sync retry",
      note: "Operations sees two lines per payment in the digest.",
    },
    ref: {
      t: "Retrying an import duplicates payment notifications",
      note: "Notifications and reports read the same event stream.",
    },
  },
];
const saved = reviews();
let prepared;
let run,
  serial = 0,
  pending = null;
const buttons = [...$("ratings").querySelectorAll("button")];
const modes = {
  selected: "Selected public pairs",
  recent: "Recent public titles",
  practice: "Invented example",
};
function visible(id, yes) {
  $(id).hidden = !yes;
}
function say(id, msg) {
  $(id).textContent = msg;
}
function reset() {
  serial++;
  if (pending) pending.abort();
  pending = null;
  $("load").disabled = false;
  $("repo").disabled = false;
  visible("review", false);
  visible("feedback", false);
  for (const key of ["role", "use", "gap", "return"]) $(key).value = "skip";
  $("consent").checked = false;
  $("summary").value = "";
  $("send").removeAttribute("href");
  for (const prefix of ["new", "old"]) {
    $(prefix + "-link").removeAttribute("href");
    say(prefix + "-title", "");
    say(prefix + "-sub", "");
    say(prefix + "-link", "");
  }
  say("notice", "");
  say("sent", "");
  run = null;
}
function show(review) {
  run = review;
  const invented = run.mode === "practice";
  visible("intake", false);
  $("use").disabled = invented;
  $("use").value = invented ? "practice" : "skip";
  $("use").querySelector('[value="practice"]').disabled = !invented;
  draw(false);
}
function labelTicket(id, item) {
  say(id + "-title", item.t);
  visible(id + "-link", !!item.n);
  if (item.n) {
    say(id + "-sub", item.s + " · opened " + item.d.slice(0, 10));
    const a = $(id + "-link");
    a.href = "https://github.com/" + run.repo + "/issues/" + item.n;
    a.textContent = "#" + item.n + " ↗";
  } else say(id + "-sub", item.note);
}
function votes() {
  return run.votes.filter(Boolean).length;
}
function mark() {
  const choice = run.votes[run.at];
  for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.key === choice));
  reviewState();
}
function draw(focus = true) {
  visible("feedback", false);
  visible("review", true);
  const { mode, repo, items, at, count } = run;
  const item = items[at];
  say(
    "source",
    (mode === "practice" ? "Practice queue, invented issues" : modes[mode]) +
      (repo ? " · " + repo : "") +
      (mode === "recent" ? " · " + count + " issues" : ""),
  );
  say("position", at + 1 + " / " + items.length);
  labelTicket("new", item.q);
  labelTicket("old", item.ref);
  $("prev").disabled = at === 0;
  $("next").disabled = at === items.length - 1;
  mark();
  if (focus) $("new-title").focus();
}
function choose(source, form = false) {
  reset();
  for (const id of ["public", "practice"]) $(id).setAttribute("aria-pressed", String(id === source));
  const review = form ? undefined : saved.resume(source);
  visible("intake", source === "public" && !review);
  if (review) show(review);
  else if (source === "practice") show(saved.start("practice", practice));
  else describe();
}
function picked() {
  return prepared && $("repo").value.trim().toLowerCase() === prepared.repo.toLowerCase()
    ? prepared.pairs
    : [];
}
function describe() {
  const pairs = picked();
  say(
    "selection",
    pairs.length ? "Prepared review · " + pairs.map(([q, r]) => "#" + q + " with #" + r).join(", ") : "",
  );
  say("load", pairs.length ? "Load selected issues" : "Find similar titles");
  say(
    "intake-detail",
    pairs.length
      ? "Open the listed issues to assess a prepared suggestion. No comparison scores are shown. Change the repository to search another public queue."
      : "Compare recent open issues with earlier titles. Up to three suggestions from the newest 300 issues and pull requests. Pull requests are excluded before ranking.",
  );
}
async function submit(e) {
  e.preventDefault();
  if (pending) return;
  const repo = $("repo").value.trim(),
    pairs = picked();
  const req = ++serial;
  const controller = new AbortController();
  pending = controller;
  const timer = setTimeout(() => controller.abort(), 25000);
  $("load").disabled = true;
  $("repo").disabled = true;
  say("notice", "Reading public issue titles from GitHub…");
  try {
    const { items, count } = await loadPairs(repo, pairs, controller.signal);
    if (req !== serial) return;
    if (!items.length) {
      say(
        "notice",
        "No clear suggestion among " +
          count +
          " recent issues. The queue needs an open issue and at least two earlier issues. Try a different repository or Practice.",
      );
      return;
    }
    say("notice", "");
    show(saved.start(pairs.length ? "selected" : "recent", items, repo, count));
    $("new-title").focus();
  } catch (err) {
    if (req !== serial) return;
    const fallback = "Could not load the issues. Check the network or try Practice.";
    say(
      "notice",
      err.name === "AbortError"
        ? "GitHub took too long. Please retry or use Practice."
        : err.constructor === Error
          ? err.message
          : fallback,
    );
  } finally {
    clearTimeout(timer);
    if (req === serial) {
      pending = null;
      $("repo").disabled = false;
      $("load").disabled = false;
    }
  }
}
function update() {
  const report = receipt(run.mode, run.votes, {
    role: $("role").value,
    use: $("use").value,
    gap: $("gap").value,
    again: $("return").value,
    consent: $("consent").checked,
  });
  $("summary").value = report;
  const url = new URL("https://github.com/ALTERLK/case-link/issues/new");
  url.searchParams.set("title", "Review feedback · " + modes[run.mode]);
  url.searchParams.set(
    "body",
    report + "\n\nOptional change I would make (no names or ticket details):\n",
  );
  $("send").href = url.href;
  say("sent", "");
}
function finish() {
  if (!run || !votes()) return;
  visible("review", false);
  visible("feedback", true);
  say(
    "tally",
    modes[run.mode] +
      " · " +
      votes() +
      " reviewed. " +
      answers
        .map(
          (k, i) =>
            buttons[i].querySelector("strong").textContent +
            " × " +
            run.votes.filter((x) => x === k).length,
        )
        .join(" · "),
  );
  update();
  $("feedback-title").focus();
}
$("source-form").addEventListener("submit", submit);
$("repo").addEventListener("input", () => {
  say("notice", "");
  describe();
});
$("practice").onclick = () => {
  if (run?.mode !== "practice") choose("practice");
};
$("public").onclick = () => {
  if (!$("intake").hidden) return;
  // Pressed during a public review, it opens the form for another repository.
  choose("public", $("public").getAttribute("aria-pressed") === "true");
};
for (const b of buttons)
  b.onclick = () => {
    run.votes[run.at] = b.dataset.key;
    mark();
  };
$("next").onclick = () => {
  if (run.at + 1 < run.items.length) {
    run.at++;
    draw();
  }
};
$("prev").onclick = () => {
  if (run.at > 0) {
    run.at--;
    draw();
  }
};
$("finish").onclick = finish;
$("resume").onclick = () => draw();
$("feedback").onchange = update;
$("copy").onclick = async () => {
  const snapshot = $("summary").value;
  try {
    await navigator.clipboard.writeText(snapshot);
    if (snapshot === $("summary").value)
      say("sent", "Copied. Paste it into your reply to share it. Nothing was sent.");
  } catch {
    $("summary").select();
    say("sent", "Select Copy on your device, then paste the summary into a reply.");
  }
};
function route() {
  prepared = selection(location.hash);
  $("repo").value = prepared?.repo || "";
  saved.clear("public");
  choose(prepared ? "public" : "practice");
}
window.addEventListener("hashchange", route);
// Review choices and the recorded benchmark are independent.
const tips = [
  {
    same: "Try April 30 at noon in both exports. If the same cutoff drops it, one fix may cover both.",
    related: "Keep the midnight cutoff as a lead. Check which worker builds the sales CSV.",
    reject: "Different reports can share a date filter. Trace the end date before ruling that out.",
    unsure: "Ask for the export time zone and a record from the last day of the range.",
  },
  {
    same: "A second request invalidates the first link. Check for a second email before linking these.",
    related: "The older issue explains replacements. Check whether the first email was already expired.",
    reject: "Test a single reset request. If it arrives expired, inspect the timestamp at delivery.",
    unsure: "Ask how many reset emails arrived and which link the user opened.",
  },
  {
    same: "Compare event IDs in the digest and the notifications. A retry may have published twice.",
    related: "Both consumers read the same stream. Check whether each handles retries independently.",
    reject: "Trace one duplicated payment through both consumers before ruling out a shared event.",
    unsure: "Ask for a payment ID, the retry time and the two entries in the weekly summary.",
  },
];
function reviewState() {
  const total = run.items.length,
    n = votes(),
    rated = Boolean(run.votes[run.at]);
  $("finish").disabled = n === 0;
  $("finish").classList.toggle("primary", n === total);
  visible("advance", rated && n < total);
  visible("restart", run.mode === "practice" && n > 0);
  say("reviewed", n + " of " + total + " reviewed");
  say("local", rated ? "Kept while this page is open" : "Local only");
  say(
    "review-status",
    !rated
      ? "Compare the likely causes. No issue will be changed."
      : run.mode === "practice"
        ? tips[run.at][run.votes[run.at]]
        : "Check the original discussions before linking. Your choice stays in this tab.",
  );
}
$("advance").onclick = () => {
  const remaining = run.votes.findIndex((value, i) => !value && i > run.at);
  const next = remaining < 0 ? run.votes.indexOf(null) : remaining;
  if (next >= 0) {
    run.at = next;
    draw();
  }
};
$("restart").onclick = () => {
  saved.clear("practice");
  choose("practice");
  $("new-title").focus();
};

const formatCount = (n) => n.toLocaleString("en");
let budget = "5";
let previousSlice;
const exception = communities.wordpress.budgets["1"];
function loadSlice(community, value) {
  $("l-data").value = community;
  budget = value;
  renderBudget();
}
$("l-counter").onclick = () => {
  if (previousSlice) {
    const saved = previousSlice;
    previousSlice = null;
    loadSlice(saved.community, saved.budget);
  } else if ($("l-data").value === "wordpress" && budget === "1") {
    loadSlice("all", "5");
  } else {
    previousSlice = { community: $("l-data").value, budget };
    loadSlice("wordpress", "1");
  }
};
$("to-benchmark").onclick = () => {
  $("bench-title").focus({ preventScroll: true });
  $("l-eval").scrollIntoView({ block: "start" });
};
$("to-review").onclick = () => {
  $("to-benchmark").focus({ preventScroll: true });
  window.scrollTo(0, 0);
};
function renderBudget() {
  const group = communities[$("l-data").value],
    scores = group.budgets[budget];
  for (const b of $("budgets").children) b.setAttribute("aria-pressed", String(b.value === budget));
  say("sample-size", formatCount(group.n) + " questions");
  say("slots", formatCount(scores.slots) + " slots");
  const extra = scores.gap - scores.raw;
  $("l-eval").classList.toggle("lower", extra < 0);
  visible("l-counter", exception.gap < exception.raw);
  say(
    "l-counter",
    previousSlice
      ? "← Restore previous selection"
      : $("l-data").value === "wordpress" && budget === "1"
        ? "← All communities at 5%"
        : "Where raw similarity finds more: WordPress at 1%",
  );
  const size = Math.abs(extra);
  say("gain", size ? formatCount(size) + (extra > 0 ? " more" : " fewer") : "The same number of");
  say(
    "comparison",
    "labelled " + (size === 1 ? "match" : "matches") + (size ? " than" : " as") + " raw similarity",
  );
  for (const method of ["gap", "raw", "local", "lexical"]) {
    const bar = $("score-" + method);
    bar.max = scores.slots;
    bar.value = scores[method];
    bar.nextElementSibling.textContent = formatCount(bar.value);
  }
  const diff = scores.local - scores.gap;
  say(
    "finding",
    !diff
      ? "Neighbour mean and the gap rule tie here."
      : (diff > 0 ? "Neighbour mean" : "The gap rule") +
          " finds " +
          Math.abs(diff) +
          " more than " +
          (diff > 0 ? "the gap rule" : "neighbour mean") +
          " in this slice.",
  );
}
for (const b of $("budgets").children)
  b.onclick = () => {
    previousSlice = null;
    budget = b.value;
    renderBudget();
  };
$("l-data").onchange = () => {
  previousSlice = null;
  renderBudget();
};
$("l-info").onclick = () => {
  const held = communities.all.budgets["5"];
  say(
    "selection-note",
    `At 5% capacity the gap rule led neighbour mean on the selection set, ${selectionSet.gap_5} to ${selectionSet.local_5}. Neighbour mean led on held-out data, ${held.local} to ${held.gap}.`,
  );
  $("method").showModal();
};
$("close").onclick = () => $("method").close();
$("method").onclick = (e) => {
  if (e.target === $("method")) $("method").close();
};
renderBudget();
route();
