// Live mini inbox demo: made-up mails slide in, and one "Needs reply" mail has two working choice buttons.
(function () {
  var inbox = document.getElementById("inbox");
  var badge = document.getElementById("demo-needs");
  var status = document.getElementById("demo-status");
  if (!inbox) return;

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var replied = false;

  var initial = [
    {
      id: "ask",
      tile: "C",
      who: "Claude · build-runner",
      kind: "agent",
      time: "just now",
      priority: "high",
      subject: "Need your OK to prune 3 old release archives",
      summary: "Summary · Frees 2.4 GB on the build disk; latest two releases stay untouched.",
      labels: ["builds"],
      needsReply: true,
      choices: ["Delete them", "Keep them"],
    },
    {
      id: "backup",
      tile: "N",
      who: "Nightly backup",
      kind: "app",
      time: "14 min",
      priority: "low",
      subject: "Snapshot finished (12.4 GB verified)",
      summary: "All 4 volumes uploaded cleanly in 3 min 18 s.",
      labels: ["backups"],
    },
  ];

  var incoming = [
    {
      id: "uptime",
      tile: "U",
      who: "Uptime",
      kind: "watcher",
      time: "now",
      priority: "urgent",
      subject: "Media server is down",
      summary: "HTTP check failed twice in a row (connection timed out after 5 s).",
      labels: ["ops"],
    },
    {
      id: "release",
      tile: "R",
      who: "Release watcher",
      kind: "watcher",
      time: "now",
      priority: "normal",
      subject: "SQLite 3.50.1 released",
      summary: "Summary · Bug-fix release addressing WAL checkpoint concurrency.",
      labels: ["releases"],
    },
    {
      id: "codex",
      tile: "X",
      who: "Codex · test-suite",
      kind: "agent",
      time: "now",
      priority: "normal",
      subject: "All 142 tests green on branch refactor-sync",
      summary: "Summary · Migration script verified against a copy of production schema.",
      labels: ["ci"],
    },
  ];

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function renderRow(m, slide) {
    var row = el("div", "mail-row" + (slide ? " slide" : "") + (m.needsReply ? " needs" : ""));
    var tile = el("span", "tile", m.tile);
    var body = el("div", "row-body");

    var top = el("div", "row-top");
    top.append(el("span", "who", m.who), el("span", "kind", m.kind), el("span", "time", m.time));

    var subj = el("div", "row-subj");
    if (m.priority === "urgent" || m.priority === "high") {
      var pr = el("span", "prio " + m.priority);
      pr.append(el("span", "dot"), m.priority === "urgent" ? "Urgent" : "High");
      subj.append(pr);
    }
    subj.append(el("span", "", m.subject));

    var sum = el("div", "sum", m.summary);
    var tags = el("div", "tags");
    var needTag = m.needsReply ? el("span", "need-tag", "Needs reply") : null;
    if (needTag) tags.append(needTag);
    (m.labels || []).forEach(function (l) { tags.append(el("span", "ltag", l)); });

    body.append(top, subj, sum, tags);

    if (m.needsReply && m.choices) {
      var choices = el("div", "choices");
      m.choices.forEach(function (c) {
        var b = el("button", "choice-btn", c);
        b.type = "button";
        b.addEventListener("click", function () {
          replied = true;
          row.classList.remove("needs");
          row.classList.add("answered");
          if (needTag) {
            needTag.className = "done-tag";
            needTag.textContent = "Replied";
          }
          choices.replaceWith(el("div", "reply-note", "Replied “" + c + "” · agent read your answer"));
          badge.textContent = "0";
          badge.classList.add("zero");
          status.textContent = "Agent received: “" + c + "”";
        });
        choices.append(b);
      });
      body.append(choices);
    }

    row.append(tile, body);
    return row;
  }

  initial.forEach(function (m) { inbox.append(renderRow(m, false)); });

  if (reduce) {
    inbox.append(renderRow(incoming[1], false));
    return;
  }

  var idx = 0;
  var timer = setInterval(function () {
    if (idx >= incoming.length) {
      clearInterval(timer);
      return;
    }
    var m = incoming[idx++];
    var node = renderRow(m, true);
    // Keep the interactive "Needs reply" mail near the top so visitors can always click it easily
    var first = inbox.firstElementChild;
    if (first && !replied && first.classList.contains("needs")) {
      first.after(node);
    } else {
      inbox.prepend(node);
    }
    while (inbox.children.length > 4) {
      inbox.lastElementChild.remove();
    }
    if (!replied) {
      status.textContent = "New mail from " + m.who;
    }
  }, 3200);
})();
